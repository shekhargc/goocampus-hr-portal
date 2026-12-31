"""Registered Doctors → "Not qualified" tab (founder 2026-12-04).

Doctors who are NOT qualified in NEET-PG 2026 (score below 262, or a rank worse than the cut-off rank) plus those who
gave no score and no rank, with NO seat allotted and not blocked — the same group the 3 Dec "update your profile"
email went to. Ordered by the doctor's OWN latest activity (login, own profile change, dashboard use): whoever was
active most recently is on top; doctors who never logged in sink to the bottom (newest sign-ups first among them).
A team edit does not move a doctor up. Excel of exactly what is filtered, for bulk WhatsApp / email. Read-only.
"""
import io
import logging
from datetime import datetime, timedelta

from flask import request, redirect, url_for, flash, render_template, session, send_file
from core.auth import login_required
from db import get_db

SHOW = {'': 'Below 262 + no score/rank', 'revised': 'Qualified under revised cut-off (226–261) only',
        'no': 'Not qualified (below 226) only', 'unknown': 'No score or rank only'}
ACTIVE = {'': 'Any activity', '7d': 'Active in the last 7 days', '30d': 'Active in the last 30 days',
          'idle30': 'Not active for 30+ days', 'never': 'Never logged in'}
TYPES = {'doctors': 'All doctors (no team)', 'free': 'Free', 'paid': 'Paid', 'internal': 'Internal', 'all': 'Everyone incl. team'}

_RCUT = {}   # revised cut-off rank for _extra (set by _rows)

_ACT = """
  LEFT JOIN (SELECT user_id, MAX(created_at) AS last_login, COUNT(*) AS logins FROM pg_login_log
              WHERE user_id IS NOT NULL GROUP BY user_id) ll ON ll.user_id = u.id
  LEFT JOIN (SELECT user_id, MAX(changed_at) AS last_change FROM pg_profile_edit_log
              WHERE LEFT(COALESCE(source,''), 12) = 'goocampus.in' OR source = 'my_allotments'
              GROUP BY user_id) ch ON ch.user_id = u.id
  LEFT JOIN (SELECT user_id, MAX(created_at) AS last_event FROM pg_user_events
              WHERE user_id IS NOT NULL GROUP BY user_id) ev ON ev.user_id = u.id"""


def _rows(conn, args):
    from pg_admin.routes import users_admin as ua
    from pg_admin import neet_qualify as nq
    qs = nq.qual_sql(conn)
    show, act, typ = args.get('show', ''), args.get('active', ''), args.get('type', 'doctors')
    q = (args.get('q') or '').strip()
    conds = ["COALESCE(u.is_blocked,0) = 0", f"NOT {ua._allotted_sql()}"]
    conds.append(qs[show] if show in ('revised', 'no', 'unknown') else f"({qs['below_normal']} OR {qs['unknown']})")
    cat = f"({ua._category_case('u')})"
    params = []
    if typ in ('free', 'paid', 'internal'):
        conds.append(f"{cat} = ?"); params.append(typ)
    elif typ != 'all':
        conds.append(f"{cat} <> 'team'")
    last = "GREATEST(ll.last_login, ch.last_change, ev.last_event)"
    if act == '7d':
        conds.append(f"{last} >= NOW() AT TIME ZONE 'UTC' - INTERVAL '7 days'")
    elif act == '30d':
        conds.append(f"{last} >= NOW() AT TIME ZONE 'UTC' - INTERVAL '30 days'")
    elif act == 'idle30':
        conds.append(f"{last} < NOW() AT TIME ZONE 'UTC' - INTERVAL '30 days'")
    elif act == 'never':
        conds.append("ll.last_login IS NULL AND ev.last_event IS NULL")
    if q:
        conds.append("(u.name ILIKE ? OR u.mobile ILIKE ? OR u.email ILIKE ?)"); params += [f'%{q}%'] * 3
    sql = (f"SELECT u.id, u.name, u.mobile, u.email, u.state, u.neet_pg_score, u.neet_pg_rank, u.home_state_rank, "
           f"u.guidance_nudge_done_at, u.guidance_nudge_shown_n, u.guidance_nudge_later_n, "
           f"u.profile_popup_shown_n, u.profile_popup_closed_n, u.profile_popup_first_shown_at, "
           f"u.neet_scorecard_key, u.neet_scorecard_at, u.score_gate_at, u.neet_scorecard_ask_action, "
           f"u.created_at, {cat} AS doc_type, ll.last_login, COALESCE(ll.logins,0) AS logins, ch.last_change, "
           f"ev.last_event, {last} AS last_active FROM pg_users u {_ACT} WHERE {' AND '.join(conds)} "
           f"ORDER BY {last} DESC NULLS LAST, u.created_at DESC NULLS LAST, u.id DESC")
    rows = [dict(r) for r in conn.execute(sql, tuple(params)).fetchall()]
    cut = nq.cutoff_rank(conn)
    _RCUT['r'] = nq.revised_cutoff_rank(conn)
    for r in rows:
        r.update(_extra(r, cut))
    return rows


def _ist(dt):
    return dt + timedelta(hours=5, minutes=30) if dt else None


def _m10(v):
    d = ''.join(c for c in (v or '') if c.isdigit())
    return d[-10:] if len(d) >= 10 else ''


def _extra(r, cut):
    from pg_admin import neet_qualify as nq
    st = nq.status(r.get('neet_pg_score') or 0, r.get('neet_pg_rank') or 0, cut, _RCUT.get('r'))
    qual = nq.STATUS_TEXT.get(st, 'No score or rank') if st else 'No score or rank'
    la = r.get('last_active')
    what = ''
    if la:
        what = ('Updated profile' if la == r.get('last_change') else
                'Logged in' if la == r.get('last_login') else 'Used the dashboard')
    from pg_admin.data import guidance_nudge as GN
    return {'nudge': GN.label(r), 'rs_popup': GN.profile_popup_label(r), 'qual_text': qual, 'last_ist': _ist(la), 'last_what': what, 'reg_ist': _ist(r.get('created_at')),
            'mobile10': _m10(r.get('mobile'))}


@login_required
def not_qualified():
    from pg_admin.routes import users_admin as ua
    from pg_admin import allotments as _al
    user = ua._require_users_section('view')
    if not user:
        flash('Access required', 'error')
        return redirect(url_for('dashboard'))
    args = request.args
    excel = args.get('export') == 'xlsx'
    if not excel:
        session['pg_users_back'] = request.full_path      # profile's "← back" returns here
    conn = get_db()
    rows, counts, fu, gate_on = [], {}, {}, None
    try:
        _al.ensure(conn)
        from pg_admin.data import guidance_nudge as _GN, neet_scorecard as _NS
        _GN.ensure_cols(conn)
        _NS.ensure_cols(conn)
        gate_on = _NS.on_since(conn)
        rows = _rows(conn, args)
        try:
            from pg_admin import followups as _fu
            allrows = _fu.crm_rows(conn)
            counts = _fu.crm_counts(allrows)
            fu = {c.get('mobile10'): c.get('status') or '' for c in allrows}
        except Exception as e:
            logging.warning("not_qualified crm: %s", e)
            conn.rollback()
        for r in rows:
            r['fu_status'] = fu.get(r['mobile10'], '')
        if excel:
            return _excel(rows)
    except Exception as e:
        conn.rollback()
        logging.error("not_qualified: %s", e)
        flash('Could not load the not-qualified list.', 'error')
        return redirect('/admin/pg/users')
    finally:
        conn.close()
    counts = dict(counts or {})
    if not any(args.get(k) for k in ('show', 'active', 'q')) and args.get('type', 'doctors') == 'doctors':
        counts['nq'] = len(rows)
    never = sum(1 for r in rows if not r['last_login'] and not r['last_event'])
    xurl = request.full_path + ('&' if '?' in request.full_path else '?') + 'export=xlsx'
    uploaded = sum(1 for r in rows if r.get('neet_scorecard_key'))
    return render_template('pg_admin/users_not_qualified.html', rows=rows, counts=counts, active='nq',
                           gate_on=_ist(gate_on), uploaded=uploaded, is_admin=bool(user.get('is_admin')),
                           never=never, args=args, SHOW=SHOW, ACTIVE=ACTIVE, TYPES=TYPES, xurl=xurl,
                           active_section='goocampus_in')


def _excel(rows):
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font, PatternFill
    from core.helpers import format_dr_name
    from pg_admin.routes.users_admin import _CATEGORY_LABELS

    def clean(v):
        return ILLEGAL_CHARACTERS_RE.sub('', v) if isinstance(v, str) else v
    wb = Workbook()
    ws = wb.active
    ws.title = 'Not qualified'
    ws.append(['S.No', 'Doctor', 'Mobile', 'Email', 'Type', 'Home state', 'NEET status', 'Score', 'AIR',
               'Home-state rank', 'Last active (IST)', 'Last activity', 'Logins', 'Registered (IST)', 'Follow-up status',
               'Rank/score pop-up', 'Profile pop-up', 'NEET scorecard'])
    for c in ws[1]:
        c.font, c.fill = Font(bold=True, color='FFFFFF'), PatternFill('solid', fgColor='1E3A5F')
    ws.freeze_panes = 'C2'
    for i, r in enumerate(rows, 1):
        ws.append([clean(x) for x in (
            i, format_dr_name(r['name']) if (r['name'] or '').strip() else '', r['mobile'] or '', r['email'] or '',
            _CATEGORY_LABELS.get(r['doc_type'], r['doc_type'] or ''), r['state'] or '', r['qual_text'],
            r['neet_pg_score'] or '', r['neet_pg_rank'] or '', r['home_state_rank'] or '',
            r['last_ist'].strftime('%d-%b-%Y %H:%M') if r['last_ist'] else 'Never logged in', r['last_what'],
            r['logins'] or 0, r['reg_ist'].strftime('%d-%b-%Y %H:%M') if r['reg_ist'] else '', r['fu_status'], r['rs_popup'], r['nudge'],
            ('Uploaded ' + _ist(r['neet_scorecard_at']).strftime('%d-%b-%Y')) if r.get('neet_scorecard_key') and r.get('neet_scorecard_at')
            else ('Uploaded' if r.get('neet_scorecard_key') else ('Skipped (Later)' if r.get('neet_scorecard_ask_action') == 'later' else '')))])
    for col, w in zip('ABCDEFGHIJKLMNOPQR', (6, 28, 15, 28, 10, 16, 22, 8, 10, 12, 18, 18, 8, 18, 16, 18, 18, 16)):
        ws.column_dimensions[col].width = w
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    stamp = (datetime.utcnow() + timedelta(hours=5, minutes=30)).strftime('%Y-%m-%d_%H%M')
    return send_file(buf, as_attachment=True, download_name=f'not_qualified_doctors_{stamp}.xlsx',
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@login_required
def scorecard_switch():
    """Admin: turn the NEET rank/score/scorecard rule ON / OFF (pg_admin/data/neet_scorecard.py)."""
    from pg_admin.routes.users_admin import _require_admin
    from pg_admin.data import neet_scorecard as _NS
    admin = _require_admin()
    if not admin:
        flash('Admin access required', 'error')
        return redirect(url_for('dashboard'))
    on = request.form.get('on') == '1'
    conn = get_db()
    try:
        _NS.ensure_cols(conn)
        _NS.set_switch(conn, on, admin.get('name') or 'admin')
        logging.info("scorecard rule switched %s by %s", 'ON' if on else 'OFF', admin.get('name'))
        flash('Rank + score + scorecard rule is now ' + ('ON' if on else 'OFF') + '.', 'success')
    except Exception as e:
        conn.rollback()
        logging.error("scorecard_switch: %s", e)
        flash('Could not change the switch.', 'error')
    finally:
        conn.close()
    return redirect('/admin/pg/users/not-qualified')


@login_required
def scorecard_view(user_id):
    """Team: open a doctor's uploaded NEET-PG scorecard (signed R2 link, 15 min)."""
    from pg_admin.routes.users_admin import _require_users_section
    from pg_admin.data.big_files import r2_redirect
    if not _require_users_section('view'):
        flash('Access required', 'error')
        return redirect(url_for('dashboard'))
    conn = get_db()
    try:
        r = conn.execute("SELECT neet_scorecard_key FROM pg_users WHERE id = ?", (user_id,)).fetchone()
        key = (r['neet_scorecard_key'] if r else '') or ''
    except Exception:
        conn.rollback(); key = ''
    finally:
        conn.close()
    resp = r2_redirect(key) if key else None
    if not resp:
        flash('No scorecard uploaded (or storage unavailable).', 'error')
        return redirect(f'/admin/pg/users/{user_id}')
    return resp
