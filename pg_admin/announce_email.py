"""One-off announcement emails to FREE goocampus.in users (founder 2026-10-24: "MCC Round 1 final result is
out"; 2026-10-26: not to paid / internal / team). Branded like the news alerts (news_email.py), with fixed
founder-approved wording. Generic on purpose: no doctor's allotment is quoted (a stale profile rank would announce the
wrong seat).

Safety: a test goes to ONE address; the full send needs an explicit confirm word, runs in a background
thread (throttled for Resend), and records every address it sent to in pg_announcement_sends, so a second
"send to all" can never email anyone twice.
"""
import logging
import threading
import time
from html import escape

from db import get_db

logger = logging.getLogger(__name__)

ANNOUNCEMENTS = {
    'mcc_r1_final_2026': {
        'subject': 'MCC NEET PG Round 1 final result is out — check your allotment',
        'title': 'MCC NEET PG 2026 — Round 1 final result is out',
        'preheader': 'Check your Round 1 allotment and plan Round 2 with the 2025 vs 2026 closing ranks.',
        'lead': 'MCC has published the NEET PG 2026 Round 1 <b>final</b> seat allotment (24 Oct 2026).',
        'links': [
            ('Check your result', 'https://goocampus.in/dashboard/results'),
            ('Plan Round 2: see how closing ranks compare with 2025', 'https://goocampus.in/dashboard/round-analysis'),
            ('Not logged in? Check by rank', 'https://goocampus.in/neet-pg-mcc-round-1-result-2026'),
            ('Official MCC result (PDF)',
             'https://cdnbbsr.s3waas.gov.in/s3e0f7a4d0ef9b84b83b693bbf3feb8e6e/uploads/2026/10/202610241746468472.pdf'),
        ],
        'button': ('Check your Round 1 result →', 'https://goocampus.in/dashboard/results'),
        'note': 'For final confirmation, always check your allotment in the official MCC PDF or on mcc.nic.in '
                'before you act.',
    },
    # founder 2026-12-03: not-qualified doctors + doctors with no score and no rank, NOBODY with a seat allotted
    'nq_update_profile_2026': {
        'audience': 'nq_or_none_not_allotted',
        'subject': 'NEET PG cut-off reduction? Be ready — update your profile now',
        'title': 'Waiting for a NEET PG cut-off reduction? Keep your profile ready',
        'preheader': 'Stray and mop-up round college offers, revised management & NRI fees — '
                     'update your NEET PG score and rank so you don\'t miss them.',
        'lead': 'If you are still taking part in NEET PG 2026 counselling, please make sure your '
                '<b>NEET PG score and All-India rank</b> are up to date on your GooCampus profile. '
                'With an updated profile you get:',
        'bullets': [
            'College offers for the <b>stray vacancy and mop-up rounds</b>',
            '<b>Real-time updates</b> when colleges revise their fees, including <b>management and NRI seats</b>',
            'Offers from colleges <b>if the qualifying cut-off is reduced</b>',
        ],
        'links': [],
        'button': ('Update my profile →', 'https://goocampus.in/dashboard/settings'),
        'note': 'Please note: as of 3 December 2026 there is no official announcement that the NEET PG cut-off '
                'will be reduced. Keep your score and rank updated so you don\'t miss any offers if it happens — '
                'we will tell you as soon as there is official news.',
    },
    # founder 2026-12-31: NBEMS notice 31-12-2026 lowered the qualifying percentile by 10 (MoHFW letter 30.12.2026).
    # Same group as the 3 Dec email (below 262 or no score/rank, no seat) — the follow-up that email promised.
    'cutoff_revised_2026': {
        'audience': 'nq_or_none_not_allotted',
        'subject': 'NEET PG 2026 cut-off reduced by 10 percentile — update your score & rank now',
        'title': 'NEET PG 2026 qualifying cut-off reduced by 10 percentile',
        'preheader': 'Revised cut-off (out of 720): General/EWS 226, General PwBD 209, SC/ST/OBC 191. '
                     'Update your profile so the GooCampus team can help you get a better seat.',
        'lead': 'NBEMS has reduced the NEET PG 2026 qualifying percentile by <b>10 percentile for all categories</b> '
                '(notice dated 31 December 2026). The revised cut-off scores (out of 720) are:',
        'links': [],
        'bullets': [
            'General / EWS: <b>226</b> (40th percentile; earlier 262)',
            'General PwBD: <b>209</b> (35th percentile; earlier 244)',
            'SC / ST / OBC (including PwBD of SC/ST/OBC): <b>191</b> (30th percentile; earlier 226)',
        ],
        'after': 'If your score is at or above the revised cut-off for your category, you can now take part in '
                 'NEET PG 2026 counselling. Please <b>log in to GooCampus and update your NEET PG score, All-India '
                 'rank and speciality interests</b> — many profiles are still missing them. With an up-to-date '
                 'profile the GooCampus team can guide you to a better seat allotment.',
        'button': ('Log in & update my profile →', 'https://goocampus.in/dashboard/settings'),
        'note': 'Need help? Call or WhatsApp Gagan from the GooCampus team on +91 90199 25848 from 1 January 2027. '
                'Always confirm with the official NBEMS notice on natboard.edu.in.',
    },
}


def ensure_table(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS pg_announcement_sends (
        id SERIAL PRIMARY KEY,
        announcement TEXT NOT NULL,
        email TEXT NOT NULL,
        ok INTEGER DEFAULT 0,
        sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_pg_announcement_sends ON pg_announcement_sends (announcement, email)")


def build_html(key, name=''):
    from email_utils import render_branded_email, brand_button, brand_callout
    from pg_admin.news_email import _dr_name
    a = ANNOUNCEMENTS[key]
    dr = _dr_name(name) if (name or '').strip() else ''
    greeting = f"Dear {escape(dr)}," if dr else "Dear Doctor,"
    links = ''.join(
        f'<li style="margin:6px 0;"><a href="{u}" style="color:#ea580c;font-weight:700;text-decoration:none;">'
        f'{escape(t)}</a></li>' for t, u in a['links'])
    links += ''.join(f'<li style="margin:6px 0;">{b}</li>' for b in a.get('bullets', []))   # fixed, founder-approved HTML
    inner = (
        f'<p style="margin:0 0 10px;color:#0f172a;font-size:15px;">{greeting}</p>'
        f'<p style="margin:0 0 12px;color:#0f172a;font-size:16px;line-height:1.55;">{a["lead"]}</p>'
        f'<ul style="margin:0 0 14px;padding-left:20px;color:#334155;font-size:15px;line-height:1.6;">{links}</ul>'
        + (f'<p style="margin:0 0 14px;color:#0f172a;font-size:15px;line-height:1.55;">{a["after"]}</p>'
           if a.get('after') else '')          # fixed, founder-approved HTML
        + brand_button(*a['button'])
        + brand_callout(escape(a['note']), color="#FFF7ED", border="#FED7AA", tcolor="#9A3412")
        + '<p style="margin:16px 0 0;color:#334155;font-size:14px;">— Team GooCampus</p>')
    return render_branded_email(a['title'], inner, preheader=a['preheader'])


def _audience_ids(conn, audience):
    """Doctor ids an announcement is limited to (None = every free doctor).
    'nq_or_none_not_allotted' (founder 2026-12-03): NEET not qualified (score < 262, or no score and rank above the
    cut-off rank) OR no score and no rank — and NO seat allotment matched on their rank (even a wrongly typed rank that
    matches a seat excludes them). Blocked accounts never."""
    if not audience:
        return None
    if audience == 'nq_or_none_not_allotted':
        from pg_admin import neet_qualify as nq
        from pg_admin.routes.users_admin import _allotted_sql
        qs = nq.qual_sql(conn)
        return {r['id'] for r in conn.execute(
            f"SELECT u.id FROM pg_users u WHERE COALESCE(u.is_blocked,0) = 0 AND ({qs['below_normal']} OR {qs['unknown']}) "
            f"AND NOT {_allotted_sql('u')}").fetchall()}
    raise ValueError('unknown audience')


def recipients(conn, counts=None, key=None):
    """FREE registered doctors only (founder 2026-10-26): never paid plans (any active paid / counselling plan),
    internal clients, team members, Counselling Desk accounts or staff. One email per address.
    An announcement with an 'audience' is further limited to that group (see _audience_ids)."""
    from pg_admin.data.entitlements import full_news_access
    only = _audience_ids(conn, (ANNOUNCEMENTS.get(key) or {}).get('audience'))
    rows = conn.execute(
        "SELECT u.id, u.name, LOWER(TRIM(COALESCE(u.email,''))) AS email, "
        "  EXISTS (SELECT 1 FROM pg_subscriptions s JOIN pg_plans p ON p.id = s.plan_id "
        "          WHERE s.user_id = u.id AND s.status = 'active' AND p.plan_kind IN ('paid','counselling') "
        "          AND (s.expires_at IS NULL OR s.expires_at > CURRENT_TIMESTAMP)) AS has_plan "
        "FROM pg_users u ORDER BY u.id").fetchall()
    staff = {r['email'] for r in conn.execute(
        "SELECT LOWER(TRIM(email)) AS email FROM employees WHERE COALESCE(email,'') <> ''").fetchall()}
    seen, out = set(), []
    c = {'registered': len(rows), 'no_email': 0, 'paid_internal_team': 0, 'staff_email': 0, 'duplicate_email': 0}
    if only is not None:
        c['in_audience'] = len(only)
        c['not_in_audience'] = 0
    for r in rows:
        if only is not None and r['id'] not in only:
            c['not_in_audience'] += 1; continue
        em = r['email']
        if not em or '@' not in em:
            c['no_email'] += 1; continue
        if r['has_plan'] or full_news_access(conn, r['id']):
            c['paid_internal_team'] += 1; continue
        if em in staff:
            c['staff_email'] += 1; continue
        if em in seen:
            c['duplicate_email'] += 1; continue
        seen.add(em)
        out.append({'email': em, 'name': r['name'] or ''})
    c['free_to_email'] = len(out)
    if counts is not None:
        counts.update(c)
    return out


def send_test(key, to):
    from email_utils import send_email
    a = ANNOUNCEMENTS[key]
    return bool(send_email([to], '[TEST] ' + a['subject'], build_html(key, 'Test Doctor')))


def _send_all(key):
    from email_utils import send_email
    a = ANNOUNCEMENTS[key]
    conn = get_db()
    try:
        ensure_table(conn)
        done = {r['email'] for r in conn.execute(
            "SELECT email FROM pg_announcement_sends WHERE announcement=?", [key]).fetchall()}
        todo = [r for r in recipients(conn, key=key) if r['email'] not in done]
        conn.commit()
        logger.info("announcement %s → %s recipient(s)", key, len(todo))
        from pg_admin import email_tracking as ET
        for r in todo:
            ok = 0
            try:
                html, tok = ET.wrap(conn, build_html(key, r['name']), kind='announcement', email=r['email'],
                                    subject=a['subject'], ref_label=key)
                ok = 1 if send_email([r['email']], a['subject'], html) else 0
                ET.mark_sent(conn, tok, ok)
            except Exception as e:
                logger.error("announcement %s: %s failed: %s", key, r['email'], e)
            conn.execute("INSERT INTO pg_announcement_sends (announcement, email, ok) VALUES (?,?,?) "
                         "ON CONFLICT (announcement, email) DO NOTHING", [key, r['email'], ok])
            conn.commit()
            time.sleep(0.4)          # Resend: 2 requests / second
        logger.info("announcement %s done", key)
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logger.error("announcement %s: %s", key, e)
    finally:
        conn.close()


def start_send_all(key):
    threading.Thread(target=_send_all, args=(key,), daemon=True).start()


def status(key):
    conn = get_db()
    try:
        ensure_table(conn)
        conn.commit()
        r = conn.execute("SELECT COUNT(*) AS n, COALESCE(SUM(ok),0) AS ok FROM pg_announcement_sends "
                         "WHERE announcement=?", [key]).fetchone()
        counts = {}
        n = len(recipients(conn, counts, key=key))
        return {'recipients': n, 'breakdown': counts, 'sent': int(r['ok'] or 0),
                'failed': int(r['n'] or 0) - int(r['ok'] or 0)}
    finally:
        conn.close()
