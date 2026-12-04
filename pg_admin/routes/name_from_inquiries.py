"""Registered Doctors → "Names from inquiries" (founder 2026-12-04).

Many doctors signed up on goocampus.in (mobile + OTP) without typing a name, but had earlier sent an inquiry with
their name. This matches the registered doctor's mobile (last 10 digits) to Sales inquiries / leads and copies that
name into the doctor's profile — ONLY where the profile name is still blank. Nothing is overwritten.

GET  = preview (nothing saved): every blank-name doctor with a matching inquiry name.
POST = admin "Apply": fills those names, each logged in the doctor's Profile history (source 'inquiry_name').
Re-runnable any time for new sign-ups.
"""
import logging
import re
from html import escape

from flask import request, redirect, url_for, flash
from core.auth import login_required
from db import get_db

_M10 = "RIGHT(regexp_replace(COALESCE({c},''),'[^0-9]','','g'),10)"
_JUNK = re.compile(r'^(test|na|n/?a|none|nil|doctor|dr|unknown|-+|\.+)$', re.I)


def _clean(name):
    """Inquiry name → profile name: trimmed, 'Dr.' prefix removed, junk/phone/email-like values rejected ('')."""
    n = ' '.join((name or '').split())
    n = re.sub(r'^(dr\.?\s+|dr\.)', '', n, flags=re.I).strip(' .,-')
    if not n or len(n) < 2 or len(n) > 80 or '@' in n or sum(c.isdigit() for c in n) > 2 or _JUNK.match(n):
        return ''
    return n


def _matches(conn):
    """[{id, mobile, created_at, inq_name, clean, src}] — blank-name doctors whose mobile matches an inquiry/lead name.
    Latest website inquiry wins; otherwise the latest sales lead."""
    m_u, m_l = _M10.format(c='u.mobile'), _M10.format(c='sl.phone')
    rows = conn.execute(
        f"SELECT DISTINCT ON (u.id) u.id, u.mobile, u.created_at, sl.lead_name AS inq_name, "
        f"CASE WHEN COALESCE(sl.is_inquiry,0) = 1 THEN 'Inquiry' ELSE 'Sales lead' END AS src, sl.id AS lead_id "
        f"FROM pg_users u JOIN sales_leads sl ON {m_l} = {m_u} "
        f"WHERE COALESCE(TRIM(u.name),'') = '' AND LENGTH({m_u}) = 10 AND COALESCE(TRIM(sl.lead_name),'') <> '' "
        f"ORDER BY u.id, COALESCE(sl.is_inquiry,0) DESC, sl.created_at DESC NULLS LAST, sl.id DESC").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d['clean'] = _clean(d['inq_name'])
        out.append(d)
    return out


@login_required
def name_from_inquiries():
    from pg_admin.routes.users_admin import _require_admin
    admin = _require_admin()
    if not admin:
        flash('Admin access required', 'error')
        return redirect(url_for('dashboard'))
    conn = get_db()
    try:
        rows = _matches(conn)
        if request.method == 'POST':
            from pg_admin.data import profile_history as _PH
            n = 0
            for r in rows:
                if not r['clean']:
                    continue
                cur = conn.execute("UPDATE pg_users SET name = ?, updated_by = ?, updated_at = CURRENT_TIMESTAMP "
                                   "WHERE id = ? AND COALESCE(TRIM(name),'') = ''",
                                   (r['clean'], (admin.get('name') or 'admin') + ' (from inquiry)', r['id']))
                if getattr(cur, 'rowcount', 1):
                    _PH.log_changes(conn, r['id'], {'name': ''}, {'name': r['clean']},
                                    admin.get('name') or 'admin', 'inquiry_name')
                    n += 1
            conn.commit()
            logging.info("name_from_inquiries: filled %s names", n)
            flash(f'Filled {n} doctor names from their inquiries. Each is in the doctor\'s Profile history.', 'success')
            return redirect('/admin/pg/users/name-from-inquiries')
    except Exception as e:
        conn.rollback()
        logging.error("name_from_inquiries: %s", e)
        flash('Could not load the name matches.', 'error')
        return redirect('/admin/pg/users')
    finally:
        conn.close()

    good = [r for r in rows if r['clean']]
    skip = [r for r in rows if not r['clean']]

    def tr(i, r, ok):
        reg = (r['created_at'].strftime('%d %b %Y') if hasattr(r['created_at'], 'strftime') else '')
        return (f"<tr><td>{i}</td><td><a href='/admin/pg/users/{r['id']}'>#{r['id']}</a></td><td>{escape(r['mobile'] or '')}</td>"
                f"<td>{reg}</td><td>{escape(r['inq_name'] or '')}</td>"
                f"<td><b>{escape('Dr. ' + r['clean']) if ok else '<span style=color:#b91c1c>skipped — not a real name</span>'}</b></td>"
                f"<td>{r['src']}</td></tr>")
    head = "<tr><th>#</th><th>Doctor</th><th>Mobile</th><th>Registered</th><th>Name in inquiry</th><th>Will show as</th><th>From</th></tr>"
    body_good = ''.join(tr(i, r, True) for i, r in enumerate(good, 1)) or \
        "<tr><td colspan=7 style='color:#6b7280'>No blank-name doctors with a matching inquiry name.</td></tr>"
    body_skip = ''.join(tr(i, r, False) for i, r in enumerate(skip, 1))
    btn = (f"<form method='post' onsubmit=\"return confirm('Fill {len(good)} blank doctor names from their inquiries?')\">"
           f"<button>✓ Apply — fill {len(good)} names</button></form>") if good else ''
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Names from inquiries</title>
<style>body{{font-family:system-ui,sans-serif;max-width:1100px;margin:20px auto;padding:0 16px;color:#1f2937}}
table{{border-collapse:collapse;width:100%;font-size:13px;margin:8px 0 20px}}td,th{{border-bottom:1px solid #e5e7eb;padding:6px 8px;text-align:left}}
th{{background:#1e3a5f;color:#fff}}a{{color:#1e3a5f}}.s{{color:#6b7280;font-size:13px}}
button{{background:#F58220;color:#fff;border:0;padding:9px 18px;border-radius:8px;font-size:14px;font-weight:700;cursor:pointer}}</style></head><body>
<p><a href="/admin/pg/users">← Registered Doctors</a></p>
<h2 style="margin-bottom:4px">Names from inquiries</h2>
<p class="s">Registered doctors with <b>no name</b> whose mobile matches a Sales inquiry / lead that has a name.
Only blank names are filled — no existing name is changed. Nothing is saved until you click Apply; each fill is
recorded in the doctor's Profile history. Run again any time for new sign-ups.</p>
{btn}
<h3>Will be filled ({len(good)})</h3><table>{head}{body_good}</table>
{f'<h3>Skipped ({len(skip)}) — the inquiry name is not usable</h3><table>{head}{body_skip}</table>' if skip else ''}
</body></html>"""
