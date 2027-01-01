"""Admin: Counselling Calendar — every dated counselling step per authority and round
(founder 2026-10-09). Filled automatically when an AI-drafted schedule notice is posted;
this page shows it round-by-round and lets the team add / fix / remove a date. Admin-only.
"""
import logging
from flask import render_template, request, redirect, url_for, flash
from db import get_db
from core.users import get_user
from core.auth import login_required
from pg_admin.data import calendar as CAL
from pg_admin.authorities import all_authorities, get_authority


def _admin():
    u = get_user()
    return u if (u and u.get('is_admin')) else None


@login_required
def calendar_admin():
    user = _admin()
    if not user:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    code = (request.args.get('authority') or 'mcc').strip().lower()
    auth = get_authority(code) or get_authority('mcc')
    conn = get_db()
    events, counts, dups, pending = [], {}, [], []
    rem = {'on': False, 'today_doctors': 0, 'today_items': 0}
    try:
        CAL.ensure_calendar_table(conn)
        try:   # catch up any AI drafts whose schedule isn't in the calendar yet (idempotent)
            if CAL.sync_from_inbox(conn):
                conn.commit()
        except Exception as _se:
            logging.warning("calendar sync: %s", _se)
            conn.rollback()
        try:
            from pg_admin import deadline_reminders as DR
            DR.ensure_tables(conn)
            rem['on'] = DR.is_enabled(conn)
            targets, items = DR.plan(conn)
            rem['today_doctors'], rem['today_items'] = len(targets), len(items)
        except Exception as _re:
            logging.warning("calendar reminders status: %s", _re)
            conn.rollback()
        events = CAL.events_for(conn, [auth['code']])
        try:   # dates typed into posted news that aren't in the calendar yet (all authorities; review + Apply)
            pending = CAL.pending_news_dates(conn)
        except Exception as _pe:
            logging.warning("calendar pending news dates: %s", _pe)
            conn.rollback()
        dups = CAL.duplicate_steps(conn, [auth['code']])
        for r in conn.execute("SELECT authority_code, COUNT(*) AS n FROM pg_counselling_events "
                              "WHERE is_active GROUP BY authority_code").fetchall():
            counts[r['authority_code']] = r['n']
    except Exception as e:
        logging.error("calendar_admin: %s", e)
        try: conn.rollback()
        except Exception: pass
    finally:
        conn.close()
    # group by round, rounds in counselling order
    order = {r: i for i, r in enumerate(CAL.ROUNDS)}
    rounds = {}
    for e in events:
        rounds.setdefault(e['round'] or '', []).append(e)
    grouped = sorted(rounds.items(), key=lambda kv: order.get(kv[0], 50))
    from datetime import date as _date
    return render_template('pg_admin/calendar.html', auth=auth, authorities=all_authorities(), today=_date.today(),
                           counts=counts, grouped=grouped, dups=dups, pending=pending,
                           auth_names={a['code']: a['state'] if a['code'] != 'mcc' else 'MCC' for a in all_authorities()},
                           event_labels=CAL.EVENT_LABELS, event_types=CAL.EVENT_TYPES,
                           rounds=[r for r in CAL.ROUNDS if r], rem=rem, active_section='goocampus_in')


def _link_news(conn, f, where, params):
    """news_id in f (API only) → the posted news this dated step comes from; the website lists a round's linked news
    as its official notices. Only a news post that exists is linked."""
    nid = str(f.get('news_id') or '').strip()
    if nid.lower() == 'none':
        # clear a wrong link (2027-01-01: the fetcher re-dated Kerala 67 / Telangana 122 October rows for the new
        # January windows; restored to October, they still linked to the January posts 735 / 741)
        conn.execute(f"UPDATE pg_counselling_events SET news_id = NULL WHERE {where}", tuple(params))
        return
    if nid.isdigit() and conn.execute("SELECT 1 FROM pg_news WHERE id = ?", (int(nid),)).fetchone():
        conn.execute(f"UPDATE pg_counselling_events SET news_id = ? WHERE {where}", (int(nid),) + tuple(params))


def _truthy(v):
    return str(v or '').strip().lower() in ('1', 'true', 'yes', 'on')


def _clear_revised(conn, where, params):
    """Drop the website's "Date changed — was …" tag (2026-11-29): used when a date was RESTORED after a wrong
    merge (e.g. an in-service notice overwrote the main round's steps), so the "was" date is not a real change.
    The change history stays in pg_counselling_event_log."""
    conn.execute(f"UPDATE pg_counselling_events SET change_count = 0, prev_start = NULL, prev_end = NULL "
                 f"WHERE {where}", params)


def _save_event(conn, code, f, who):
    """Add or fix one dated step (shared by the Calendar page and POST /api/pg/calendar/fix).
    f: round, event, label, start_date, end_date, time, note, id (id = fix that row), clear_revised (restored date:
    drop the website's "was …" tag). → (ok, message)"""
    ev = CAL.clean_events([{'round': f.get('round'), 'event': f.get('event'), 'label': f.get('label'),
                            'start': f.get('start_date'), 'end': f.get('end_date'), 'time': f.get('time')}])
    if not ev:
        return False, 'Enter at least a start date.'
    e = ev[0]
    eid = str(f.get('id') or '').strip()
    CAL.ensure_calendar_table(conn)
    if eid.isdigit():
        old = conn.execute("SELECT start_date, end_date FROM pg_counselling_events WHERE id = ? AND authority_code = ?",
                           (int(eid), code)).fetchone()
        if not old:
            return False, 'That date is not in this authority\'s calendar.'
        if str(old['start_date']) != e['start'] or str(old['end_date'] or '') != (e['end'] or ''):
            conn.execute("INSERT INTO pg_counselling_event_log (event_id, old_start, old_end, new_start, "
                         "new_end, changed_by, note) VALUES (?,?,?,?,?,?,'edited on the Calendar page')",
                         (int(eid), old['start_date'], old['end_date'], e['start'], e['end'] or None, who))
        # A manual fix counts as "today's notice": older notices can't overwrite it; a newer one can.
        conn.execute("UPDATE pg_counselling_events SET round=?, event=?, label=?, start_date=?, end_date=?, "
                     "time_text=?, note=?, manual_edit=TRUE, source_notice_date=CURRENT_DATE, is_active=TRUE, "
                     "updated_by=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                     (e['round'], e['event'], e['label'], e['start'], e['end'] or None, e['time'],
                      str(f.get('note') or '').strip()[:300], who, int(eid)))
        _link_news(conn, f, "id = ?", (int(eid),))
        if _truthy(f.get('clear_revised')):
            _clear_revised(conn, "id = ?", (int(eid),))
        return True, 'Date updated.'
    from pg_admin.data.calendar import merge_events
    from datetime import date as _date
    st = merge_events(conn, code, [e], None, None, _date.today(), who)
    conn.execute("UPDATE pg_counselling_events SET manual_edit = TRUE WHERE authority_code = ? AND round = ? "
                 "AND event = ? AND start_date = ?", (code, e['round'], e['event'], e['start']))
    _link_news(conn, f, "authority_code = ? AND round = ? AND event = ? AND start_date = ?",
               (code, e['round'], e['event'], e['start']))
    if _truthy(f.get('clear_revised')):
        _clear_revised(conn, "authority_code = ? AND round = ? AND event = ? AND label = ? AND start_date = ?",
                       (code, e['round'], e['event'], e['label'], e['start']))
    return True, ('Date added.' if st['added'] else ('That step already existed — its date was updated.'
                  if st['changed'] else 'That step is already in the calendar with these dates.'))


@login_required
def calendar_save():
    user = _admin()
    if not user:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    f = request.form
    code = (f.get('authority') or '').strip().lower()
    if not get_authority(code):
        flash('Pick an authority.', 'error'); return redirect(url_for('pg_calendar_admin'))
    who = user.get('name') or user.get('emp_code') or 'admin'
    conn = get_db()
    try:
        ok, msg = _save_event(conn, code, f, who)
        if ok:
            conn.commit()
        flash(msg, 'success' if ok else 'error')
    except Exception as ex:
        try: conn.rollback()
        except Exception: pass
        logging.error("calendar_save: %s", ex)
        flash('Could not save.', 'error')
    finally:
        conn.close()
    return redirect(url_for('pg_calendar_admin', authority=code))


def api_calendar_fix():
    """POST /api/pg/calendar/fix (X-News-Key, from the team's Mac) — add or fix one dated step, exactly as the
    Calendar page does (manual edit, change logged). JSON {authority_code, id?, round, event, label, start_date,
    end_date, time, note, by, clear_revised}."""
    from flask import jsonify
    from pg_admin.routes.api_news_ingest import _ok
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    d = request.get_json(silent=True) or {}
    code = str(d.get('authority_code') or '').strip().lower()
    if not get_authority(code):
        return jsonify({'ok': False, 'error': 'unknown authority_code'}), 400
    conn = get_db()
    try:
        ok, msg = _save_event(conn, code, d, (str(d.get('by') or '').strip() or 'portal (Mac)')[:60])
        if ok:
            conn.commit()
        return jsonify({'ok': ok, 'message': msg}), (200 if ok else 400)
    except Exception as ex:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_calendar_fix: %s", ex)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


@login_required
def calendar_remove():
    user = _admin()
    if not user:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    code = (request.form.get('authority') or 'mcc').strip().lower()
    try:
        eid = int(request.form.get('id') or 0)
    except ValueError:
        eid = 0
    conn = get_db()
    try:
        # a removal counts as today's manual decision: only a strictly NEWER notice may bring the step back (2026-11-20)
        conn.execute("UPDATE pg_counselling_events SET is_active = FALSE, manual_edit = TRUE, "
                     "source_notice_date = GREATEST(COALESCE(source_notice_date, CURRENT_DATE), CURRENT_DATE), "
                     "updated_at = CURRENT_TIMESTAMP WHERE id = ?", (eid,))
        conn.commit()
        flash('Date removed from the calendar.', 'success')
    except Exception as ex:
        try: conn.rollback()
        except Exception: pass
        logging.error("calendar_remove: %s", ex)
        flash('Could not remove.', 'error')
    finally:
        conn.close()
    return redirect(url_for('pg_calendar_admin', authority=code))


@login_required
def calendar_tidy():
    """Hide old (pre-merge) duplicate entries for an authority's steps — only after the founder
    reviews the list on the Calendar page. Soft: is_active FALSE (nothing deleted)."""
    user = _admin()
    if not user:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    code = (request.form.get('authority') or 'mcc').strip().lower()
    who = user.get('name') or user.get('emp_code') or 'admin'
    conn = get_db()
    try:
        ids = [d['id'] for d in CAL.duplicate_steps(conn, [code])]
        for i in ids:
            conn.execute("UPDATE pg_counselling_events SET is_active = FALSE, updated_by = ?, "
                         "updated_at = CURRENT_TIMESTAMP WHERE id = ?", (who, i))
        conn.commit()
        flash(f'Tidied up {len(ids)} duplicate entr{"y" if len(ids) == 1 else "ies"}.', 'success')
    except Exception as ex:
        try: conn.rollback()
        except Exception: pass
        logging.error("calendar_tidy: %s", ex)
        flash('Could not tidy up.', 'error')
    finally:
        conn.close()
    return redirect(url_for('pg_calendar_admin', authority=code))


@login_required
def calendar_news_dates():
    """Apply the dates typed into posted news (the date boxes on the news form) to the calendar — only after
    the founder reviews the list on this page (founder 2026-10-31). news_id = one item, else all listed."""
    user = _admin()
    if not user:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    who = user.get('name') or user.get('emp_code') or 'admin'
    only = (request.form.get('news_id') or '').strip()
    conn = get_db()
    added = changed = 0
    try:
        items = CAL.pending_news_dates(conn)
        seen = set()
        for it in items:
            if only and str(it['news_id']) != only:
                continue
            key = (it['news_id'], it['authority_code'])
            if key in seen:
                continue
            seen.add(key)
            n = conn.execute("SELECT heading, key_dates FROM pg_news WHERE id = ?", (it['news_id'],)).fetchone()
            st = CAL.apply_news_dates(conn, it['authority_code'], CAL.events_from_key_dates(n['key_dates'], n['heading']),
                                      it['news_id'], None, who)
            added += st['added']; changed += st['changed']
        conn.commit()
        flash(f'Dates from news added to the calendar: {added} new step(s), {changed} updated.', 'success')
    except Exception as ex:
        try: conn.rollback()
        except Exception: pass
        logging.error("calendar_news_dates: %s", ex)
        flash('Could not apply the dates.', 'error')
    finally:
        conn.close()
    return redirect(url_for('pg_calendar_admin', authority=request.form.get('authority') or 'mcc'))


@login_required
def calendar_reminders_toggle():
    user = _admin()
    if not user:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    on = request.form.get('on') == '1'
    from pg_admin import deadline_reminders as DR
    conn = get_db()
    try:
        DR.set_enabled(conn, on, user.get('name') or user.get('emp_code') or 'admin')
        flash('Deadline reminder emails are ON — sent every morning at 8:00 AM IST.' if on
              else 'Deadline reminder emails are OFF.', 'success')
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("calendar_reminders_toggle: %s", e)
        flash('Could not change the setting.', 'error')
    finally:
        conn.close()
    return redirect(url_for('pg_calendar_admin', authority=request.form.get('authority') or 'mcc'))


@login_required
def calendar_reminders_preview():
    user = _admin()
    if not user:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    to = (request.form.get('to') or '').strip()
    if '@' not in to:
        flash('Enter an email address for the preview.', 'error')
    else:
        from pg_admin import deadline_reminders as DR
        r = DR.run(only_email=to)
        flash(f'Preview sent to {to}.' if r.get('sent') else
              'Nothing to preview yet — add dates to the calendar first.', 'success' if r.get('sent') else 'error')
    return redirect(url_for('pg_calendar_admin', authority=request.form.get('authority') or 'mcc'))
