"""
routes/leave_correct.py — HR › Leave Applications › Correct an approved leave (founder 2026-12-31).

An admin can fix a leave that was approved with the wrong dates or the wrong full/half day, INCLUDING
dates already past (Edit / Modify only work before the leave date). Each working day in the chosen
From–To range is Full / First half / Second half / Not on leave.

  * is_admin only (not Access Master grants) and never your own leave — it changes salary.
  * Nothing is deleted: the old rows become status 'modified' (they stop counting) and the corrected
    days are saved as new, already-approved rows that point back via original_id.
  * Leave balance / LOP are computed live from approved rows, so reports update at once. Payslips are
    stored figures: a draft payroll needs Recalculate, a finalised one must be re-opened first.
"""

import logging
import uuid
from datetime import datetime, timedelta

from flask import render_template, request, redirect, url_for, flash

from core.auth import login_required
from core.users import get_user
from db import get_db

PORTIONS = {'full': 1.0, 'first_half': 0.5, 'second_half': 0.5}
LEAVE_TYPES = ('annual', 'sick', 'casual')
MAX_RANGE_DAYS = 92


def _app():
    import app as _a  # lazy — avoids a circular import at module load
    return _a


def _day(v):
    try:
        return datetime.strptime(str(v or '').strip()[:10], '%Y-%m-%d').date()
    except ValueError:
        return None


def _dates_label(days):
    """A few days are listed one by one (they may not be consecutive); more are shown as a range."""
    ds = [_day(d) for d in sorted(days)]
    if len(ds) <= 5:
        return ', '.join(d.strftime('%d %b') for d in ds) + ds[-1].strftime(' %Y')
    return f"{ds[0].strftime('%d %b %Y')} to {ds[-1].strftime('%d %b %Y')}"


def _lop(emp, months):
    """{(y, m): salary-deduction days} — the same figure the Monthly Report and Payroll use."""
    out = {}
    for y, m in months:
        try:
            out[(y, m)] = float(_app().leave_month_figures_exit(emp, y, m)['deduction'])
        except Exception as e:
            logging.warning(f"leave_correct lop {y}-{m}: {e}")
    return out


def _payroll_states(conn, months):
    """{(y, m): payroll status} for the months that already have a payroll."""
    out = {}
    for y, m in months:
        try:
            r = conn.execute("SELECT status FROM payroll_runs WHERE period = ?", (f'{y:04d}-{m:02d}',)).fetchone()
        except Exception:
            conn.rollback()
            return {}
        if r:
            out[(y, m)] = r['status']
    return out


def _load(conn, leave_id):
    """(leave, employee, approved rows of that application). leave is None if it doesn't exist."""
    leave = conn.execute("SELECT * FROM leave_records WHERE id = ?", (leave_id,)).fetchone()
    if not leave:
        return None, None, []
    emp = conn.execute("SELECT * FROM employees WHERE id = ?", (leave['employee_id'],)).fetchone()
    if leave['leave_group_id']:
        rows = conn.execute("SELECT * FROM leave_records WHERE leave_group_id = ? AND employee_id = ? "
                            "AND status = 'approved' ORDER BY leave_date",
                            (leave['leave_group_id'], leave['employee_id'])).fetchall()
    else:
        rows = [leave] if leave['status'] == 'approved' else []
    return leave, emp, rows


def _chosen_days(form, holidays):
    """([(date, portion)], error) from the submitted range + one choice per working day."""
    start, end = _day(form.get('from_date')), _day(form.get('to_date') or form.get('from_date'))
    if not start or not end:
        return [], 'Please choose the From and To dates.'
    if end < start:
        return [], 'To date cannot be before From date.'
    if (end - start).days > MAX_RANGE_DAYS:
        return [], f'Please correct at most {MAX_RANGE_DAYS} days at a time.'
    out, d = [], start
    while d <= end:
        iso = d.isoformat()
        if d.weekday() < 5 and iso not in holidays:
            choice = form.get(f'day_{iso}', '')
            if choice in PORTIONS:
                out.append((iso, choice))
            elif choice != 'none':
                return [], f"Please choose full day, half day or not on leave for {d.strftime('%d %b')}."
        d += timedelta(days=1)
    if not out:
        return [], ('No leave days are left in that range. If the leave was not taken at all, use '
                    'Cancel on the leave instead.')
    return out, None


def correct_leave(leave_id):
    user = get_user()
    if not user or int(user['is_admin'] or 0) != 1:
        flash('Only an admin can correct an approved leave.', 'error')
        return redirect(url_for('dashboard'))
    back = url_for('admin_leave_applications')
    conn = get_db()
    try:
        leave, emp, rows = _load(conn, leave_id)
        if not leave or not emp:
            flash('Leave not found.', 'error')
            return redirect(back)
        if emp['id'] == user['id']:
            flash('You cannot correct your own leave. Please ask another admin.', 'error')
            return redirect(back)
        if not rows:
            flash('Only an approved leave can be corrected. This one is not approved, or was already changed.', 'error')
            return redirect(back)

        holidays = {str(r['holiday_date'])[:10] for r in
                    conn.execute("SELECT holiday_date FROM holidays").fetchall()}
        old = {str(r['leave_date'])[:10]: (r['day_portion'] or ('full' if float(r['days'] or 0) >= 1 else 'first_half'))
               for r in rows}
        old_months = {(int(d[:4]), int(d[5:7])) for d in old}

        def page():
            f = request.form
            return render_template(
                'leave_correct.html', user=user, emp=emp, leave=leave, old_days=old,
                old_total=sum(float(r['days'] or 0) for r in rows), holidays=sorted(holidays),
                from_date=f.get('from_date') or min(old), to_date=f.get('to_date') or max(old),
                leave_type=f.get('leave_type') or leave['leave_type'], why=f.get('why', ''),
                chosen={k[4:]: v for k, v in f.items() if k.startswith('day_')} or old,
                payroll=_payroll_states(conn, sorted(old_months)), active_section='hr')

        if request.method == 'GET':
            return page()

        leave_type = request.form.get('leave_type', '').strip()
        why = request.form.get('why', '').strip()
        days, error = _chosen_days(request.form, holidays)
        if not error and leave_type not in LEAVE_TYPES:
            error = 'Please choose the leave type.'
        if not error and not why:
            error = 'Please write why this leave is being corrected.'
        if not error and dict(days) == old and leave_type == leave['leave_type']:
            error = 'Nothing was changed.'
        ids = [r['id'] for r in rows]
        marks = ','.join('?' * len(ids))
        if not error:
            clash = conn.execute(
                f"SELECT leave_date FROM leave_records WHERE employee_id = ? AND status IN ('pending','approved') "
                f"AND id NOT IN ({marks}) AND leave_date IN ({','.join('?' * len(days))}) ORDER BY leave_date",
                [emp['id']] + ids + [d for d, _ in days]).fetchall()
            if clash:
                error = (f"{emp['name']} already has another leave on "
                         + ', '.join(_day(r['leave_date']).strftime('%d %b') for r in clash) + '.')
        if error:
            flash(error, 'error')
            return page()

        months = sorted(old_months | {(int(d[:4]), int(d[5:7])) for d, _ in days})
        before = _lop(emp, months)
        now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        note = f"Corrected by {user['name']}: {why}"

        conn.execute(f"UPDATE leave_records SET status = 'modified', modification_reason = ?, cancel_requested = 0 "
                     f"WHERE id IN ({marks}) AND status = 'approved'", [note] + ids)
        group_id = str(uuid.uuid4())[:12]
        wfh_cancelled = 0
        for iso, portion in days:
            if iso not in old:      # a day newly on leave: leave replaces WFH, as in Add Leave
                for w in conn.execute("SELECT id FROM wfh_requests WHERE employee_id = ? AND status IN "
                                      "('approved','pending') AND from_date <= ? AND to_date >= ?",
                                      (emp['id'], iso, iso)).fetchall():
                    conn.execute("UPDATE wfh_requests SET status = 'cancelled' WHERE id = ?", (w['id'],))
                    wfh_cancelled += 1
            conn.execute(
                "INSERT INTO leave_records (employee_id, leave_type, leave_date, days, day_portion, reason, status, "
                "is_late, original_id, original_reason, modification_reason, approved_by, approved_at, created_at, "
                "leave_group_id) VALUES (?, ?, ?, ?, ?, ?, 'approved', ?, ?, ?, ?, ?, ?, ?, ?)",
                (emp['id'], leave_type, iso, PORTIONS[portion], portion, leave['reason'] or '',
                 1 if leave['is_late'] else 0, rows[0]['id'],
                 f"{_dates_label(old)} ({sum(PORTIONS.get(p, 1.0) for p in old.values()):g} day(s))",
                 note, user['id'], now, now, group_id))
        conn.commit()

        total = sum(PORTIONS[p] for _, p in days)
        label = _dates_label([d for d, _ in days])
        try:
            _app().create_notification(
                conn, emp['id'], 'Your leave was corrected',
                f"{user['name']} corrected your approved leave. It is now {total:g} day(s): {label}. Reason: {why}",
                'leave_update', '/my-applications')
            conn.commit()
        except Exception as e:
            logging.error(f"leave_correct notification: {e}")
            conn.rollback()
        payroll = _payroll_states(conn, months)
    finally:
        conn.close()

    after = _lop(emp, months)
    msg = f"{emp['name']}'s leave is corrected: {total:g} day(s), {label}."
    for ym in months:
        name = datetime(ym[0], ym[1], 1).strftime('%B %Y')
        if ym in before and ym in after:
            msg += f" {name} salary deduction: {before[ym]:g} → {after[ym]:g} day(s)."
    if wfh_cancelled:
        msg += f' {wfh_cancelled} overlapping WFH request(s) cancelled.'
    flash(msg, 'success')
    for ym, st in payroll.items():
        name = datetime(ym[0], ym[1], 1).strftime('%B %Y')
        if st == 'draft':
            flash(f'{name} payroll is a draft: open it and press Recalculate to update the payslip.', 'warning')
        else:
            flash(f'{name} payroll is already {st}, so the payslip has NOT changed. Re-open that payroll and '
                  'press Recalculate if the salary should change.', 'warning')
    return redirect(back)


def register_leave_correct(app):
    app.add_url_rule('/admin/correct-leave/<int:leave_id>', endpoint='admin_correct_leave',
                     view_func=login_required(correct_leave), methods=['GET', 'POST'])
