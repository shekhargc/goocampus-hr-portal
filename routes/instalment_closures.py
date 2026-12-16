"""
routes/instalment_closures.py — "Not receivable – client backed out" instalments.

Founder 2026-12-16: a client paid instalment 1, instalment 2 was pending, then the
client backed out. Instalment 2 will never come, but the Sales and Ops Payment
Follow-up pages kept showing it as due with no way to close it.

How it works (additive only):
  * The instalment's own status column on client_registrations
    (inst{N}_status, free text) is set to 'Not Receivable'. That one value is what
    every "is this still due?" check reads, so the instalment leaves the Due lists
    and every due total at once.
  * WHY / WHO / WHEN live in a new log table, installment_closures. One row per
    closure; reopening stamps reopened_* on that row (nothing is deleted), so the
    table is the full history.
  * Sales closes it from Sales > Payment Follow-up (reason required). Only admins
    can reopen it (back to Pending).

The table is created at BOOT only (register_instalment_closures). Request paths
never run DDL: if the table is missing, reads return nothing and a close is
refused with a clear message.
"""

import logging

from flask import request, redirect, url_for, flash, session

from core.auth import login_required
from core.users import get_user
from db import get_db


NOT_RECEIVABLE = 'Not Receivable'
NOT_RECEIVABLE_LABEL = 'Not receivable – client backed out'
REASON_MAX = 500


def is_not_receivable(status):
    """True when an instalment status means 'closed – client backed out'."""
    return (status or '').strip().lower() == NOT_RECEIVABLE.lower()


def ensure_instalment_closures():
    """Boot-time, additive: the closure log table + its lookup index."""
    conn = None
    try:
        conn = get_db()
        conn.execute('''CREATE TABLE IF NOT EXISTS installment_closures (
            id SERIAL PRIMARY KEY,
            registration_id INTEGER NOT NULL,
            registration_number TEXT,
            inst_no INTEGER NOT NULL,
            prev_status TEXT,
            reason TEXT NOT NULL,
            closed_by INTEGER,
            closed_by_name TEXT,
            closed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            reopened_by INTEGER,
            reopened_by_name TEXT,
            reopened_at TIMESTAMP,
            reopen_note TEXT
        )''')
        conn.execute("CREATE INDEX IF NOT EXISTS idx_installment_closures_reg "
                     "ON installment_closures (registration_id, inst_no)")
        conn.commit()
    except Exception as e:
        logging.warning(f"ensure_instalment_closures: {e}")
        try:
            if conn: conn.rollback()
        except Exception:
            pass
    finally:
        try:
            if conn: conn.close()
        except Exception:
            pass


def open_closures(conn):
    """{(registration_id, inst_no): closure row} for closures not yet reopened.
    Never raises — a missing table just means no closure details to show."""
    out = {}
    try:
        for r in conn.execute(
                "SELECT id, registration_id, inst_no, reason, closed_by_name, closed_at "
                "  FROM installment_closures WHERE reopened_at IS NULL ORDER BY id").fetchall():
            out[(r['registration_id'], r['inst_no'])] = dict(r)
    except Exception as e:
        logging.warning(f"open_closures: {e}")
        try: conn.rollback()
        except Exception: pass
    return out


def refund_client_ids(conn, reg_numbers):
    """{registration_number: plab_clients.id} so a closed instalment can link to that
    client's refund worksheet (the refund itself goes through the existing flow)."""
    regs = sorted({r for r in reg_numbers if r})
    if not regs:
        return {}
    try:
        rows = conn.execute(
            "SELECT id, registration_number FROM plab_clients WHERE registration_number IN ("
            + ",".join("?" for _ in regs) + ")", tuple(regs)).fetchall()
        return {r['registration_number']: r['id'] for r in rows}
    except Exception as e:
        logging.warning(f"refund_client_ids: {e}")
        try: conn.rollback()
        except Exception: pass
        return {}


def can_see_refunds(user):
    """Same rule as the Refund Requests worksheet (admin or Clients > Refunds view)."""
    if session.get('is_admin'):
        return True
    try:
        from app import has_section_permission
        return bool(user and has_section_permission(user, 'clients', 'refunds', 'view'))
    except Exception:
        return False


def attach_closures(conn, items, user):
    """Split follow-up items into (open_items, closed_items). Closed items carry
    their reason / who / when and, when the viewer may open refund worksheets, the
    plab_clients id for the 'Refund worksheet' link."""
    open_items = [x for x in items if not x.get('closed')]
    closed = [x for x in items if x.get('closed')]
    if closed:
        info = open_closures(conn)
        ids = refund_client_ids(conn, [x['registration_number'] for x in closed]) if can_see_refunds(user) else {}
        for x in closed:
            c = info.get((x['registration_id'], x['inst_no'])) or {}
            x['close_reason'] = c.get('reason') or ''
            x['closed_by_name'] = c.get('closed_by_name') or ''
            x['closed_at'] = c.get('closed_at')
            x['refund_client_id'] = ids.get(x['registration_number'])
        closed.sort(key=lambda x: (x.get('closed_at') is None, str(x.get('closed_at') or '')), reverse=True)
    return open_items, closed


def close_instalment(conn, reg, inst_no, reason, user):
    """Mark one instalment Not Receivable and log why / who / when. Caller has
    already checked permission and that it is not received/approved. Raises on
    failure (caller rolls back) so a status is never closed without its reason."""
    prev = (reg[f'inst{inst_no}_status'] or '').strip()
    conn.execute(
        "INSERT INTO installment_closures (registration_id, registration_number, inst_no, "
        " prev_status, reason, closed_by, closed_by_name) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (reg['id'], reg['registration_number'], inst_no, prev or 'Pending', reason,
         user['id'] if user else None, (user or {}).get('name') or ''))
    conn.execute(f"UPDATE client_registrations SET inst{inst_no}_status = ?, "
                 "updated_at = CURRENT_TIMESTAMP WHERE id = ?", (NOT_RECEIVABLE, reg['id']))


def _safe_next(default_endpoint):
    nxt = (request.form.get('next') or '').strip()
    if nxt.startswith('/') and not nxt.startswith('//'):
        return nxt
    return url_for(default_endpoint)


@login_required
def instalment_reopen(reg_id, inst_no):
    """Admin only: put a Not Receivable instalment back to Pending (logged)."""
    back = _safe_next('sales_payment_followup')
    if not session.get('is_admin'):
        flash('Only an admin can reopen a closed instalment.', 'error')
        return redirect(back)
    if inst_no not in (1, 2, 3, 4):
        flash('Invalid instalment.', 'error')
        return redirect(back)
    user = get_user()
    note = (request.form.get('reopen_note') or '').strip()[:REASON_MAX]
    conn = get_db()
    try:
        reg = conn.execute(f"SELECT id, inst{inst_no}_status AS st FROM client_registrations WHERE id = ?",
                           (reg_id,)).fetchone()
        if not reg:
            flash('Client not found.', 'error')
            return redirect(back)
        if not is_not_receivable(reg['st']):
            flash('That instalment is not closed.', 'info')
            return redirect(back)
        conn.execute(
            "UPDATE installment_closures SET reopened_by = ?, reopened_by_name = ?, "
            " reopened_at = CURRENT_TIMESTAMP, reopen_note = ? "
            " WHERE registration_id = ? AND inst_no = ? AND reopened_at IS NULL",
            (user['id'] if user else None, (user or {}).get('name') or '', note, reg_id, inst_no))
        conn.execute(f"UPDATE client_registrations SET inst{inst_no}_status = 'Pending', "
                     "updated_at = CURRENT_TIMESTAMP WHERE id = ?", (reg_id,))
        conn.commit()
        flash('Instalment reopened — it is back in Payment Due.', 'success')
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error(f"instalment_reopen {reg_id}/{inst_no}: {e}")
        flash('Could not reopen the instalment (a technical error was logged).', 'error')
    finally:
        try: conn.close()
        except Exception: pass
    return redirect(back)


def register_instalment_closures(app):
    ensure_instalment_closures()
    app.add_url_rule('/payments/instalment/<int:reg_id>/<int:inst_no>/reopen',
                     endpoint='instalment_reopen', view_func=instalment_reopen, methods=['POST'])
