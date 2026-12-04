"""Doctor profile history (founder 2026-12-03): for EVERY doctor (free, paid, internal, team, allotted or not) the team
can see, by date and time (IST), when they logged in / logged out, when they were active on the dashboard and every
change made to their profile — by the doctor on goocampus.in or by the team here.

Sources (no new tables):
  pg_login_log         — every OTP sign-in (since 2026-10-27)
  pg_user_events       — dashboard activity (sections, searches …); event_type 'logout' = the doctor signed out
  pg_profile_edit_log  — field-level changes: source 'goocampus.in' (the doctor, from 2026-12-03), 'admin' (team),
                         'desk', 'result_sheet', 'my_allotments' …
Before 2026-12-03 the doctor's own goocampus.in edits were not recorded field by field; those can't be recovered.
"""
import logging
from datetime import timedelta

LABELS = {
    'name': 'Name', 'email': 'Email', 'mobile': 'Mobile', 'neet_pg_year': 'NEET PG year',
    'neet_pg_rank': 'NEET PG rank (AIR)', 'neet_pg_score': 'NEET PG score', 'home_state_rank': 'Home-state rank',
    'state': 'Home state', 'city': 'City', 'college': 'MBBS college', 'mbbs_college_id': 'MBBS college (database)',
    'mbbs_year': 'MBBS year', 'internship_done': 'Internship done', 'photo_url': 'Photo',
    'neet_scorecard_key': 'NEET-PG scorecard', 'target_speciality': 'Target speciality (text)', 'target_course_pref': 'Course preference (MD/MS · DNB · Both)', 'target_spec_1': 'Speciality priority 1',
    'target_spec_2': 'Speciality priority 2', 'target_spec_3': 'Speciality priority 3',
    'target_fee_1': 'Fees/yr priority 1', 'target_fee_2': 'Fees/yr priority 2', 'target_fee_3': 'Fees/yr priority 3',
    'category': 'Category', 'gender': 'Gender', 'source': 'Source', 'tags': 'Tags', 'admin_notes': 'Team notes',
}
SOURCES = {'goocampus.in': 'Doctor (goocampus.in)', 'admin': 'Team (Registered Doctors)', 'desk': 'Counselling Desk',
           'result_sheet': 'NEET result sheet', 'my_allotments': 'Doctor (My Allotments)',
           'inquiry_name': 'Team (name copied from their inquiry)'}
_SKIP = {'updated_by', 'updated_at'}


def label(field):
    return LABELS.get(field, (field or '').replace('_', ' ').capitalize())


def is_doctor(src):
    """Changes the doctor made themselves (Edit Profile, rank confirmation / one-time correction, My Allotments)."""
    return (src or '').startswith('goocampus.in') or src == 'my_allotments'


def source_label(src):
    if src in SOURCES:
        return SOURCES[src]
    if (src or '').startswith('goocampus.in'):           # 'goocampus.in (rank confirmation)' etc.
        return 'Doctor ' + src.replace('goocampus.in', '').strip() if src != 'goocampus.in' else SOURCES['goocampus.in']
    return src or ''


def _txt(v):
    if v is None:
        return ''
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()[:500]


def log_changes(conn, user_id, before, after, changed_by, source):
    """One pg_profile_edit_log row per field whose value really changed. Never breaks the save (savepoint)."""
    rows = []
    for k, new in (after or {}).items():
        if k in _SKIP:
            continue
        old_s, new_s = _txt((before or {}).get(k)), _txt(new)
        if old_s != new_s:
            rows.append((user_id, k, old_s, new_s, (changed_by or '')[:120], source))
    if not rows:
        return 0
    try:
        conn.execute("SAVEPOINT prof_hist")
        for r in rows:
            conn.execute("INSERT INTO pg_profile_edit_log (user_id, field, old_value, new_value, changed_by, source) "
                         "VALUES (?,?,?,?,?,?)", r)
        conn.execute("RELEASE SAVEPOINT prof_hist")
    except Exception as e:
        logging.warning("profile_history.log_changes: %s", e)
        try: conn.execute("ROLLBACK TO SAVEPOINT prof_hist")
        except Exception: pass
        return 0
    return len(rows)


def _ist(ts):
    return ts + timedelta(hours=5, minutes=30) if ts else None


def timeline(conn, user_id, limit=200):
    """Newest-first list of {at (IST), kind, title, detail} for one doctor: logins, logouts, profile changes and one
    'active' line per day with dashboard activity."""
    items = []
    try:
        for r in conn.execute("SELECT is_new, created_at FROM pg_login_log WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                              (user_id, limit)).fetchall():
            items.append({'at': _ist(r['created_at']), 'kind': 'login',
                          'title': 'Signed up (first login)' if r['is_new'] else 'Logged in', 'detail': 'OTP sign-in'})
    except Exception as e:
        logging.warning("timeline logins: %s", e); conn.rollback()
    try:
        for r in conn.execute("SELECT field, old_value, new_value, changed_by, source, changed_at FROM pg_profile_edit_log "
                              "WHERE user_id = ? ORDER BY id DESC LIMIT ?", (user_id, limit)).fetchall():
            old, new = r['old_value'] or '', r['new_value'] or ''
            if r['field'] == 'photo_url':
                det = 'photo changed' if new else 'photo removed'
            elif r['field'] == 'neet_scorecard_key':
                det = 'scorecard re-uploaded (earlier file kept)' if old else 'scorecard uploaded'
            else:
                det = f"{old or '(empty)'} → {new or '(empty)'}"
            who = source_label(r['source'])
            if r['source'] == 'admin' and r['changed_by']:
                who = f"Team: {r['changed_by']}"
            items.append({'at': _ist(r['changed_at']), 'kind': 'change', 'title': f"Changed {label(r['field'])}",
                          'detail': det, 'by': who})
    except Exception as e:
        logging.warning("timeline edits: %s", e); conn.rollback()
    try:
        for r in conn.execute("SELECT created_at FROM pg_user_events WHERE user_id = ? AND event_type = 'logout' "
                              "ORDER BY id DESC LIMIT ?", (user_id, limit)).fetchall():
            items.append({'at': _ist(r['created_at']), 'kind': 'logout', 'title': 'Logged out', 'detail': ''})
        # one line per IST day with dashboard activity: first–last time, actions, sections
        for r in conn.execute(
                "SELECT (created_at + INTERVAL '330 minutes')::date AS d, MIN(created_at) AS first, MAX(created_at) AS last, "
                "COUNT(*) AS n, STRING_AGG(DISTINCT NULLIF(section,''), ', ') AS secs FROM pg_user_events "
                "WHERE user_id = ? AND event_type <> 'logout' GROUP BY 1 ORDER BY 1 DESC LIMIT 60", (user_id,)).fetchall():
            f, l = _ist(r['first']), _ist(r['last'])
            items.append({'at': l, 'kind': 'active',
                          'title': f"Active on the dashboard — {r['n']} action{'s' if r['n'] != 1 else ''}",
                          'detail': f"{f.strftime('%I:%M %p')} – {l.strftime('%I:%M %p')}"
                                    + (f" · {r['secs'][:160]}" if r['secs'] else '')})
    except Exception as e:
        logging.warning("timeline events: %s", e); conn.rollback()
    items = [i for i in items if i['at']]
    items.sort(key=lambda i: i['at'], reverse=True)
    return items[:limit]


def summary(conn, user_id):
    """Counts for the profile header: logins, last login, profile changes, last change, active days."""
    out = {}
    try:
        r = conn.execute("SELECT COUNT(*) AS n, MAX(created_at) AS last FROM pg_login_log WHERE user_id = ?",
                         (user_id,)).fetchone()
        out['logins'], out['last_login'] = r['n'], _ist(r['last'])
        r = conn.execute("SELECT COUNT(*) AS n, MAX(changed_at) AS last FROM pg_profile_edit_log WHERE user_id = ?",
                         (user_id,)).fetchone()
        out['changes'], out['last_change'] = r['n'], _ist(r['last'])
        r = conn.execute("SELECT COUNT(DISTINCT (created_at + INTERVAL '330 minutes')::date) AS n FROM pg_user_events "
                         "WHERE user_id = ?", (user_id,)).fetchone()
        out['active_days'] = r['n']
    except Exception as e:
        logging.warning("profile_history.summary: %s", e); conn.rollback()
    return out
