"""Registered Doctors → Activity log (founder 2026-12-03): every doctor's logins, log-outs, dashboard-active days and
profile changes, newest first, filterable (what / when / who changed / NEET qualified / allotted / type / search) with
an Excel of exactly what is filtered. "One row per doctor" = each doctor's latest matching entry — the list the team
uses for bulk "please update your profile" messages.

Reads pg_login_log, pg_user_events, pg_profile_edit_log (see pg_admin/data/profile_history.py). Read-only.
"""
import logging
from datetime import timedelta
from html import escape

from flask import request, redirect, url_for, flash
from core.auth import login_required
from db import get_db

KINDS = {'change': 'Profile changes', 'login': 'Logins', 'signup': 'Sign-ups', 'logout': 'Log-outs',
         'active': 'Active on the dashboard (one line per day)'}
WINDOWS = {'today': 'Today', '2d': 'Today + yesterday', '7d': 'Last 7 days', '30d': 'Last 30 days', 'all': 'All time'}
BY = {'doctor': 'Changed by the doctor', 'team': 'Changed by the team / Desk / system'}
_IST_TODAY_START = "((NOW() AT TIME ZONE 'Asia/Kolkata')::date - INTERVAL '330 minutes')"   # 00:00 IST as UTC
_WIN_SQL = {'today': f"x.at >= {_IST_TODAY_START}",
            '2d': f"x.at >= {_IST_TODAY_START} - INTERVAL '1 day'",
            '7d': "x.at >= NOW() AT TIME ZONE 'UTC' - INTERVAL '7 days'",
            '30d': "x.at >= NOW() AT TIME ZONE 'UTC' - INTERVAL '30 days'"}
_EVENTS = """(
  SELECT l.user_id, l.created_at AS at, CASE WHEN l.is_new = 1 THEN 'signup' ELSE 'login' END AS kind,
         '' AS field, '' AS old_value, '' AS new_value, '' AS by_name, '' AS src, 0 AS n
    FROM pg_login_log l WHERE l.user_id IS NOT NULL
  UNION ALL
  SELECT e.user_id, e.changed_at, 'change', e.field, COALESCE(e.old_value,''), COALESCE(e.new_value,''),
         COALESCE(e.changed_by,''), COALESCE(e.source,''), 0
    FROM pg_profile_edit_log e
  UNION ALL
  SELECT v.user_id, v.created_at, 'logout', '', '', '', '', '', 0
    FROM pg_user_events v WHERE v.event_type = 'logout' AND v.user_id IS NOT NULL
  UNION ALL
  SELECT v.user_id, MAX(v.created_at), 'active', '', '', '', '', STRING_AGG(DISTINCT NULLIF(v.section,''), ', '), COUNT(*)
    FROM pg_user_events v WHERE v.event_type <> 'logout' AND v.user_id IS NOT NULL
   GROUP BY v.user_id, (v.created_at + INTERVAL '330 minutes')::date
) x"""


def _ist(dt):
    return dt + timedelta(hours=5, minutes=30) if dt else None


def _what(r):
    from pg_admin.data import profile_history as PH
    k = r['kind']
    if k == 'change':
        if r['field'] == 'photo_url':
            det = 'photo changed' if r['new_value'] else 'photo removed'
        elif r['field'] == 'neet_scorecard_key':
            det = 'scorecard uploaded'
        else:
            det = f"{r['old_value'] or '(empty)'} → {r['new_value'] or '(empty)'}"
        who = f"Team: {r['by_name']}" if r['src'] == 'admin' and r['by_name'] else PH.source_label(r['src'])
        return f"Changed {PH.label(r['field'])}", det, who
    if k == 'active':
        return f"Active on the dashboard — {r['n']} action{'s' if r['n'] != 1 else ''}", (r['src'] or '')[:200], ''
    return {'login': 'Logged in', 'signup': 'Signed up (first login)', 'logout': 'Logged out'}[k], '', ''


_RCUT = {}   # revised cut-off rank, set by _query for _qual_text


def _query(conn, args, limit):
    from pg_admin.routes import users_admin as ua
    from pg_admin import neet_qualify as nq
    kind, win, by = args.get('kind', ''), args.get('win', '7d'), args.get('by', '')
    qual, allot, typ, q = args.get('qual', ''), args.get('allot', ''), args.get('type', ''), (args.get('q') or '').strip()
    per_doc = args.get('per') == 'doctor'
    conds, params = [], []
    if kind in KINDS:
        conds.append("x.kind = ?"); params.append(kind)
    if win in _WIN_SQL:
        conds.append(_WIN_SQL[win])
    _doc = "(LEFT(x.src, 12) = 'goocampus.in' OR x.src = 'my_allotments')"   # doctor's own (see PH.is_doctor)
    if by == 'doctor':
        conds.append(f"x.kind = 'change' AND {_doc}")
    elif by == 'team':
        conds.append(f"x.kind = 'change' AND NOT {_doc}")
    if qual in ua._QUAL_LABELS:
        conds.append(nq.qual_sql(conn)[qual])
    elif qual == 'nq_or_none':          # the email audience: not qualified OR no score and no rank
        qs = nq.qual_sql(conn)
        conds.append(f"({qs['below_normal']} OR {qs['unknown']})")
    if allot in ('yes', 'no'):
        has = ua._allotted_sql()
        conds.append(has if allot == 'yes' else f"NOT {has}")
    if typ in ('team', 'internal', 'paid', 'free'):
        conds.append(f"({ua._category_case('u')}) = ?"); params.append(typ)
    if q:
        conds.append("(u.name ILIKE ? OR u.mobile ILIKE ? OR u.email ILIKE ?)"); params += [f'%{q}%'] * 3
    where = (' WHERE ' + ' AND '.join(conds)) if conds else ''
    cols = (f"x.*, u.name, u.mobile, u.email, u.state, u.neet_pg_rank, u.neet_pg_score, u.home_state_rank, "
            f"({ua._category_case('u')}) AS doc_type")
    if per_doc:
        sql = (f"SELECT * FROM (SELECT DISTINCT ON (x.user_id) {cols} FROM {_EVENTS} JOIN pg_users u ON u.id = x.user_id"
               f"{where} ORDER BY x.user_id, x.at DESC) t ORDER BY t.at DESC LIMIT {int(limit)}")
    else:
        sql = f"SELECT {cols} FROM {_EVENTS} JOIN pg_users u ON u.id = x.user_id{where} ORDER BY x.at DESC LIMIT {int(limit)}"
    _RCUT['r'] = nq.revised_cutoff_rank(conn)
    return [dict(r) for r in conn.execute(sql, tuple(params)).fetchall()], nq.cutoff_rank(conn)


def _qual_text(r, cut):
    from pg_admin import neet_qualify as nq
    st = nq.status(r.get('neet_pg_score') or 0, r.get('neet_pg_rank') or 0, cut, _RCUT.get('r'))
    return nq.STATUS_TEXT.get(st, 'No score or rank')


@login_required
def activity_log():
    from pg_admin.routes import users_admin as ua
    from pg_admin import allotments as _al
    user = ua._require_users_section('view')
    if not user:
        flash('Access required', 'error')
        return redirect(url_for('dashboard'))
    args = request.args
    excel = args.get('export') == 'xlsx'
    conn = get_db()
    try:
        _al.ensure(conn)
        rows, cut = _query(conn, args, 20000 if excel else 500)
        if excel:
            return _excel(rows, cut)
    except Exception as e:
        conn.rollback()
        logging.error("activity_log: %s", e)
        flash('Could not load the activity log.', 'error')
        return redirect('/admin/pg/users')
    finally:
        conn.close()

    def opt(name, choices, cur, blank):
        o = f'<option value="">{escape(blank)}</option>' + ''.join(
            f'<option value="{k}"{" selected" if k == cur else ""}>{escape(v)}</option>' for k, v in choices.items())
        return f'<select name="{name}" onchange="this.form.submit()">{o}</select>'
    from pg_admin.routes.users_admin import _QUAL_LABELS
    quals = dict(_QUAL_LABELS); quals['nq_or_none'] = 'Below 262 (revised + not qualified) + no score/rank'
    win = args.get('win', '7d')
    form = (f'<form method="get" class="f">{opt("kind", KINDS, args.get("kind", ""), "Everything")}'
            f'<select name="win" onchange="this.form.submit()">' + ''.join(
                f'<option value="{k}"{" selected" if k == win else ""}>{v}</option>' for k, v in WINDOWS.items()) + '</select>'
            f'{opt("by", BY, args.get("by", ""), "Changed by anyone")}'
            f'{opt("qual", quals, args.get("qual", ""), "Any NEET status")}'
            f'{opt("allot", {"no": "No seat allotted", "yes": "Seat allotted"}, args.get("allot", ""), "Allotted or not")}'
            f'{opt("type", {"free": "Free", "paid": "Paid", "internal": "Internal", "team": "Team"}, args.get("type", ""), "All types")}'
            f'<label style="font-size:13px"><input type="checkbox" name="per" value="doctor" onchange="this.form.submit()"'
            f'{" checked" if args.get("per") == "doctor" else ""}> One row per doctor (latest)</label>'
            f'<input name="q" value="{escape(args.get("q", ""))}" placeholder="Search name / mobile / email">'
            f'<button>Filter</button></form>')
    xurl = request.full_path + ('&' if '?' in request.full_path else '?') + 'export=xlsx'
    trs = []
    for r in rows:
        what, det, who = _what(r)
        at = _ist(r['at'])
        trs.append(f"<tr><td style='white-space:nowrap'>{at.strftime('%d %b %Y, %I:%M %p') if at else ''}</td>"
                   f"<td><a href='/admin/pg/users/{r['user_id']}#history'>{escape(r['name'] or '(no name)')}</a>"
                   f"<div class='s'>{escape(r['mobile'] or '')}</div></td><td>{escape((r['doc_type'] or '').capitalize())}</td>"
                   f"<td>{_qual_text(r, cut)}</td><td>{escape(what)}</td><td>{escape(det)}</td><td>{escape(who)}</td></tr>")
    body = ''.join(trs) or "<tr><td colspan=7 style='color:#6b7280'>Nothing recorded for this filter.</td></tr>"
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Doctor activity log</title>
<style>body{{font-family:system-ui,sans-serif;max-width:1250px;margin:20px auto;padding:0 16px;color:#1f2937}}
table{{border-collapse:collapse;width:100%;font-size:13px}}td,th{{border-bottom:1px solid #e5e7eb;padding:6px 8px;text-align:left;vertical-align:top}}
th{{background:#1e3a5f;color:#fff;position:sticky;top:0}}.s{{color:#6b7280;font-size:12px}}a{{color:#1e3a5f}}
.f{{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:10px 0}}.f select,.f input{{padding:6px;border:1px solid #d1d5db;border-radius:6px}}
.f button,.x{{background:#F58220;color:#fff;border:0;padding:7px 14px;border-radius:6px;text-decoration:none;font-size:14px;cursor:pointer}}</style></head><body>
<p><a href="/admin/pg/users">← Registered Doctors</a></p>
<h2 style="margin-bottom:4px">Doctor activity log</h2>
<p class="s">Logins, log-outs, days active on the dashboard and every profile change, for every doctor, newest first (IST).
Logins recorded since 27 Oct 2026; the doctor's own profile edits and log-outs since 3 Dec 2026.
Showing {len(rows)}{' (first 500 — the Excel has all)' if len(rows) >= 500 else ''}.</p>
{form}<p><a class="x" href="{escape(xurl)}">⬇ Download this list (Excel)</a></p>
<table><tr><th>When (IST)</th><th>Doctor</th><th>Type</th><th>NEET status</th><th>What</th><th>Details</th><th>By</th></tr>{body}</table>
</body></html>"""


def _excel(rows, cut):
    import io
    from datetime import datetime
    from flask import send_file
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font, PatternFill
    from core.helpers import format_dr_name

    def clean(v):
        return ILLEGAL_CHARACTERS_RE.sub('', v) if isinstance(v, str) else v
    wb = Workbook()
    ws = wb.active
    ws.title = 'Activity'
    head = ['S.No', 'When (IST)', 'Doctor', 'Mobile', 'Email', 'Type', 'Home state', 'NEET status', 'Score', 'AIR',
            'Home-state rank', 'What', 'Details', 'By']
    ws.append(head)
    for c in ws[1]:
        c.font, c.fill = Font(bold=True, color='FFFFFF'), PatternFill('solid', fgColor='1E3A5F')
    ws.freeze_panes = 'C2'
    for i, r in enumerate(rows, 1):
        what, det, who = _what(r)
        at = _ist(r['at'])
        ws.append([clean(x) for x in (
            i, at.strftime('%d-%b-%Y %H:%M') if at else '', format_dr_name(r['name']) if r['name'] else '',
            r['mobile'] or '', r['email'] or '', (r['doc_type'] or '').capitalize(), r['state'] or '',
            _qual_text(r, cut), r['neet_pg_score'] or '', r['neet_pg_rank'] or '', r['home_state_rank'] or '',
            what, det, who)])
    for col, w in zip('ABCDEFGHIJKLMN', (6, 18, 28, 14, 28, 10, 16, 22, 8, 10, 12, 34, 40, 26)):
        ws.column_dimensions[col].width = w
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name=f"doctor_activity_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx",
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
