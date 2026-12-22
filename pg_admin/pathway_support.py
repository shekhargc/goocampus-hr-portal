"""International pathways → support requests (Level 1, founder 2026-12-15).

Inside a country dashboard a doctor taps "Request support" on a step (e.g. "EPIC verification support"), asks for the
"Full consulting package", or "Talk to a counsellor". Each tap lands HERE, in its own goocampus.in Admin section
"Pathway Support Requests" (grantable in Access Master → goocampus.in Admin → pathway_requests). The team calls the
doctor, quotes a fee and tracks the request to paid / done. Nothing is charged online at Level 1; prices for a
service list come later.

Doctor API (X-PG-Key + doctor Bearer, same International gate as the e-books):
  POST /api/pg/pathway/support {country, kind: step|consulting|counsellor, stage_no?, chapter_no?, service?, message?}
  GET  /api/pg/pathway/support → this doctor's requests (so the dashboard can show "Requested — our team will call").
An open request for the same country + kind + service is not duplicated: it is bumped (count + last_asked_at).
"""
import json
import logging
import re
from datetime import datetime, timedelta

from flask import request, jsonify, render_template, redirect, url_for, flash

from db import get_db
from core.users import get_user
from core.auth import login_required

logger = logging.getLogger(__name__)
_READY = {'done': False}

KINDS = {'step': 'Step support', 'consulting': 'Full consulting package', 'counsellor': 'Talk to a counsellor'}
STATUSES = ['New', 'Called', 'Quoted', 'Paid', 'In progress', 'Done', 'Not interested', 'Closed']
OPEN = ('New', 'Called', 'Quoted', 'Paid', 'In progress')
COUNTRY_LABELS = {'uae': 'UAE', 'saudi': 'Saudi Arabia', 'australia': 'Australia', 'qatar': 'Qatar',
                  'germany': 'Germany', 'canada': 'Canada', 'usmle': 'USA (USMLE)', 'uk': 'United Kingdom', 'india': 'India', '': 'General'}


def ensure(conn):
    if _READY['done']:
        return
    conn.execute("SET LOCAL lock_timeout = '3s'")
    conn.execute('''CREATE TABLE IF NOT EXISTS pg_pathway_requests (
        id SERIAL PRIMARY KEY, user_id INTEGER, name TEXT DEFAULT '', mobile TEXT DEFAULT '', mobile10 TEXT DEFAULT '',
        email TEXT DEFAULT '', country TEXT DEFAULT '', kind TEXT DEFAULT 'step', stage_no INTEGER, chapter_no INTEGER,
        service TEXT DEFAULT '', message TEXT DEFAULT '', status TEXT DEFAULT 'New', fee NUMERIC(12,2),
        assigned_to TEXT DEFAULT '', notes TEXT DEFAULT '[]', ask_count INTEGER DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, last_asked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, updated_by TEXT DEFAULT '')''')
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pg_pathway_req_user ON pg_pathway_requests (user_id)")
    conn.commit()
    _READY['done'] = True


def _s(v, n=300):
    return re.sub(r'\s+', ' ', str(v or '')).strip()[:n]


def _int(v):
    try:
        return int(v) if v not in (None, '') else None
    except (TypeError, ValueError):
        return None


def _out(r):
    return {'id': r['id'], 'country': r['country'], 'kind': r['kind'], 'kind_label': KINDS.get(r['kind'], r['kind']),
            'stage_no': r['stage_no'], 'chapter_no': r['chapter_no'], 'service': r['service'] or '',
            'status': r['status'], 'open': r['status'] in OPEN,
            'requested_at': r['created_at'].isoformat() if r['created_at'] else None,
            'last_asked_at': r['last_asked_at'].isoformat() if r['last_asked_at'] else None}


def api_support():
    from pg_admin import ebooks as EB
    conn = get_db()
    try:
        EB.ensure(conn)
        ensure(conn)
        u, err = EB._doctor(conn)
        if err:
            return err
        if not EB.gate(conn, u)[0]:
            return jsonify({'ok': False, 'error': 'not_found'}), 404
        if request.method == 'POST':
            d = request.get_json(silent=True) or {}
            kind = str(d.get('kind') or 'step')
            if kind not in KINDS:
                return jsonify({'ok': False, 'error': 'bad_kind'}), 400
            country = _s(d.get('country'), 20).lower()
            if country not in COUNTRY_LABELS:
                return jsonify({'ok': False, 'error': 'bad_country'}), 400
            service = _s(d.get('service'), 200) or KINDS[kind]
            stage_no, chapter_no = _int(d.get('stage_no')), _int(d.get('chapter_no'))
            msg = str(d.get('message') or '').strip()[:1000]
            mobile = str(u.get('mobile') or '')
            m10 = re.sub(r'\D', '', mobile)[-10:]
            same = conn.execute(
                "SELECT id FROM pg_pathway_requests WHERE user_id = ? AND country = ? AND kind = ? AND service = ? "
                "AND status IN (" + ','.join(['?'] * len(OPEN)) + ") ORDER BY id DESC LIMIT 1",
                (u['id'], country, kind, service) + OPEN).fetchone()
            if same:
                conn.execute("UPDATE pg_pathway_requests SET ask_count = ask_count + 1, last_asked_at = CURRENT_TIMESTAMP, "
                             "message = CASE WHEN ? <> '' THEN ? ELSE message END WHERE id = ?", (msg, msg, same['id']))
                rid, again = same['id'], True
            else:
                rid = conn.execute(
                    "INSERT INTO pg_pathway_requests (user_id, name, mobile, mobile10, email, country, kind, stage_no, "
                    "chapter_no, service, message) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id",
                    (u['id'], _s(u.get('name'), 120), mobile[:20], m10, _s(u.get('email'), 160), country, kind,
                     stage_no, chapter_no, service, msg)).fetchone()['id']
                again = False
            conn.commit()
            r = conn.execute("SELECT * FROM pg_pathway_requests WHERE id = ?", (rid,)).fetchone()
            return jsonify({'ok': True, 'again': again, 'request': _out(r),
                            'message': 'Thanks — our team will call you shortly.'})
        rows = conn.execute("SELECT * FROM pg_pathway_requests WHERE user_id = ? ORDER BY id DESC LIMIT 100",
                            (u['id'],)).fetchall()
        return jsonify({'ok': True, 'kinds': [{'code': k, 'label': v} for k, v in KINDS.items()],
                        'requests': [_out(r) for r in rows]})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logger.error("pathway support api: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


# ── admin: goocampus.in Admin → Pathway Support Requests ───────────────────
def _require(action='view'):
    user = get_user()
    if not user:
        return None
    if user.get('is_admin'):
        return user
    try:
        from app import has_section_permission
        if has_section_permission(user, 'goocampus_in', 'pathway_requests', action):
            return user
    except Exception:
        pass
    return None


@login_required
def admin_list():
    user = _require('view')
    if not user:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    f_status = (request.args.get('status') or 'open').strip()
    f_country = (request.args.get('country') or '').strip()
    f_kind = (request.args.get('kind') or '').strip()
    q = (request.args.get('q') or '').strip()
    conn = get_db()
    items, counts = [], {}
    try:
        ensure(conn)
        conds, params = [], []
        if f_status not in ('all', 'open') and f_status not in STATUSES:
            f_status = 'open'
        if f_status == 'open':
            conds.append("status IN (" + ','.join(['?'] * len(OPEN)) + ")"); params += list(OPEN)
        elif f_status in STATUSES:
            conds.append("status = ?"); params.append(f_status)
        if f_country and f_country in COUNTRY_LABELS:   # '' = General is a label, not a filter (all countries)
            conds.append("country = ?"); params.append(f_country)
        if f_kind in KINDS:
            conds.append("kind = ?"); params.append(f_kind)
        if q:
            conds.append("(name ILIKE ? OR mobile ILIKE ? OR email ILIKE ? OR service ILIKE ?)"); params += [f'%{q}%'] * 4
        where = (' WHERE ' + ' AND '.join(conds)) if conds else ''
        for r in conn.execute(f"SELECT * FROM pg_pathway_requests{where} ORDER BY last_asked_at DESC, id DESC LIMIT 500",
                              tuple(params)).fetchall():
            r = dict(r)
            try:
                r['notes_list'] = json.loads(r['notes'] or '[]')
            except Exception:
                r['notes_list'] = []
            r['country_label'] = COUNTRY_LABELS.get(r['country'], r['country'])
            r['kind_label'] = KINDS.get(r['kind'], r['kind'])
            items.append(r)
        for r in conn.execute("SELECT status, COUNT(*) AS n FROM pg_pathway_requests GROUP BY status").fetchall():
            counts[r['status']] = r['n']
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logger.error("pathway requests admin: %s", e)
        flash('Could not load the requests.', 'error')
    finally:
        conn.close()
    return render_template('pg_admin/pathway_requests.html', items=items, counts=counts, statuses=STATUSES,
                           open_statuses=OPEN, kinds=KINDS, countries=COUNTRY_LABELS, f_status=f_status,
                           f_country=f_country, f_kind=f_kind, q=q, can_edit=bool(_require('edit')),
                           open_id=request.args.get('open') or '', td_ist=timedelta(hours=5, minutes=30),
                           active_section='goocampus_in')


@login_required
def admin_update(req_id):
    """Status / fee / assigned-to + a note (kept as a dated list on the request), then back to the list."""
    user = _require('edit')
    if not user:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    f = request.form
    back = {k: f.get('back_' + k) for k in ('status', 'country', 'kind', 'q') if f.get('back_' + k)}
    conn = get_db()
    try:
        ensure(conn)
        r = conn.execute("SELECT * FROM pg_pathway_requests WHERE id = ?", (req_id,)).fetchone()
        if not r:
            flash('Request not found.', 'error'); return redirect(url_for('pg_pathway_requests', **back))
        status = f.get('status') if f.get('status') in STATUSES else r['status']
        fee_s = re.sub(r'[^\d.]', '', f.get('fee') or '')
        fee = float(fee_s) if fee_s else None
        who = user.get('name') or user.get('emp_code') or 'team'
        try:
            notes = json.loads(r['notes'] or '[]')
        except Exception:
            notes = []
        note = (f.get('note') or '').strip()[:1000]
        if note or status != r['status']:
            at = (datetime.utcnow() + timedelta(hours=5, minutes=30)).strftime('%d %b %Y, %I:%M %p')
            notes.append({'at': at, 'by': who, 'status': status, 'note': note})
        conn.execute("UPDATE pg_pathway_requests SET status = ?, fee = ?, assigned_to = ?, notes = ?, "
                     "updated_at = CURRENT_TIMESTAMP, updated_by = ? WHERE id = ?",
                     (status, fee, _s(f.get('assigned_to'), 80), json.dumps(notes), who, req_id))
        conn.commit()
        flash('Saved.', 'success')
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logger.error("pathway request update: %s", e)
        flash('Could not save.', 'error')
    finally:
        conn.close()
    return redirect(url_for('pg_pathway_requests', **back))


def register(app):
    app.add_url_rule('/api/pg/pathway/support', 'api_pg_pathway_support', api_support, methods=['GET', 'POST'])
    app.add_url_rule('/admin/pg/pathway-requests', 'pg_pathway_requests', admin_list, methods=['GET'])
    app.add_url_rule('/admin/pg/pathway-requests/<int:req_id>', 'pg_pathway_request_update', admin_update,
                     methods=['POST'])
