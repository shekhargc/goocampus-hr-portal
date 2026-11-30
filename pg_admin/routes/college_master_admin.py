"""Admin: import + browse the unified college master (founder 2026-09-18).

Upload the College DB workbook (Medical & Healthcare + DNB Hospitals sheets) →
pg_college_master (one row per college, per kind) + pg_college_course (course
catalogue) + a canonical alias per college. Then upload the audited matching
list → cut-off-name aliases so the already-uploaded pg_cutoffs (incl. stipend/
bond/penalty) resolve to one master college. True-admin gated. Re-uploading is
a clean rebuild (workbook first, then matching).
"""
import io
import re
import logging
import openpyxl
from flask import render_template, request, redirect, url_for, flash
from db import get_db
from core.users import get_user
from core.auth import login_required
from pg_admin.routes.api import smart_name_clause

_MASTER_COLS = {
    'College Name': 'college_name', 'University': 'university', 'Logo URL': 'logo_url',
    'City': 'city', 'State': 'state', 'District': 'district', 'Country': 'country',
    'College Type': 'college_type', 'Accreditation': 'accreditation', 'College Stream': 'college_stream',
    'Established Year': 'established_year', 'Nearest Airport': 'nearest_airport',
    'Winter Min Temp': 'winter_min_temp', 'Summer Max Temp': 'summer_max_temp',
    'Latitude': 'latitude', 'Longitude': 'longitude',
    'Mess Fee Currency': 'mess_fee_currency', 'Hostel Fee Currency': 'hostel_fee_currency',
    'OPD': 'opd', 'IPD': 'ipd', 'Bed Count': 'bed_count', 'Official Website': 'official_website',
}
_MASTER_NUM = {'Mess Fee (Min)': 'mess_fee_min', 'Mess Fee (Max)': 'mess_fee_max',
               'Hostel Fee (Min)': 'hostel_fee_min', 'Hostel Fee (Max)': 'hostel_fee_max'}
_COURSE_COLS = {'Course': 'course', 'Course Level': 'course_level', 'Course Stream': 'course_stream',
    'Seat Intake': 'seat_intake', 'Exam Type': 'exam_type', 'Entrance Exams': 'entrance_exams',
    'Entrance Exam Eligibility': 'entrance_exam_eligibility', 'Academic Eligibility': 'academic_eligibility',
    'Duration (Total Months)': 'duration_total_months', 'Duration (Years)': 'duration_years',
    'Duration (Months)': 'duration_months'}
_SHEET_KIND = {'Medical & Healthcare': 'medical', 'DNB Hospitals': 'dnb'}

# Cut-off → DB-name links NOT in the matching file (founder-confirmed 2026-09-18).
_SPECIAL_CUTOFF = {
    'Government Institute of Medical Sciences, Greater Noida':
        'Government Institute of Medical Sciences, Kasna, Greater Noida',
    'Autonomous State Medical College, Ayodhya':
        'Government Medical College, Faizabad (Ayodhya)',
}

# Fingerprint of the cut-off master file the founder shared, for the audit compare
# ("GooCampus NEET PG 2025 - MASTER Corrected.xlsx"; re-uploaded 2026-10-08 — DNB removed,
# fees + Clinical/Non-clinical corrected; stipend/bond/penalty now on every row).
_CUTOFF_FILE = {
    'name': 'GooCampus NEET PG 2025 - MASTER Corrected.xlsx',
    'rows': 37220, 'institutes': 721, 'states': 33, 'courses': 66, 'year': '2025',
    'stipend': 37220, 'bond': 37220, 'penalty': 37220,
    'med_institutes': 721, 'dnb_institutes': 0,
}


def _s(v):
    return (str(v).strip() if v is not None else '')


def _norm(v):
    return re.sub(r'[^a-z0-9]+', ' ', _s(v).lower()).strip()


def _norm_state(v):
    """State key for de-dupe: drops the joining word 'and' so 'Jammu and Kashmir'
    and 'Jammu Kashmir' collapse to one college (can't merge two real states)."""
    return re.sub(r'\s+', ' ', re.sub(r'\band\b', ' ', _norm(v))).strip()


def _num(v):
    try:
        return float(str(v).replace(',', '').strip()) if _s(v) else None
    except Exception:
        return None


# Course buckets for the College Database tabs (founder 2026-09-18).
_CAT_LABELS = [('mbbs', 'MBBS (UG)'), ('mdms', 'MD / MS'),
               ('super', 'Super Speciality'), ('diploma', 'Diploma'), ('dnb', 'DNB')]
_CAT_KEYS = [k for k, _l in _CAT_LABELS]


def _course_cat(course, level, kind):
    """Bucket a course row: mbbs | mdms | super | diploma | dnb."""
    c = _s(course).upper()
    lv = _s(level).lower()
    if kind == 'dnb':
        return 'dnb'
    if 'under grad' in lv or c.startswith('MBBS'):
        return 'mbbs'
    if c.startswith('M.CH') or c.startswith('MCH') or c.startswith('DM ') or c.startswith('DM-') or c.startswith('DM.'):
        return 'super'
    if 'diploma' in lv or c.startswith('DIPLOMA'):
        return 'diploma'
    return 'mdms'   # MD / MS and other PG-medical


def _require_admin():
    u = get_user()
    return u if (u and u.get('is_admin')) else None


def _stats(conn):
    st = {}
    def c(q, *p):
        try: return conn.execute(q, p).fetchone()['n']
        except Exception: return 0
    st['medical'] = c("SELECT COUNT(*) AS n FROM pg_college_master WHERE kind='medical'")
    st['dnb'] = c("SELECT COUNT(*) AS n FROM pg_college_master WHERE kind='dnb'")
    st['master'] = st['medical'] + st['dnb']
    st['courses'] = c("SELECT COUNT(*) AS n FROM pg_college_course")
    st['aliases'] = c("SELECT COUNT(*) AS n FROM pg_college_alias")
    st['cutoff_aliases'] = c("SELECT COUNT(*) AS n FROM pg_college_alias WHERE alias_source='cutoff'")
    st['cutoff_colleges'] = c("SELECT COUNT(DISTINCT institute) AS n FROM pg_cutoffs "
                              "WHERE COALESCE(institute,'') <> ''")
    return st




def _ensure_log(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS pg_college_import_log (
        id SERIAL PRIMARY KEY, job TEXT, status TEXT DEFAULT 'running',
        detail TEXT DEFAULT '', started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        finished_at TIMESTAMP)''')


def _log_start(job):
    """Insert a 'running' log row, return its id (own connection)."""
    conn = get_db()
    try:
        _ensure_log(conn)
        lid = conn.execute("INSERT INTO pg_college_import_log (job, status) VALUES (?, 'running') RETURNING id",
                           [job]).fetchone()['id']
        conn.commit()
        return lid
    finally:
        try: conn.close()
        except Exception: pass


def _log_finish(conn, lid, status, detail):
    conn.execute("UPDATE pg_college_import_log SET status=?, detail=?, finished_at=CURRENT_TIMESTAMP WHERE id=?",
                 [status, detail[:1000], lid])
    conn.commit()


def _latest_log(conn, job):
    try:
        return conn.execute("SELECT * FROM pg_college_import_log WHERE job=? ORDER BY id DESC LIMIT 1",
                            [job]).fetchone()
    except Exception:
        return None


@login_required
def college_master_admin():
    u = _require_admin()
    if not u:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    conn = get_db()
    try:
        _ensure_log(conn); conn.commit()
        stats = _stats(conn)
        wb_log = _latest_log(conn, 'workbook')
        mt_log = _latest_log(conn, 'matching')
    finally:
        conn.close()
    running = (wb_log and wb_log['status'] == 'running') or (mt_log and mt_log['status'] == 'running')
    return render_template('pg_admin/college_master.html', stats=stats,
                           wb_log=wb_log, mt_log=mt_log, running=running,
                           active_section='goocampus_in')


# ── Workbook import (runs in a background thread) ─────────────────────────────
def _run_workbook(data, lid):
    conn = get_db()
    try:
        master_attrs = list(_MASTER_COLS.values()) + list(_MASTER_NUM.values())
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        masters = {}       # (kind, master_key) -> [name, *fixed-order values]
        courses_raw = []   # ((kind, master_key), [course values])
        for sheet, kind in _SHEET_KIND.items():
            if sheet not in wb.sheetnames:
                continue
            rows = wb[sheet].iter_rows(values_only=True)
            idx = {h: i for i, h in enumerate([_s(h) for h in next(rows)])}
            for r in rows:
                if not r:
                    continue
                name = _s(r[idx['College Name']]) if 'College Name' in idx else ''
                if not name:
                    continue
                state = _s(r[idx['State']]) if 'State' in idx else ''
                gkey = (kind, _norm(name) + '|' + _norm_state(state))
                if gkey not in masters:
                    vals = [name]
                    for hdr in _MASTER_COLS:
                        vals.append(_s(r[idx[hdr]]) if hdr in idx else '')
                    for hdr in _MASTER_NUM:
                        vals.append(_num(r[idx[hdr]]) if hdr in idx else None)
                    masters[gkey] = vals
                cv = [_s(r[idx[hdr]]) if hdr in idx else '' for hdr in _COURSE_COLS]
                if any(cv):
                    cv.append(_course_cat(cv[0], cv[1], kind))   # cv[0]=course, cv[1]=course_level
                    courses_raw.append((gkey, cv))
        wb.close()

        conn.execute("DELETE FROM pg_college_alias")
        conn.execute("DELETE FROM pg_college_course")
        conn.execute("DELETE FROM pg_college_master")

        mcols = 'kind,master_key,' + ','.join(master_attrs)
        mph = ','.join(['?'] * (2 + len(master_attrs)))
        master_batch = [[k[0], k[1]] + v[1:] for k, v in masters.items()]
        conn.execute_batch(f"INSERT INTO pg_college_master ({mcols}) VALUES ({mph})",
                           master_batch, page_size=1000)

        idmap = {(row['kind'], row['master_key']): row['id']
                 for row in conn.execute("SELECT id, kind, master_key FROM pg_college_master").fetchall()}

        alias_rows = [(idmap[k], v[0], _norm(v[0]), 'canonical') for k, v in masters.items()]
        conn.execute_batch(
            "INSERT INTO pg_college_alias (master_id, alias_name, alias_key, alias_source) VALUES (?,?,?,?)",
            alias_rows, page_size=1000)

        course_batch = [[idmap[gkey]] + cv for gkey, cv in courses_raw]
        ccols = 'master_id,' + ','.join(_COURSE_COLS.values()) + ',course_category'
        cph = ','.join(['?'] * (2 + len(_COURSE_COLS)))
        conn.execute_batch(f"INSERT INTO pg_college_course ({ccols}) VALUES ({cph})",
                           course_batch, page_size=1000)
        conn.commit()
        _log_finish(conn, lid, 'done',
                    f'Imported {len(master_batch)} colleges + {len(course_batch)} courses. '
                    'Now upload the matching list to link cut-offs.')
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error(f"_run_workbook: {e}")
        try: _log_finish(conn, lid, 'error', f'Import failed: {e}')
        except Exception: pass
    finally:
        try: conn.close()
        except Exception: pass


@login_required
def college_master_upload_workbook():
    u = _require_admin()
    if not u:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    fs = request.files.get('workbook')
    if not fs or not fs.filename:
        flash('Choose the college DB workbook (.xlsx) first.', 'error')
        return redirect(url_for('pg_college_master_admin'))
    data = fs.read()
    lid = _log_start('workbook')
    import threading
    threading.Thread(target=_run_workbook, args=(data, lid), daemon=True).start()
    flash('Import started — reading the workbook and loading colleges. This page refreshes '
          'itself; the result will show here in a few seconds.', 'info')
    return redirect(url_for('pg_college_master_admin'))


# ── Matching / cut-off linker (runs in a background thread) ───────────────────
def _run_matching(data, lid):
    conn = get_db()
    try:
        name2mid = {}   # canonical norm(name) -> master_id (prefer medical)
        for row in conn.execute(
                "SELECT a.master_id, a.alias_key, m.kind FROM pg_college_alias a "
                "JOIN pg_college_master m ON m.id = a.master_id "
                "WHERE a.alias_source='canonical'").fetchall():
            k = row['alias_key']
            if k not in name2mid or row['kind'] == 'medical':
                name2mid[k] = row['master_id']
        if not name2mid:
            _log_finish(conn, lid, 'error', 'Upload the college DB workbook first.')
            return

        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        rows = list(wb.worksheets[0].iter_rows(values_only=True)); wb.close()
        hr = next(i for i, r in enumerate(rows[:6]) if r and any(_s(c) == 'Match Type' for c in r))
        hdr = [_s(c) for c in rows[hr]]
        ci = hdr.index('Cut-off (Master) College Name'); di = hdr.index('DB Matched College Name')
        pairs = {}
        for r in rows[hr + 1:]:
            if r and _s(r[ci]):
                pairs[_s(r[ci])] = _s(r[di])
        for cut, db in _SPECIAL_CUTOFF.items():
            pairs.setdefault(cut, db)

        cut_names = [r['institute'] for r in
                     conn.execute("SELECT DISTINCT institute FROM pg_cutoffs "
                                  "WHERE COALESCE(institute,'') <> ''").fetchall()]
        conn.execute("DELETE FROM pg_college_alias WHERE alias_source='cutoff'")
        linked, leftover = [], []
        for cut in cut_names:
            db = pairs.get(cut, cut)
            mid = name2mid.get(_norm(db)) or name2mid.get(_norm(cut))
            if mid:
                linked.append((mid, cut, _norm(cut), 'cutoff'))
            else:
                leftover.append(cut)
        if linked:
            conn.execute_batch(
                "INSERT INTO pg_college_alias (master_id, alias_name, alias_key, alias_source) VALUES (?,?,?,?)",
                linked, page_size=1000)
        conn.commit()
        msg = f'Linked {len(linked)} of {len(cut_names)} cut-off colleges to the master.'
        if leftover:
            msg += ' Unlinked: ' + '; '.join(leftover[:8]) + (' …' if len(leftover) > 8 else '')
        else:
            msg += ' 100% linked ✓'
        _log_finish(conn, lid, 'done', msg)
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error(f"_run_matching: {e}")
        try: _log_finish(conn, lid, 'error', f'Matching import failed: {e}')
        except Exception: pass
    finally:
        try: conn.close()
        except Exception: pass


@login_required
def college_master_upload_matching():
    u = _require_admin()
    if not u:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    fs = request.files.get('matching')
    if not fs or not fs.filename:
        flash('Choose the matching list (.xlsx) first.', 'error')
        return redirect(url_for('pg_college_master_admin'))
    data = fs.read()
    lid = _log_start('matching')
    import threading
    threading.Thread(target=_run_matching, args=(data, lid), daemon=True).start()
    flash('Linking started — matching cut-off colleges to the master. This page refreshes '
          'itself; the result will show here in a few seconds.', 'info')
    return redirect(url_for('pg_college_master_admin'))


# ── Read-only audit: compare the loaded cut-offs vs the shared master file ─────
@login_required
def college_master_cutoff_audit():
    u = _require_admin()
    if not u:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    conn = get_db()
    db = {}
    years = []
    try:
        def one(q):
            try:
                return conn.execute(q).fetchone()['n']
            except Exception:
                try: conn.rollback()
                except Exception: pass
                return None
        db['rows'] = one("SELECT COUNT(*) AS n FROM pg_cutoffs")
        # Rows that carry an actual cut-off rank in ANY round (R1-R4 / Stray / closing).
        _rank = ("(r1 IS NOT NULL OR r2 IS NOT NULL OR r3 IS NOT NULL OR r4 IS NOT NULL "
                 "OR stray IS NOT NULL OR closing_rank IS NOT NULL)")
        db['with_rank'] = one(f"SELECT COUNT(*) AS n FROM pg_cutoffs WHERE {_rank}")
        db['no_rank'] = one(f"SELECT COUNT(*) AS n FROM pg_cutoffs WHERE NOT {_rank}")
        db['is_reference'] = one("SELECT COUNT(*) AS n FROM pg_cutoffs WHERE COALESCE(is_reference,0)=1")
        db['institutes'] = one("SELECT COUNT(DISTINCT institute) AS n FROM pg_cutoffs WHERE COALESCE(institute,'') <> ''")
        # Stipend section: distinct institutes by degree family (mirrors the two tabs).
        db['med_institutes'] = one("SELECT COUNT(DISTINCT institute) AS n FROM pg_cutoffs "
                                   "WHERE UPPER(COALESCE(degree,'')) NOT LIKE '%%DNB%%' AND COALESCE(institute,'') <> ''")
        db['dnb_institutes'] = one("SELECT COUNT(DISTINCT institute) AS n FROM pg_cutoffs "
                                   "WHERE UPPER(COALESCE(degree,'')) LIKE '%%DNB%%' AND COALESCE(institute,'') <> ''")
        # Of the blank-rank rows: how many carry stipend/bond/penalty, and how many
        # belong to a college that has NO ranked row anywhere (its data lives ONLY here).
        _money = ("(stipend IS NOT NULL OR stipend_yr2 IS NOT NULL OR stipend_yr3 IS NOT NULL "
                  "OR bond_years IS NOT NULL OR penalty IS NOT NULL)")
        db['blank_with_money'] = one(f"SELECT COUNT(*) AS n FROM pg_cutoffs WHERE NOT {_rank} AND {_money}")
        db['blank_only_colleges'] = one(
            f"SELECT COUNT(*) AS n FROM ("
            f"  SELECT DISTINCT institute FROM pg_cutoffs WHERE NOT {_rank} AND COALESCE(institute,'')<>'' "
            f"  EXCEPT "
            f"  SELECT DISTINCT institute FROM pg_cutoffs WHERE {_rank}) t")
        try:
            blank_only_names = [r['institute'] for r in conn.execute(
                f"SELECT DISTINCT institute FROM pg_cutoffs WHERE NOT {_rank} AND COALESCE(institute,'')<>'' "
                f"EXCEPT SELECT DISTINCT institute FROM pg_cutoffs WHERE {_rank} LIMIT 15").fetchall()]
        except Exception:
            conn.rollback(); blank_only_names = []
        db['states'] = one("SELECT COUNT(DISTINCT state) AS n FROM pg_cutoffs WHERE COALESCE(state,'') <> ''")
        db['courses'] = one("SELECT COUNT(DISTINCT course) AS n FROM pg_cutoffs WHERE COALESCE(course,'') <> ''")
        db['stipend'] = one("SELECT COUNT(*) AS n FROM pg_cutoffs WHERE stipend IS NOT NULL")
        db['bond'] = one("SELECT COUNT(*) AS n FROM pg_cutoffs WHERE bond_years IS NOT NULL")
        db['penalty'] = one("SELECT COUNT(*) AS n FROM pg_cutoffs WHERE penalty IS NOT NULL")
        try:
            years = [dict(r) for r in conn.execute(
                "SELECT year, COUNT(*) AS n FROM pg_cutoffs GROUP BY year ORDER BY year").fetchall()]
        except Exception:
            conn.rollback()
        # cut-offs whose institute name did NOT resolve to a master college
        db['linked'] = one("SELECT COUNT(DISTINCT c.institute) AS n FROM pg_cutoffs c "
                           "JOIN pg_college_alias a ON a.alias_key = "
                           "btrim(regexp_replace(lower(c.institute), '[^a-z0-9]+', ' ', 'g')) "
                           "WHERE COALESCE(c.institute,'') <> ''")
    finally:
        conn.close()

    rows_cmp = [
        ('Cut-off rows (with a rank in any round)', _CUTOFF_FILE['rows'], db.get('with_rank')),
        ('Distinct colleges',  _CUTOFF_FILE['institutes'], db.get('institutes')),
        ('Distinct states',    _CUTOFF_FILE['states'], db.get('states')),
        ('Distinct courses',   _CUTOFF_FILE['courses'], db.get('courses')),
        ('Stipend — MD/MS colleges', _CUTOFF_FILE['med_institutes'], db.get('med_institutes')),
        ('Stipend — DNB colleges',   _CUTOFF_FILE['dnb_institutes'], db.get('dnb_institutes')),
    ]
    # The real question: do the RANKED rows match the file? Extra blank-rank rows
    # (stipend/bond/penalty-only) are expected and explain any total-row gap.
    verdict = all(exp == got for _l, exp, got in rows_cmp)
    total_gap = (db.get('rows') or 0) - (db.get('with_rank') or 0)
    return render_template('pg_admin/college_cutoff_audit.html',
                           file=_CUTOFF_FILE, rows_cmp=rows_cmp, years=years,
                           db=db, verdict=verdict, total_gap=total_gap,
                           blank_only_names=blank_only_names,
                           active_section='goocampus_in')


# ── Purge the blank-rank cut-off rows (destructive; server-side safety re-check) ──
@login_required
def college_master_purge_blank():
    u = _require_admin()
    if not u:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    conn = get_db()
    try:
        _rank = ("(r1 IS NOT NULL OR r2 IS NOT NULL OR r3 IS NOT NULL OR r4 IS NOT NULL "
                 "OR stray IS NOT NULL OR closing_rank IS NOT NULL)")
        # SAFETY: refuse if any college would lose all its data (exists only as blank rows).
        blank_only = conn.execute(
            f"SELECT COUNT(*) AS n FROM ("
            f"  SELECT DISTINCT institute FROM pg_cutoffs WHERE NOT {_rank} AND COALESCE(institute,'')<>'' "
            f"  EXCEPT SELECT DISTINCT institute FROM pg_cutoffs WHERE {_rank}) t").fetchone()['n']
        if blank_only and blank_only > 0:
            conn.rollback()
            flash(f'Refused — {blank_only} college(s) exist only as blank-rank rows and would lose '
                  'their stipend/bond/penalty. Nothing was deleted.', 'error')
            return redirect(url_for('pg_college_master_cutoff_audit'))
        before = conn.execute("SELECT COUNT(*) AS n FROM pg_cutoffs").fetchone()['n']
        conn.execute(f"DELETE FROM pg_cutoffs WHERE NOT {_rank}")
        after = conn.execute("SELECT COUNT(*) AS n FROM pg_cutoffs").fetchone()['n']
        conn.commit()
        flash(f'Removed {before - after} blank-rank rows. Cut-off dataset is now {after:,} rows '
              '(all with a rank).', 'success')
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error(f"college_master_purge_blank: {e}")
        flash(f'Delete failed: {e}', 'error')
    finally:
        try: conn.close()
        except Exception: pass
    return redirect(url_for('pg_college_master_cutoff_audit'))


# ── College Database browser (view-only) ─────────────────────────────────────
def _ensure_course_categories(conn):
    """Backfill course_category for rows imported before the column existed.
    One set-based UPDATE (fast); falls back to a row loop only on error. The CASE
    mirrors _course_cat(); % are doubled because the db shim passes params."""
    try:
        pending = conn.execute("SELECT 1 FROM pg_college_course "
                               "WHERE COALESCE(course_category,'') = '' LIMIT 1").fetchone()
        if not pending:
            return
    except Exception:
        conn.rollback(); return
    try:
        conn.execute(
            "UPDATE pg_college_course AS c SET course_category = CASE "
            "  WHEN m.kind = 'dnb' THEN 'dnb' "
            "  WHEN c.course_level ILIKE '%%under grad%%' OR c.course ILIKE 'MBBS%%' THEN 'mbbs' "
            "  WHEN c.course ILIKE 'M.CH%%' OR c.course ILIKE 'MCH%%' OR c.course ILIKE 'DM %%' "
            "       OR c.course ILIKE 'DM-%%' OR c.course ILIKE 'DM.%%' THEN 'super' "
            "  WHEN c.course_level ILIKE '%%diploma%%' OR c.course ILIKE 'DIPLOMA%%' THEN 'diploma' "
            "  ELSE 'mdms' END "
            "FROM pg_college_master AS m "
            "WHERE m.id = c.master_id AND COALESCE(c.course_category,'') = ''")
        conn.commit()
    except Exception as e:
        conn.rollback()
        logging.error(f"_ensure_course_categories set-update failed, falling back: {e}")
        try:
            todo = conn.execute(
                "SELECT c.id, c.course, c.course_level, m.kind FROM pg_college_course c "
                "JOIN pg_college_master m ON m.id = c.master_id "
                "WHERE COALESCE(c.course_category,'') = ''").fetchall()
            updates = [(_course_cat(r['course'], r['course_level'], r['kind']), r['id']) for r in todo]
            conn.executemany("UPDATE pg_college_course SET course_category = ? WHERE id = ?", updates)
            conn.commit()
        except Exception:
            conn.rollback()


@login_required
def college_database_list():
    u = _require_admin()
    if not u:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    q = _s(request.args.get('q'))
    cat = _s(request.args.get('cat'))
    state = _s(request.args.get('state'))
    conn = get_db()
    rows, states, total, cat_counts = [], [], 0, {}
    try:
        _ensure_course_categories(conn)
        where, params = ["m.kind <> 'merged'"], []
        if q:
            frag, fp = smart_name_clause("m.college_name", q); where.append(frag); params.extend(fp)
        if cat in _CAT_KEYS:
            where.append("EXISTS (SELECT 1 FROM pg_college_course c "
                         "WHERE c.master_id = m.id AND c.course_category = ?)")
            params.append(cat)
        if state:
            where.append("m.state = ?"); params.append(state)
        wsql = (' WHERE ' + ' AND '.join(where)) if where else ''
        total = conn.execute(f"SELECT COUNT(*) AS n FROM pg_college_master m{wsql}", params).fetchone()['n']
        rows = conn.execute(
            f"SELECT m.id, m.college_name, m.kind, m.city, m.state, m.college_type, m.logo_url, "
            f"(SELECT COUNT(*) FROM pg_college_course c WHERE c.master_id = m.id) AS n_courses "
            f"FROM pg_college_master m{wsql} ORDER BY m.college_name LIMIT 400", params).fetchall()
        states = [r['state'] for r in conn.execute(
            "SELECT DISTINCT state FROM pg_college_master WHERE COALESCE(state,'') <> '' AND kind <> 'merged' ORDER BY state").fetchall()]
        all_names = [r['college_name'] for r in conn.execute(
            "SELECT college_name FROM pg_college_master WHERE kind <> 'merged' ORDER BY college_name").fetchall()]
        # colleges offering ≥1 course in each bucket
        for r in conn.execute("SELECT course_category AS cat, COUNT(DISTINCT master_id) AS n "
                              "FROM pg_college_course GROUP BY course_category").fetchall():
            cat_counts[r['cat']] = r['n']
        n_total = conn.execute("SELECT COUNT(*) AS n FROM pg_college_master WHERE kind <> 'merged'").fetchone()['n']
        # which buckets each shown college offers (for card chips)
        order = {k: i for i, (k, _l) in enumerate(_CAT_LABELS)}
        cat_by_college = {}
        ids = [r['id'] for r in rows]
        if ids:
            ph = ','.join(['?'] * len(ids))
            for r in conn.execute(f"SELECT DISTINCT master_id, course_category FROM pg_college_course "
                                  f"WHERE master_id IN ({ph})", ids).fetchall():
                cat_by_college.setdefault(r['master_id'], set()).add(r['course_category'])
        cat_by_college = {k: sorted([c for c in v if c in order], key=lambda c: order[c])
                          for k, v in cat_by_college.items()}
    finally:
        conn.close()
    return render_template('pg_admin/college_database.html', rows=rows, total=total,
                           states=states, q=q, cat=cat, state=state, all_names=all_names,
                           cat_labels=_CAT_LABELS, cat_counts=cat_counts, n_total=n_total,
                           cat_by_college=cat_by_college, cat_label_map=dict(_CAT_LABELS),
                           active_section='goocampus_in')


@login_required
def college_profile(master_id):
    u = _require_admin()
    if not u:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    conn = get_db()
    try:
        m = conn.execute("SELECT * FROM pg_college_master WHERE id = ?", [master_id]).fetchone()
        if not m:
            flash('College not found', 'error')
            return redirect(url_for('pg_college_database_list'))
        courses = conn.execute(
            "SELECT * FROM pg_college_course WHERE master_id = ? ORDER BY course", [master_id]).fetchall()
        aliases = conn.execute(
            "SELECT alias_name, alias_source FROM pg_college_alias WHERE master_id = ? "
            "ORDER BY alias_source, alias_name", [master_id]).fetchall()
        names = [a['alias_name'] for a in aliases]
        cutoffs = []
        if names:
            ph = ','.join(['?'] * len(names))
            cutoffs = conn.execute(
                f"SELECT course, category, quota, seat_type, r1, r2, r3, r4, stray, closing_rank, "
                f"fee, stipend, stipend_yr2, stipend_yr3, bond_years, penalty "
                f"FROM pg_cutoffs WHERE institute IN ({ph}) "
                f"ORDER BY course, category, quota", names).fetchall()
    finally:
        conn.close()
    # Group cut-offs by course + pull a representative stipend/bond/penalty (college-level).
    cutoffs_by_course, money = {}, {}
    for c in cutoffs:
        cutoffs_by_course.setdefault(c['course'] or '—', []).append(c)
        for k in ('stipend', 'stipend_yr2', 'stipend_yr3', 'bond_years', 'penalty'):
            if k not in money and c[k] is not None:
                money[k] = c[k]
    # Non-canonical names only, for the "also known as" chips near the top.
    other_names = sorted({a['alias_name'] for a in aliases
                          if _norm(a['alias_name']) != _norm(m['college_name'])})
    return render_template('pg_admin/college_profile.html', m=m, courses=courses,
                           aliases=aliases, cutoffs=cutoffs,
                           cutoffs_by_course=cutoffs_by_course, money=money,
                           other_names=other_names, active_section='goocampus_in')


@login_required
def college_name_history(master_id):
    """GET /admin/pg/college-database/<id>/name-history → JSON: every spelling this college was printed under
    (authority / year / round / file / rows / loaded) + how it was matched. Read-only (founder 2026-11-30)."""
    from flask import jsonify
    if not _require_admin():
        return jsonify({'ok': False, 'error': 'admin only'}), 403
    from pg_admin.data import name_history as NH
    conn = get_db()
    try:
        rows = NH.sightings(conn, master_id)
        return jsonify({'ok': True, 'rows': rows,
                        'spellings': len({r['spelling'] for r in rows}),
                        'authorities': sorted({str(r['authority']) for r in rows if r['authority']})})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("college_name_history: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


@login_required
def college_name_history_xlsx():
    """GET /admin/pg/college-database/name-history.xlsx — every college's name history, one Excel (read-only)."""
    from flask import Response
    if not _require_admin():
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    from pg_admin.data import name_history as NH
    conn = get_db()
    try:
        data, n = NH.xlsx(conn)
    finally:
        conn.close()
    import time as _t
    return Response(data, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': f'attachment; filename="College_Name_History_{_t.strftime("%Y-%m-%d")}.xlsx"'})


# ── Duplicate colleges: detector + surgical merge ────────────────────────────
# The master keys a college by (kind, normalised name, normalised state), and
# _norm_state collapses 'and'/'&'. Rows imported before that normalisation left
# duplicates (e.g. 'Jammu & Kashmir' vs 'Jammu and Kashmir'). This finds those
# leftover dupes and merges them WITHOUT a destructive re-import — it keeps the
# lowest id and repoints aliases / courses / favourites / choice items / predictor
# links, so master ids (and everything pointing at them) survive. (founder 2026-09-23)
_DUP_NAME_KEY = "btrim(regexp_replace(lower(COALESCE(m.college_name,'')), '[^a-z0-9]+', ' ', 'g'))"
_DUP_STATE_KEY = ("btrim(regexp_replace(regexp_replace(regexp_replace("
                  "lower(COALESCE(m.state,'')), '[^a-z0-9]+', ' ', 'g'), "
                  "'\\yand\\y', ' ', 'g'), ' +', ' ', 'g'))")


def _dup_groups(conn):
    """Master rows that share (kind, normalised name, normalised state) — the leftover
    duplicates. Returns [{kind, ids:[...], detail}] with >1 row each."""
    rows = conn.execute(
        f"SELECT m.kind AS kind, {_DUP_NAME_KEY} AS nk, {_DUP_STATE_KEY} AS sk, "
        "COUNT(*) AS n, string_agg(m.id::text, ',' ORDER BY m.id) AS ids, "
        "string_agg(m.college_name || ' — ' || COALESCE(m.state,'') || '  (#' || m.id::text || ')', "
        "'   |   ' ORDER BY m.id) AS detail "
        "FROM pg_college_master m WHERE m.kind <> 'merged' "
        f"GROUP BY m.kind, {_DUP_NAME_KEY}, {_DUP_STATE_KEY} "
        "HAVING COUNT(*) > 1 ORDER BY n DESC, detail").fetchall()
    out = []
    for r in rows:
        out.append({'kind': r['kind'], 'ids': [int(x) for x in r['ids'].split(',')],
                    'detail': r['detail']})
    return out


@login_required
def college_dupes():
    """GET /admin/pg/college-dupes — read-only preview of duplicate colleges."""
    u = _require_admin()
    if not u:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    from flask import get_flashed_messages
    conn = get_db()
    groups, err = [], ''
    try:
        groups = _dup_groups(conn)
    except Exception as e:
        err = str(e)
        try: conn.rollback()
        except Exception: pass
    finally:
        conn.close()
    flashes = "".join(
        f"<div style='padding:10px 14px;border-radius:8px;margin:0 0 10px;font-size:14px;"
        f"background:{'#dcfce7' if c=='success' else ('#fee2e2' if c=='error' else '#e0f2fe')};"
        f"color:{'#166534' if c=='success' else ('#991b1b' if c=='error' else '#075985')}'>{m}</div>"
        for c, m in get_flashed_messages(with_categories=True))
    trs = "".join(
        f"<tr><td style='padding:6px 10px'>{g['kind']}</td>"
        f"<td style='padding:6px 10px'>{len(g['ids'])}</td>"
        f"<td style='padding:6px 10px'>keep #{min(g['ids'])}, merge {', '.join('#'+str(i) for i in g['ids'] if i != min(g['ids']))}</td>"
        f"<td style='padding:6px 10px;color:#475569'>{g['detail']}</td></tr>"
        for g in groups)
    merge_btn = (
        "<form method='POST' action='/admin/pg/college-dupes/merge' "
        "onsubmit=\"return confirm('Merge all duplicate colleges? The lowest-id row is kept and everything is repointed to it. This cannot be auto-undone.');\">"
        f"<button style='padding:9px 16px;background:#F58220;color:#fff;border:none;border-radius:7px;font-weight:700;cursor:pointer'>Merge all {len(groups)} duplicate group(s)</button>"
        "</form>") if groups else ""
    html = (
        "<!doctype html><meta charset=utf-8><title>Duplicate colleges</title>"
        "<body style='font-family:system-ui;padding:24px;color:#1e293b;max-width:1100px;margin:0 auto'>"
        "<h2>Duplicate colleges in the master</h2>"
        + flashes
        + (f"<p style='color:#991b1b'>Error: {err}</p>" if err else "")
        + (f"<p><b>{len(groups)}</b> duplicate group(s) found — same college (kind + name + state) stored more than once. "
           "Merging keeps the lowest id and repoints aliases, courses, favourites, choice items and predictor links to it.</p>"
           + merge_btn
           + "<table border=1 cellpadding=0 cellspacing=0 style='border-collapse:collapse;font-size:13px;margin-top:14px;width:100%'>"
             "<tr style='background:#f1f5f9'><th style='padding:6px 10px'>Kind</th><th style='padding:6px 10px'>Rows</th>"
             "<th style='padding:6px 10px'>Action</th><th style='padding:6px 10px'>Colleges (id)</th></tr>"
           + trs + "</table>"
           if groups else "<p style='color:#166534'>✅ No duplicate colleges found.</p>")
        + "</body>")
    return html


@login_required
def college_dupes_merge():
    """POST /admin/pg/college-dupes/merge — merge every duplicate group surgically."""
    u = _require_admin()
    if not u:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    conn = get_db()
    merged_groups, deleted = 0, 0
    try:
        groups = _dup_groups(conn)
        has_choice = bool(conn.execute("SELECT 1 FROM information_schema.tables "
                                       "WHERE table_name='pg_choice_items'").fetchone())
        has_pgcol = bool(conn.execute("SELECT 1 FROM information_schema.columns "
                                      "WHERE table_name='pg_users' AND column_name='pg_college_id'").fetchone())
        for g in groups:
            ids = g['ids']
            keep = min(ids)
            dups = [i for i in ids if i != keep]
            for d in dups:
                # favourites: drop rows that would collide on (user_id, master_id), then repoint
                conn.execute("DELETE FROM pg_college_favorites f WHERE f.master_id=? "
                             "AND EXISTS (SELECT 1 FROM pg_college_favorites k "
                             "WHERE k.user_id=f.user_id AND k.master_id=?)", [d, keep])
                conn.execute("UPDATE pg_college_favorites SET master_id=? WHERE master_id=?", [keep, d])
                conn.execute("UPDATE pg_college_course SET master_id=? WHERE master_id=?", [keep, d])
                conn.execute("UPDATE pg_college_alias  SET master_id=? WHERE master_id=?", [keep, d])
                if has_choice:
                    conn.execute("UPDATE pg_choice_items SET master_id=? WHERE master_id=?", [keep, d])
                if has_pgcol:
                    conn.execute("UPDATE pg_users SET pg_college_id=? WHERE pg_college_id=?", [keep, d])
                conn.execute("DELETE FROM pg_college_master WHERE id=?", [d])
                deleted += 1
            # de-dupe the kept row's aliases + courses that doubled up from the merge
            conn.execute("DELETE FROM pg_college_alias a USING pg_college_alias b "
                         "WHERE a.master_id=? AND b.master_id=? AND a.alias_key=b.alias_key AND a.id>b.id",
                         [keep, keep])
            conn.execute("DELETE FROM pg_college_course a USING pg_college_course b "
                         "WHERE a.master_id=? AND b.master_id=? AND lower(COALESCE(a.course,''))=lower(COALESCE(b.course,'')) "
                         "AND COALESCE(a.course_category,'')=COALESCE(b.course_category,'') AND a.id>b.id",
                         [keep, keep])
            merged_groups += 1
        conn.commit()
        flash(f'Merged {merged_groups} duplicate group(s); removed {deleted} duplicate college row(s).', 'success')
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error(f"college_dupes_merge: {e}")
        flash(f'Merge failed (nothing changed): {e}', 'error')
    finally:
        conn.close()
    return redirect(url_for('pg_college_dupes'))


# ── Stipend · Bond · Penalty section ─────────────────────────────────────────
# Driven DIRECTLY by the cut-off data (pg_cutoffs), split by DEGREE family so it
# mirrors the Excel exactly: MD/MS side = degrees without 'DNB' (MD/MS/PG-Diploma/
# MCh/MPH); DNB side = degrees containing 'DNB' (DNB/DNB-Diploma). A college with
# both (e.g. a medical college with DNB-quota seats) shows in both tabs, each with
# only that family's courses.
def _stipend_family(kind):
    """Return (deg_sql_clause, deg_param) for the degree family filter."""
    if kind == 'dnb':
        return "UPPER(COALESCE(c.degree,'')) LIKE ?", '%DNB%'
    return "UPPER(COALESCE(c.degree,'')) NOT LIKE ?", '%DNB%'


_STIPEND_PER_PAGE = 100


@login_required
def college_stipend():
    u = _require_admin()
    if not u:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    kind = _s(request.args.get('kind'))
    if kind not in ('medical', 'dnb'):
        kind = 'medical'                    # always one of the two tabs (no "all")
    state = _s(request.args.get('state'))
    q = _s(request.args.get('q'))
    sort = _s(request.args.get('sort')) or 'name'
    order = {'name': 'institute ASC',
             'stipend_desc': 's1_max DESC NULLS LAST, institute ASC',
             'stipend_asc': 's1_max ASC NULLS LAST, institute ASC'}.get(sort, 'institute ASC')
    try:
        page = max(1, int(request.args.get('page', 1)))
    except Exception:
        page = 1
    deg_clause, deg_param = _stipend_family(kind)
    conn = get_db()
    rows, states, total, all_names = [], [], 0, []
    try:
        # Grouped by the cut-off's OWN institute name → count is faithful to the Excel
        # (no double-count from names that exist in both a medical & a DNB master).
        where = [deg_clause,
                 "(c.stipend IS NOT NULL OR c.bond_years IS NOT NULL OR c.penalty IS NOT NULL)"]
        params = [deg_param]
        if state:
            where.append("c.state = ?"); params.append(state)
        if q:
            frag, fp = smart_name_clause("c.institute", q); where.append(frag); params.extend(fp)
        wsql = " WHERE " + " AND ".join(where)
        total = conn.execute("SELECT COUNT(DISTINCT c.institute) AS n FROM pg_cutoffs c" + wsql,
                             params).fetchone()['n']
        offset = (page - 1) * _STIPEND_PER_PAGE
        rows = conn.execute(
            "SELECT c.institute AS institute, MAX(c.state) AS state, "
            "MIN(c.stipend) AS s1_min, MAX(c.stipend) AS s1_max, "
            "MIN(c.stipend_yr2) AS s2_min, MAX(c.stipend_yr2) AS s2_max, "
            "MIN(c.stipend_yr3) AS s3_min, MAX(c.stipend_yr3) AS s3_max, "
            "MIN(c.bond_years) AS b_min, MAX(c.bond_years) AS b_max, "
            "MIN(c.penalty) AS p_min, MAX(c.penalty) AS p_max, "
            "COUNT(DISTINCT c.course) AS n_courses, "
            "MAX(a.master_id) AS id "
            "FROM pg_cutoffs c "
            "LEFT JOIN pg_college_alias a ON a.alias_key = btrim(regexp_replace(lower(c.institute), '[^a-z0-9]+', ' ', 'g'))"
            + wsql + " GROUP BY c.institute ORDER BY " + order +
            " LIMIT ? OFFSET ?", params + [_STIPEND_PER_PAGE, offset]).fetchall()
        states = [r['state'] for r in conn.execute(
            "SELECT DISTINCT state FROM pg_cutoffs WHERE COALESCE(state,'') <> '' ORDER BY state").fetchall()]
        all_names = [r['institute'] for r in conn.execute(
            "SELECT DISTINCT c.institute FROM pg_cutoffs c WHERE " + deg_clause +
            " AND (c.stipend IS NOT NULL OR c.bond_years IS NOT NULL OR c.penalty IS NOT NULL) "
            "ORDER BY c.institute", [deg_param]).fetchall()]
    finally:
        conn.close()
    pages = max(1, (total + _STIPEND_PER_PAGE - 1) // _STIPEND_PER_PAGE)
    return render_template('pg_admin/college_stipend.html', rows=rows, total=total,
                           states=states, kind=kind, state=state, sort=sort, q=q,
                           page=page, pages=pages, per_page=_STIPEND_PER_PAGE,
                           all_names=all_names, active_section='goocampus_in')


@login_required
def college_stipend_detail(master_id):
    """Per-speciality stipend/bond/penalty for one college, for ONE degree family."""
    u = _require_admin()
    if not u:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    kind = _s(request.args.get('kind'))
    if kind not in ('medical', 'dnb'):
        kind = 'medical'
    deg_clause, deg_param = _stipend_family(kind)
    conn = get_db()
    try:
        m = conn.execute("SELECT * FROM pg_college_master WHERE id = ?", [master_id]).fetchone()
        if not m:
            flash('College not found', 'error')
            return redirect(url_for('pg_college_stipend', kind=kind))
        names = [a['alias_name'] for a in conn.execute(
            "SELECT alias_name FROM pg_college_alias WHERE master_id = ?", [master_id]).fetchall()]
        specialities = []
        if names:
            ph = ','.join(['?'] * len(names))
            specialities = conn.execute(
                f"SELECT c.course AS course, MAX(c.degree) AS degree, "
                f"MAX(c.stipend) AS s1, MAX(c.stipend_yr2) AS s2, MAX(c.stipend_yr3) AS s3, "
                f"MAX(c.bond_years) AS bond, MAX(c.penalty) AS penalty "
                f"FROM pg_cutoffs c WHERE c.institute IN ({ph}) AND " + deg_clause +
                " AND (c.stipend IS NOT NULL OR c.bond_years IS NOT NULL OR c.penalty IS NOT NULL) "
                " GROUP BY c.course ORDER BY c.course", names + [deg_param]).fetchall()
    finally:
        conn.close()
    return render_template('pg_admin/college_stipend_detail.html', m=m,
                           specialities=specialities, back_kind=kind, kind=kind,
                           active_section='goocampus_in')


# ── College Fees section (course × college fees by quota / category) ─────────
# Same cut-off data (pg_cutoffs.fee), but the grain is per QUOTA + CATEGORY seat,
# because fees differ by seat type (Govt vs Management/Paid vs NRI). This is the
# team-side mirror of the goocampus.in /api/pg/fees explorer — also lets us confirm
# how much fee data the uploaded cut-offs actually carry.
_FEES_PER_PAGE = 100


@login_required
def college_fees():
    u = _require_admin()
    if not u:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    kind = _s(request.args.get('kind'))
    if kind not in ('medical', 'dnb', ''):
        kind = ''
    state = _s(request.args.get('state'))
    authority = _s(request.args.get('authority'))      # counselling authority the seat belongs to (2026-11-12)
    ctype = _s(request.args.get('ctype'))              # college / institute type
    quota = _s(request.args.get('quota'))
    category = _s(request.args.get('category'))
    q = _s(request.args.get('q'))
    fy = _s(request.args.get('fy'))          # '' all | '2026' has a 2026-27 fee | '2025' only the 2025 fee
    if fy not in ('', '2026', '2025'):
        fy = ''
    sort = _s(request.args.get('sort')) or 'fee_asc'
    order = {'fee_asc': 'fee ASC NULLS LAST, institute ASC',
             'fee_desc': 'fee DESC NULLS LAST, institute ASC',
             'name': 'institute ASC, course ASC'}.get(sort, 'fee ASC NULLS LAST, institute ASC')
    try:
        page = max(1, int(request.args.get('page', 1)))
    except Exception:
        page = 1
    conn = get_db()
    from pg_admin.data import fees as _FEES          # 2026-27 fee where verified, else 2025 (2026-11-11)
    eff, effy, fj = _FEES.eff_fee(conn), _FEES.eff_year(conn), _FEES.join_sql(conn)
    # every fee, cut-off or not (founder 2026-11-16): 2025 cut-off seat types + 2026-27 fees with no cut-off row
    src = _FEES.source_sql(conn)
    # Cascading filters (founder 2026-11-12): Family → Authority → State → College type → Quota → Category.
    # Each dropdown lists only the values that exist for the filters chosen ABOVE it; a chosen value that no
    # longer exists under the upstream choices is dropped (the page JS also clears downstream on change).
    _kind_sql = {'dnb': ("UPPER(COALESCE(c.degree,'')) LIKE ?", '%DNB%'),
                 'medical': ("UPPER(COALESCE(c.degree,'')) NOT LIKE ?", '%DNB%')}.get(kind)
    _casc = [['authority', 'c.authority', authority], ['state', 'c.state', state],
             ['ctype', 'c.institute_type', ctype], ['quota', 'c.quota', quota], ['category', 'c.category', category]]
    opts = {}
    try:
        for i, (name, col, val) in enumerate(_casc):
            w, pr = ["COALESCE(c.is_reference,0)=0", f"COALESCE({col},'')<>''"], []
            if _kind_sql:
                w.append(_kind_sql[0]); pr.append(_kind_sql[1])
            for _n, ucol, uval in _casc[:i]:
                if uval:
                    w.append(f"{ucol} = ?"); pr.append(uval)
            opts[name] = [r['v'] for r in conn.execute(
                f"SELECT DISTINCT {col} AS v FROM {src} c WHERE " + " AND ".join(w) + " ORDER BY 1", pr).fetchall()]
            if val and val not in opts[name]:
                _casc[i][2] = ''
    except Exception as e:
        logging.warning("college_fees options: %s", e)
        try: conn.rollback()
        except Exception: pass
    authority, state, ctype, quota, category = (x[2] for x in _casc)
    where = ["COALESCE(c.is_reference,0)=0", f"{eff} IS NOT NULL", f"{eff} > 1"]
    params = []
    if kind == 'dnb':
        where.append("UPPER(COALESCE(c.degree,'')) LIKE ?"); params.append('%DNB%')
    elif kind == 'medical':
        where.append("UPPER(COALESCE(c.degree,'')) NOT LIKE ?"); params.append('%DNB%')
    if state:
        where.append("c.state = ?"); params.append(state)
    if authority:
        where.append("c.authority = ?"); params.append(authority)
    if ctype:
        where.append("c.institute_type = ?"); params.append(ctype)
    if quota:
        where.append("c.quota = ?"); params.append(quota)
    if category:
        where.append("c.category = ?"); params.append(category)
    if q:
        fi, pi = smart_name_clause("c.institute", q)
        fc, pc = smart_name_clause("c.course", q)
        where.append(f"({fi} OR {fc})"); params.extend(pi + pc)
    if fy and _FEES.available(conn):
        where.append("f26.id IS NOT NULL" if fy == '2026' else "f26.id IS NULL")
    wsql = " WHERE " + " AND ".join(where)
    grp = " GROUP BY c.authority, c.institute, c.course, c.quota, c.category "
    rows, states, quotas, cats, total, priced_seats, fee26 = [], [], [], [], 0, 0, []
    authorities, ctypes = [], []
    try:
        fee26 = _FEES.summary(conn)
        conn.execute("SET LOCAL enable_nestloop = off")   # 2026-11-17: medical filter → nested-loop plan, >25 s
        total = conn.execute("SELECT COUNT(*) AS n FROM (SELECT 1 FROM " + src + " c" + fj + wsql + grp + ") t",
                             params).fetchone()['n']
        offset = (page - 1) * _FEES_PER_PAGE
        rows = conn.execute(
            "SELECT c.authority AS authority, c.institute AS institute, c.course AS course, MAX(c.degree) AS degree, "
            "c.quota AS quota, c.category AS category, MAX(c.state) AS state, "
            f"MAX(c.institute_type) AS institute_type, MAX({eff}) AS fee, MAX({effy}) AS fee_year, "
            "MAX(c.fee) AS fee_2025, " + ("MAX(f26.fee_total)" if _FEES.available(conn) else "NULL") + " AS fee_2026, "
            "MAX(a.master_id) AS id" + _FEES.detail_sql(conn) + " FROM " + src + " c "
            "LEFT JOIN pg_college_alias a ON a.alias_key = btrim(regexp_replace(lower(c.institute), '[^a-z0-9]+', ' ', 'g'))"
            + fj + wsql + grp + " ORDER BY " + order + " LIMIT ? OFFSET ?",
            params + [_FEES_PER_PAGE, offset]).fetchall()
        rows = [_FEES.present(dict(r)) for r in rows]
        for r in rows:
            r['fee_2025'] = float(r['fee_2025']) if r.get('fee_2025') is not None else None
            r['fee_2026'] = float(r['fee_2026']) if r.get('fee_2026') is not None else None
        # coverage: how many priced seat-rows exist at all (any filter off)
        priced_seats = conn.execute(
            "SELECT COUNT(*) AS n FROM pg_cutoffs WHERE COALESCE(is_reference,0)=0 "
            "AND fee IS NOT NULL AND fee > 1").fetchone()['n']
        states, quotas, cats = opts.get('state', []), opts.get('quota', []), opts.get('category', [])
        authorities, ctypes = opts.get('authority', []), opts.get('ctype', [])
    finally:
        conn.close()
    pages = max(1, (total + _FEES_PER_PAGE - 1) // _FEES_PER_PAGE)
    return render_template('pg_admin/college_fees.html', rows=rows, total=total,
                           priced_seats=priced_seats, states=states, quotas=quotas,
                           categories=cats, kind=kind, state=state, quota=quota,
                           category=category, q=q, sort=sort, page=page, pages=pages,
                           per_page=_FEES_PER_PAGE, active_section='goocampus_in', fee26=fee26, fy=fy,
                           authorities=authorities, authority=authority, ctypes=ctypes, ctype=ctype)


# ── Edit a college's master fields (team fills logos / corrects data) ─────────
_EDIT_FIELDS = [
    ('college_name', 'College name', 'text'), ('university', 'University', 'text'),
    ('logo_url', 'Logo URL', 'text'), ('official_website', 'Official website', 'text'),
    ('city', 'City', 'text'), ('state', 'State', 'text'), ('district', 'District', 'text'),
    ('country', 'Country', 'text'), ('college_type', 'College type', 'text'),
    ('accreditation', 'Accreditation', 'text'), ('college_stream', 'Stream', 'text'),
    ('established_year', 'Established year', 'text'), ('nearest_airport', 'Nearest airport', 'text'),
    ('winter_min_temp', 'Winter min temp', 'text'), ('summer_max_temp', 'Summer max temp', 'text'),
    ('latitude', 'Latitude', 'text'), ('longitude', 'Longitude', 'text'),
    ('opd', 'OPD', 'text'), ('ipd', 'IPD', 'text'), ('bed_count', 'Bed count', 'text'),
    ('mess_fee_min', 'Mess fee min', 'num'), ('mess_fee_max', 'Mess fee max', 'num'),
    ('mess_fee_currency', 'Mess fee currency', 'text'),
    ('hostel_fee_min', 'Hostel fee min', 'num'), ('hostel_fee_max', 'Hostel fee max', 'num'),
    ('hostel_fee_currency', 'Hostel fee currency', 'text'),
]


@login_required
def college_edit(master_id):
    u = _require_admin()
    if not u:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    conn = get_db()
    try:
        m = conn.execute("SELECT * FROM pg_college_master WHERE id = ?", [master_id]).fetchone()
    finally:
        conn.close()
    if not m:
        flash('College not found', 'error')
        return redirect(url_for('pg_college_database_list'))
    return render_template('pg_admin/college_edit.html', m=m, fields=_EDIT_FIELDS,
                           active_section='goocampus_in')


@login_required
def college_edit_save(master_id):
    u = _require_admin()
    if not u:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    conn = get_db()
    try:
        if not conn.execute("SELECT 1 FROM pg_college_master WHERE id = ?", [master_id]).fetchone():
            conn.close(); flash('College not found', 'error')
            return redirect(url_for('pg_college_database_list'))
        cols, vals = [], []
        for col, _label, kind in _EDIT_FIELDS:
            raw = request.form.get(col, '')
            cols.append(f"{col} = ?")
            vals.append(_num(raw) if kind == 'num' else _s(raw))
        vals.append(master_id)
        conn.execute(f"UPDATE pg_college_master SET {', '.join(cols)} WHERE id = ?", vals)
        conn.commit()
        flash('Saved.', 'success')
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error(f"college_edit_save: {e}")
        flash(f'Save failed: {e}', 'error')
    finally:
        try: conn.close()
        except Exception: pass
    return redirect(url_for('pg_college_profile', master_id=master_id))
