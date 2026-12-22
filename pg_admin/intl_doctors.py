"""goocampus.in Admin → International Pathways → International Registered Doctors (founder 2026-12-22).

One list of every doctor who has touched the International dashboard, free or paid, so the team can follow up:
  who they are · which countries · Paid (which guides, till when) / Free · checkout started but not paid ·
  planner progress · documents uploaded · Career File details · e-book pages read · interest clicks (locked
  chapter, upgrade, CV download, conferences … sent by the website to /api/pg/track with section='international') ·
  support requests · the shared follow-up status (same thread as Registered Doctors / Inquiries).
Second tab: website enquiries for International that came from the public pages (Sales → Inquiries rows whose
interest is "International — <country>"), with whether that person has signed up.

Read-only: nothing here changes any doctor's data. Grant: Access Master → goocampus.in Admin → intl_doctors.
"""
import io
import json
import logging
import re
from datetime import datetime, timedelta

from flask import request, render_template, redirect, url_for, flash, send_file

from db import get_db
from core.users import get_user
from core.auth import login_required

logger = logging.getLogger(__name__)
IST = timedelta(hours=5, minutes=30)

# what the website sends as event_type with section='international' (shown in plain words)
EVENT_LABELS = {
    'locked_chapter': 'Tapped a locked chapter', 'upgrade_click': 'Tapped Upgrade', 'pricing_view': 'Opened pricing',
    'checkout_open': 'Opened checkout', 'checkout_dismissed': 'Closed checkout without paying',
    'cv_download_locked': 'Tapped CV download (locked)', 'conferences_locked': 'Tapped more conferences (locked)',
    'enquire_click': 'Tapped Enquire / Talk to a counsellor', 'country_open': 'Opened a country',
    'planner_open': 'Opened the planner', 'start_free_click': 'Tapped Start free (public page)', 'ebook_open': 'Opened the e-book', 'section_view': 'Opened a section',
}
TYPES = {'all': 'All', 'paid': 'Paid', 'free': 'Free', 'checkout': 'Checkout not completed',
         'requested': 'Asked for a call / support', 'interested': 'Tapped locked / upgrade'}
_INTEREST = ('locked_chapter', 'upgrade_click', 'pricing_view', 'checkout_open', 'checkout_dismissed',
             'cv_download_locked', 'conferences_locked', 'enquire_click')


def _require():
    user = get_user()
    if not user:
        return None
    if user.get('is_admin'):
        return user
    try:
        from app import has_section_permission
        if has_section_permission(user, 'goocampus_in', 'intl_doctors', 'view'):
            return user
    except Exception:
        pass
    return None


def _q(conn, sql, params=()):
    """Run a read; a missing table (feature never used yet) gives no rows instead of breaking the page."""
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    except Exception as e:
        logger.warning("intl doctors query: %s", e)
        try: conn.rollback()
        except Exception: pass
        return []


def _jl(v):
    try:
        x = json.loads(v or '[]')
        return x if isinstance(x, list) else []
    except Exception:
        return []


def _ist(v):
    return (v + IST) if isinstance(v, datetime) else None


def _country_labels():
    from pg_admin.pathway_support import COUNTRY_LABELS
    return {k: v for k, v in COUNTRY_LABELS.items() if k}


def collect(conn):
    """[{doctor row}] — every doctor with any International activity, newest activity first."""
    ids = set()
    for sql in ("SELECT DISTINCT user_id FROM pg_pathway_profile",
                "SELECT DISTINCT user_id FROM pg_ebook_access",
                "SELECT DISTINCT user_id FROM pg_ebook_orders",
                "SELECT DISTINCT user_id FROM pg_ebook_views",
                "SELECT DISTINCT user_id FROM pg_pathway_requests",
                "SELECT DISTINCT user_id FROM pg_user_events WHERE section = 'international'",
                "SELECT user_id FROM pg_career_plan WHERE plan IN ('international', 'both')"):
        ids.update(r['user_id'] for r in _q(conn, sql) if r.get('user_id'))
    if not ids:
        return []
    idl = sorted(ids)
    ph = ','.join(['?'] * len(idl))
    users = {r['id']: r for r in _q(conn, f"SELECT * FROM pg_users WHERE id IN ({ph})", tuple(idl))}
    out = {uid: {'id': uid, 'countries': set(), 'paid_codes': [], 'expires': None, 'expired_codes': [],
                 'orders_open': 0, 'last_order': None, 'stages_done': 0, 'docs': 0, 'portfolio': 0, 'pages': 0,
                 'clicks': 0, 'interest': {}, 'last_click': None, 'requests': 0, 'requests_open': 0,
                 'last_active': None} for uid in idl if uid in users}
    if not out:
        return []
    idl = sorted(out)
    ph = ','.join(['?'] * len(idl))
    p = tuple(idl)
    for r in _q(conn, f"SELECT user_id, country FROM pg_pathway_profile WHERE user_id IN ({ph})", p):
        out[r['user_id']]['countries'].add(r['country'])
    for r in _q(conn, f"SELECT user_id, countries FROM pg_career_plan WHERE user_id IN ({ph})", p):
        out[r['user_id']]['countries'].update(c for c in _jl(r['countries']) if isinstance(c, str))
    for r in _q(conn, f"SELECT user_id, ebook_code, MAX(expires_at) AS exp, BOOL_OR(expires_at IS NULL OR "
                      f"expires_at > CURRENT_TIMESTAMP) AS live FROM pg_ebook_access WHERE user_id IN ({ph}) "
                      f"GROUP BY user_id, ebook_code", p):
        d = out[r['user_id']]
        if r['live']:
            d['paid_codes'].append(r['ebook_code'])
            if r['exp'] and (not d['expires'] or r['exp'] > d['expires']):
                d['expires'] = r['exp']
        else:
            d['expired_codes'].append(r['ebook_code'])
    for r in _q(conn, f"SELECT user_id, COUNT(*) AS n, MAX(created_at) AS last FROM pg_ebook_orders WHERE user_id IN "
                      f"({ph}) AND COALESCE(status, '') <> 'paid' GROUP BY user_id", p):
        out[r['user_id']]['orders_open'] = r['n']; out[r['user_id']]['last_order'] = r['last']
    for r in _q(conn, f"SELECT user_id, COUNT(*) AS n FROM pg_pathway_progress WHERE user_id IN ({ph}) AND status = 'done' "
                      f"GROUP BY user_id", p):
        out[r['user_id']]['stages_done'] = r['n']
    for r in _q(conn, f"SELECT user_id, COUNT(*) AS n FROM pg_doctor_documents WHERE user_id IN ({ph}) AND deleted_at IS NULL "
                      f"GROUP BY user_id", p):
        out[r['user_id']]['docs'] = r['n']
    for r in _q(conn, f"SELECT user_id, COUNT(*) AS n FROM pg_portfolio WHERE user_id IN ({ph}) AND deleted_at IS NULL "
                      f"GROUP BY user_id", p):
        out[r['user_id']]['portfolio'] = r['n']
    for r in _q(conn, f"SELECT user_id, COUNT(DISTINCT (ebook_code, chapter_no, page_no)) AS n, MAX(at) AS last "
                      f"FROM pg_ebook_views WHERE user_id IN ({ph}) GROUP BY user_id", p):
        out[r['user_id']]['pages'] = r['n']
        out[r['user_id']]['last_active'] = r['last']
    for r in _q(conn, f"SELECT user_id, event_type, COUNT(*) AS n, MAX(created_at) AS last FROM pg_user_events "
                      f"WHERE section = 'international' AND user_id IN ({ph}) GROUP BY user_id, event_type", p):
        d = out[r['user_id']]
        d['clicks'] += r['n']
        d['interest'][r['event_type']] = r['n']
        if r['last'] and (not d['last_click'] or r['last'] > d['last_click']):
            d['last_click'] = r['last']
    for r in _q(conn, f"SELECT user_id, COUNT(*) AS n, SUM(CASE WHEN status IN ('New','Called','Quoted','Paid',"
                      f"'In progress') THEN 1 ELSE 0 END) AS open FROM pg_pathway_requests WHERE user_id IN ({ph}) "
                      f"GROUP BY user_id", p):
        out[r['user_id']]['requests'] = r['n']; out[r['user_id']]['requests_open'] = int(r['open'] or 0)
    for r in _q(conn, f"SELECT user_id, MAX(created_at) AS last FROM pg_user_events WHERE user_id IN ({ph}) "
                      f"GROUP BY user_id", p):
        d = out[r['user_id']]
        if r['last'] and (not d['last_active'] or r['last'] > d['last_active']):
            d['last_active'] = r['last']
    from core.helpers import format_dr_name
    from pg_admin import followups as FU
    labels = _country_labels()
    rows = []
    for uid in idl:
        d, u = out[uid], users[uid]
        d.update(name=format_dr_name(u.get('name') or '') or '—', mobile=u.get('mobile') or '',
                 email=u.get('email') or '', state=u.get('state') or '', signed_up=u.get('created_at'),
                 is_team=bool(u.get('is_team_member')))
        d['paid'] = bool(d['paid_codes'])
        d['checkout_open'] = d['orders_open'] > 0 and not d['paid']
        d['interested'] = any(d['interest'].get(k) for k in _INTEREST)
        d['country_list'] = sorted(labels.get(c, c) for c in d['countries'] if c)
        d['interest_list'] = [(EVENT_LABELS.get(k, k.replace('_', ' ')), n) for k, n in
                              sorted(d['interest'].items(), key=lambda x: -x[1])]
        rows.append(d)
    try:
        sts = FU.statuses_for(conn, rows)
    except Exception as e:
        logger.warning("intl doctors followups: %s", e)
        try: conn.rollback()
        except Exception: pass
        sts = ['New'] * len(rows)
    for d, st in zip(rows, sts):
        d['followup'] = st
    rows.sort(key=lambda d: d['last_active'] or d['signed_up'] or datetime.min, reverse=True)
    return rows


def website_enquiries(conn):
    """Sales → Inquiries rows from the public International pages ("International — UAE" …), newest first."""
    rows = _q(conn, "SELECT id, lead_name, phone, email, notes, inquiry_status, COALESCE(enquiry_count, 1) AS n, "
                    "created_at, updated_at FROM sales_leads WHERE COALESCE(is_inquiry, 0) = 1 AND notes ILIKE ? "
                    "ORDER BY COALESCE(updated_at, created_at) DESC LIMIT 500", ('%International%',))
    if rows:
        m10s = {re.sub(r'\D', '', r['phone'] or '')[-10:] for r in rows}
        m10s.discard('')
        signed = set()
        if m10s:
            ph = ','.join(['?'] * len(m10s))
            signed = {r['m'] for r in _q(conn, "SELECT RIGHT(regexp_replace(COALESCE(mobile,''),'\\D','','g'),10) AS m "
                                               f"FROM pg_users WHERE RIGHT(regexp_replace(COALESCE(mobile,''),'\\D','','g'),10) IN ({ph})",
                                         tuple(m10s))}
        for r in rows:
            m = re.search(r'International\s*[—-]\s*([^·]+)', r['notes'] or '')
            r['country'] = m.group(1).strip() if m else ''
            r['signed_up'] = re.sub(r'\D', '', r['phone'] or '')[-10:] in signed
    return rows


def _filter(rows, f_type, f_country, q):
    if f_type == 'paid':
        rows = [d for d in rows if d['paid']]
    elif f_type == 'free':
        rows = [d for d in rows if not d['paid']]
    elif f_type == 'checkout':
        rows = [d for d in rows if d['checkout_open']]
    elif f_type == 'requested':
        rows = [d for d in rows if d['requests']]
    elif f_type == 'interested':
        rows = [d for d in rows if d['interested']]
    if f_country:
        rows = [d for d in rows if f_country in d['countries']]
    if q:
        ql = q.lower()
        rows = [d for d in rows if ql in (d['name'] + ' ' + d['mobile'] + ' ' + d['email']).lower()]
    return rows


def public_taps(conn):
    """Logged-out taps on the public International pages (no doctor yet) — counts, last 30 days and all time."""
    rows = _q(conn, "SELECT event_type, COUNT(*) AS n, SUM(CASE WHEN created_at > CURRENT_TIMESTAMP - INTERVAL '30 days' "
                    "THEN 1 ELSE 0 END) AS n30 FROM pg_user_events WHERE section = 'international' AND user_id IS NULL "
                    "GROUP BY event_type ORDER BY n DESC")
    for r in rows:
        r['label'] = EVENT_LABELS.get(r['event_type'], (r['event_type'] or '').replace('_', ' '))
        r['n30'] = int(r['n30'] or 0)
    return rows


@login_required
def admin_list():
    user = _require()
    if not user:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    f_type = request.args.get('type') if request.args.get('type') in TYPES else 'all'
    f_country = (request.args.get('country') or '').strip().lower()
    q = (request.args.get('q') or '').strip()
    tab = 'enquiries' if request.args.get('tab') == 'enquiries' else 'doctors'
    conn = get_db()
    try:
        allrows = collect(conn)
        enquiries = website_enquiries(conn)
        taps = public_taps(conn)
    finally:
        conn.close()
    countries = _country_labels()
    if f_country not in countries:
        f_country = ''
    rows = _filter(allrows, f_type, f_country, q)
    summary = {'all': len(allrows), 'paid': sum(1 for d in allrows if d['paid']),
               'free': sum(1 for d in allrows if not d['paid']),
               'checkout': sum(1 for d in allrows if d['checkout_open']),
               'requested': sum(1 for d in allrows if d['requests']),
               'interested': sum(1 for d in allrows if d['interested']), 'enquiries': len(enquiries)}
    if request.args.get('export') == '1':
        return _export(rows if tab == 'doctors' else None, enquiries if tab == 'enquiries' else None)
    return render_template('pg_admin/intl_doctors.html', rows=rows, enquiries=enquiries, summary=summary, types=TYPES,
                           countries=countries, f_type=f_type, f_country=f_country, q=q, tab=tab, ist=_ist, taps=taps,
                           active_section='goocampus_in')


def _export(rows, enquiries):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active

    def clean(v):
        if isinstance(v, datetime):
            return (v + IST).strftime('%d %b %Y %I:%M %p')
        s = '' if v is None else str(v)
        return re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', s)
    if rows is not None:
        ws.title = 'International doctors'
        ws.append(['S.No', 'Doctor', 'Mobile', 'Email', 'State', 'Countries', 'Paid / Free', 'Guides bought',
                   'Access till', 'Checkout not completed', 'Planner steps done', 'Documents', 'Career File entries',
                   'E-book pages read', 'Interest clicks', 'What they tapped', 'Support requests', 'Follow-up',
                   'Signed up', 'Last active'])
        for i, d in enumerate(rows, 1):
            ws.append([i, d['name'], d['mobile'], d['email'], d['state'], ', '.join(d['country_list']),
                       'Paid' if d['paid'] else 'Free', ', '.join(d['paid_codes']), clean(d['expires']),
                       d['orders_open'] if d['checkout_open'] else 0, d['stages_done'], d['docs'], d['portfolio'],
                       d['pages'], d['clicks'], '; '.join(f'{l} ×{n}' for l, n in d['interest_list']),
                       d['requests'], d['followup'], clean(d['signed_up']), clean(d['last_active'])])
    else:
        ws.title = 'Website enquiries'
        ws.append(['S.No', 'Name', 'Phone', 'Email', 'Country', 'Times enquired', 'Status', 'Signed up on .in',
                   'Notes', 'First enquired', 'Last update'])
        for i, r in enumerate(enquiries or [], 1):
            ws.append([i, r['lead_name'], r['phone'], r['email'], r['country'], r['n'], r['inquiry_status'],
                       'Yes' if r['signed_up'] else 'No', r['notes'], clean(r['created_at']), clean(r['updated_at'])])
    for row in ws.iter_rows():
        for c in row:
            if isinstance(c.value, str):
                c.value = clean(c.value)
    bio = io.BytesIO()
    wb.save(bio)
    bio.seek(0)
    name = 'International_doctors' if rows is not None else 'International_website_enquiries'
    return send_file(bio, as_attachment=True, download_name=f"{name}_{datetime.utcnow():%Y-%m-%d}.xlsx",
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@login_required
def admin_detail(user_id):
    """One doctor's International timeline: what they bought, tried to buy, asked for, tapped and filled in."""
    user = _require()
    if not user:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    conn = get_db()
    try:
        rows = [d for d in collect(conn) if d['id'] == user_id]
        if not rows:
            flash('This doctor has no International activity yet.', 'error')
            return redirect(url_for('pg_intl_doctors'))
        d = rows[0]
        events = _q(conn, "SELECT event_type, detail, created_at FROM pg_user_events WHERE section = 'international' "
                          "AND user_id = ? ORDER BY id DESC LIMIT 100", (user_id,))
        for e in events:
            e['label'] = EVENT_LABELS.get(e['event_type'], (e['event_type'] or '').replace('_', ' '))
            try:
                det = json.loads(e['detail']) if e['detail'] else {}
            except Exception:
                det = {}
            e['what'] = ', '.join(f'{k}: {v}' for k, v in det.items()) if isinstance(det, dict) else str(det)[:200]
        orders = _q(conn, "SELECT ebook_code, payable, status, created_at, paid_at FROM pg_ebook_orders WHERE user_id = ? "
                          "ORDER BY id DESC LIMIT 50", (user_id,))
        access = _q(conn, "SELECT ebook_code, starts_at, expires_at, source FROM pg_ebook_access WHERE user_id = ? "
                          "ORDER BY id DESC LIMIT 50", (user_id,))
        requests_ = _q(conn, "SELECT country, kind, service, status, created_at, ask_count FROM pg_pathway_requests "
                             "WHERE user_id = ? ORDER BY id DESC LIMIT 50", (user_id,))
        progress = _q(conn, "SELECT p.country, COUNT(*) FILTER (WHERE p.status = 'done') AS done, "
                            "COUNT(*) FILTER (WHERE p.status = 'doing') AS doing FROM pg_pathway_progress p "
                            "WHERE p.user_id = ? GROUP BY p.country", (user_id,))
        from pg_admin.career_vault import DOC_TYPES
        labels = {c: l for c, l, _k in DOC_TYPES}
        docs = _q(conn, "SELECT doc_type, COUNT(*) AS n, MAX(created_at) AS last FROM pg_doctor_documents "
                        "WHERE user_id = ? AND deleted_at IS NULL GROUP BY doc_type ORDER BY doc_type", (user_id,))
        for x in docs:
            x['label'] = labels.get(x['doc_type'], x['doc_type'])
    finally:
        conn.close()
    return render_template('pg_admin/intl_doctor_detail.html', d=d, events=events, orders=orders, access=access,
                           requests_=requests_, progress=progress, docs=docs, countries=_country_labels(), ist=_ist,
                           active_section='goocampus_in')


def register(app):
    app.add_url_rule('/admin/pg/intl-doctors', 'pg_intl_doctors', admin_list, methods=['GET'])
    app.add_url_rule('/admin/pg/intl-doctors/<int:user_id>', 'pg_intl_doctor_detail', admin_detail, methods=['GET'])
