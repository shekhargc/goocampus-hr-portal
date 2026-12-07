""""Complete your profile for college offers" pop-up on goocampus.in (founder 2026-12-04).

WHO: doctors who are NOT qualified in NEET-PG 2026 or gave no score and no rank, with no seat allotted — not team /
Counselling-Desk accounts, not blocked. (Same group as Registered Doctors → Not qualified.)
WHAT: once per login, a pop-up asking for NEET-PG rank, score, course preference (MD/MS · DNB · Both), specialities
and fees per year, "to get college offers and better guidance". OPTIONAL — "Later" closes it.
STOPS FOR GOOD once rank, course preference, speciality 1 and its fee are on file (score optional) (guidance_nudge_done_at is stamped, never asked again even if a field
is later cleared). Every showing / "Later" / completion is recorded on pg_users.

The website reads `guidance_nudge` from GET /api/pg/profile and reports what happened via
POST /api/pg/guidance-nudge {event: 'shown' | 'later'}. Completion is detected server-side whenever the profile
is saved (any screen) — see mark_done_if_complete().
"""
import logging

# asked in the pop-up, in this order (rank/score only while empty and not confirmed-locked)
FIELDS = ('neet_pg_rank', 'neet_pg_score', 'target_course_pref', 'target_spec_1', 'target_fee_1')
TITLE = 'Complete your profile to get college offers'
MESSAGE = ('Add your NEET-PG rank and score, the course you prefer (MD/MS, DNB or both), the specialities you want and '
           'the fees you can pay per year. We use these to send you stray / mop-up vacancy updates, fee changes '
           '(including management & NRI seats) and college offers that fit you — and if the cut-off is reduced, '
           'you will hear first. It takes a minute and is optional.')
# Two steps (founder 2026-12-04): 1) name / rank / score (only what is missing), "Next" → 2) the WHOLE speciality
# section — course preference, all 3 specialities with their fees — pre-filled with what the doctor already gave.
SPECIALITY_HINT = 'Please fill these details to get better counselling guidance from the GooCampus team.'
SPECIALITY_FIELDS = ('target_course_pref', 'target_spec_1', 'target_fee_1', 'target_spec_2', 'target_fee_2',
                     'target_spec_3', 'target_fee_3')


def steps(row, miss):
    """[{key, title, hint, fields}] for the pop-up. Step 1 only when name / rank / score is missing."""
    row = row or {}
    basics = (['name'] if not (row.get('name') or '').strip() else []) + \
        [k for k in ('neet_pg_rank', 'neet_pg_score') if k in miss]
    out = []
    if basics:
        out.append({'key': 'basics', 'title': 'Your NEET-PG details', 'hint': '', 'fields': basics})
    out.append({'key': 'speciality', 'title': 'Speciality interest', 'hint': SPECIALITY_HINT,
                'fields': list(SPECIALITY_FIELDS)})
    return out


_READY = {'done': False}


def ensure_cols(conn):
    """pg_users columns — once per process (never DDL per request)."""
    if _READY['done']:
        return
    try:
        conn.execute("SET LOCAL lock_timeout = '3s'")
        for col, ddl in (('guidance_nudge_shown_n', 'INTEGER DEFAULT 0'),
                         ('guidance_nudge_last_shown_at', 'TIMESTAMP'),
                         ('guidance_nudge_last_action', "TEXT DEFAULT ''"),
                         ('guidance_nudge_later_n', 'INTEGER DEFAULT 0'),
                         ('guidance_nudge_done_at', 'TIMESTAMP'),
                         # the MANDATORY name/state/rank/score profile pop-up (founder 2026-12-07: track who saw it)
                         ('profile_popup_shown_n', 'INTEGER DEFAULT 0'),
                         ('profile_popup_first_shown_at', 'TIMESTAMP'),
                         ('profile_popup_last_shown_at', 'TIMESTAMP'),
                         ('profile_popup_closed_n', 'INTEGER DEFAULT 0'),
                         ('profile_popup_last_action', "TEXT DEFAULT ''")):
            conn.execute(f"ALTER TABLE pg_users ADD COLUMN IF NOT EXISTS {col} {ddl}")
        conn.commit()
        _READY['done'] = True
    except Exception as e:
        logging.warning("guidance_nudge.ensure_cols: %s", e)
        conn.rollback()


def _empty(v):
    return v is None or (isinstance(v, (int, float)) and v <= 0) or (isinstance(v, str) and not v.strip())


# fields that must be on file for "done" — score is asked but optional (many doctors know only their rank)
REQUIRED_FOR_DONE = ('neet_pg_rank', 'target_course_pref', 'target_spec_1', 'target_fee_1')


def missing(row):
    """The pop-up's fields this doctor still lacks (confirmed rank/score are read-only, so never 'missing')."""
    row = row or {}
    locked = row.get('rank_confirmed_at') is not None
    def gone(k):
        v = row.get(k)
        if k == 'neet_pg_score':          # 0 / negative scores are real (negative marking)
            return v is None or (isinstance(v, str) and not v.strip())
        return _empty(v)
    return [k for k in FIELDS if gone(k) and not (locked and k in ('neet_pg_rank', 'neet_pg_score'))]


def complete(row):
    miss = missing(row)
    return not any(k in miss for k in REQUIRED_FOR_DONE)


def in_audience(conn, row):
    """Not qualified / no score+rank, no seat allotted, not team/Desk, not blocked. Any error → False."""
    try:
        row = row or {}
        if int(row.get('is_team_member') or 0) or int(row.get('desk_access') or 0) or int(row.get('is_blocked') or 0):
            return False
        from pg_admin import neet_qualify as nq
        st = nq.status(row.get('neet_pg_score') or 0, row.get('neet_pg_rank') or 0, nq.cutoff_rank(conn))
        if st in ('yes', 'yes_rank'):
            return False
        from pg_admin.routes.users_admin import _allotted_sql
        hit = conn.execute(f"SELECT 1 FROM pg_users u WHERE u.id = ? AND {_allotted_sql('u')}", (row.get('id'),)).fetchone()
        return not hit
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.warning("guidance_nudge.in_audience: %s", e)
        return False


def state(conn, row, locked=False):
    """{show, missing, title, message, steps} for GET /api/pg/profile (steps = what each pop-up screen shows). Shown once per login: only if not shown since the
    doctor's latest OTP sign-in. Never after it is done."""
    out = {'show': False, 'missing': [], 'title': TITLE, 'message': MESSAGE, 'steps': []}
    try:
        row = row or {}
        if row.get('guidance_nudge_done_at'):
            return out
        miss = missing(row)
        out['missing'] = miss
        out['steps'] = steps(row, miss)
        if not in_audience(conn, row):
            return out
        if complete(row):
            mark_done_if_complete(conn, row.get('id'))
            return out
        last_shown = row.get('guidance_nudge_last_shown_at')
        if last_shown:
            r = conn.execute("SELECT MAX(created_at) AS t FROM pg_login_log WHERE user_id = ?", (row.get('id'),)).fetchone()
            last_login = r['t'] if r else None
            naive = lambda t: t.replace(tzinfo=None) if getattr(t, 'tzinfo', None) else t
            if not last_login or naive(last_login) <= naive(last_shown):
                return out                           # already shown in this login
        out['show'] = True
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.warning("guidance_nudge.state: %s", e)
    return out


def record(conn, user_id, event):
    """'shown' (pop-up displayed) | 'later' (closed without completing) — the guidance pop-up.
    'profile_shown' | 'profile_closed' — the mandatory name/state/rank/score profile pop-up (founder 2026-12-07).
    Returns True if saved."""
    if event == 'profile_shown':
        sql = ("UPDATE pg_users SET profile_popup_shown_n = COALESCE(profile_popup_shown_n,0) + 1, "
               "profile_popup_first_shown_at = COALESCE(profile_popup_first_shown_at, CURRENT_TIMESTAMP), "
               "profile_popup_last_shown_at = CURRENT_TIMESTAMP, profile_popup_last_action = 'shown' WHERE id = ?")
    elif event == 'profile_closed':
        sql = ("UPDATE pg_users SET profile_popup_closed_n = COALESCE(profile_popup_closed_n,0) + 1, "
               "profile_popup_last_action = 'closed' WHERE id = ?")
    elif event == 'shown':
        sql = ("UPDATE pg_users SET guidance_nudge_shown_n = COALESCE(guidance_nudge_shown_n,0) + 1, "
               "guidance_nudge_last_shown_at = CURRENT_TIMESTAMP, guidance_nudge_last_action = 'shown' "
               "WHERE id = ? AND guidance_nudge_done_at IS NULL")
    elif event == 'later':
        sql = ("UPDATE pg_users SET guidance_nudge_later_n = COALESCE(guidance_nudge_later_n,0) + 1, "
               "guidance_nudge_last_action = 'later' WHERE id = ? AND guidance_nudge_done_at IS NULL")
    else:
        return False
    conn.execute(sql, (user_id,))
    conn.commit()
    return True


def mark_done_if_complete(conn, user_id):
    """Stamp done (once) when every pop-up field is on file. Called after any profile save. Never raises."""
    try:
        row = conn.execute("SELECT * FROM pg_users WHERE id = ?", (user_id,)).fetchone()
        if not row or row.get('guidance_nudge_done_at') or not complete(dict(row)):
            return False
        conn.execute("UPDATE pg_users SET guidance_nudge_done_at = CURRENT_TIMESTAMP, guidance_nudge_last_action = 'done' "
                     "WHERE id = ? AND guidance_nudge_done_at IS NULL", (user_id,))
        conn.commit()
        return True
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.warning("guidance_nudge.mark_done_if_complete: %s", e)
        return False


def label(row):
    """Team-facing one-liner for the Not qualified tab / Excel."""
    row = row or {}
    if row.get('guidance_nudge_done_at'):
        return 'Completed'
    n = int(row.get('guidance_nudge_shown_n') or 0)
    if not n:
        return 'Not shown yet'
    later = int(row.get('guidance_nudge_later_n') or 0)
    return f"Shown {n}×" + (f", Later {later}×" if later else '')


def profile_popup_label(row):
    """Team-facing one-liner for the mandatory rank/score pop-up (Not qualified tab / Excel)."""
    row = row or {}
    n = int(row.get('profile_popup_shown_n') or 0)
    if not n:
        return 'Not shown yet'
    closed = int(row.get('profile_popup_closed_n') or 0)
    return f"Shown {n}×" + (f", closed {closed}×" if closed else '')
