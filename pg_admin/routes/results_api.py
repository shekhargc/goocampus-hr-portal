"""NEET-PG 2026 counselling RESULTS — import + the dashboard / counsellor APIs (founder 2026-10-24).

Import (X-News-Key, from the team's Mac — tools/results/):
  POST /api/pg/results/ingest       one authority + round: rows as published + the official PDF.
                                    College and course names are resolved here through the name memory
                                    (pg_admin/name_memory.py) so every authority's spelling lands on one
                                    standard name; unsure names wait in /admin/pg/name-memory.
Read (X-PG-Key, goocampus.in dashboard + Counselling Desk):
  GET /api/pg/results/rounds        which results exist (authority, round, provisional/final, short_name, dnb_count,
                                    revised = corrected list re-published, replaced_at, notice + notice_url)
  POST /api/pg/results/notice       (X-News-Key) set / clear one round's notice; team: /admin/pg/result-rounds
  GET /api/pg/results               search allotments (rank, college, course, quota, category, state, type)
  GET /api/pg/results/facets        filter values for one round
  GET /api/pg/results/rank          every allotment for one rank (also ?me=1 with the doctor's token)
  GET /api/pg/results/cutoffs       2026 closing rank per college × course × quota × category, next to the
                                    2025 closing rank of the SAME round, with the change (+ ?rank= "open at
                                    your rank")
  GET /api/pg/results/trends        the same comparison summed up by course / state / college type + movers
  GET /api/pg/results/leftover      seat matrix seats minus seats allotted so far = seats left for next round
DNB courses stay hidden from doctors (HIDE_DNB), like everywhere else.
"""
import base64
import logging
import re
import statistics
import time
from collections import defaultdict, Counter
from flask import request, jsonify, render_template, redirect, url_for, flash
from db import get_db
from core.auth import login_required
from pg_admin import name_memory as NM
from pg_admin.allotments import OTHER_LIST_RANKS

YEAR = '2026-27'
ROUND_COL = {1: 'r1', 2: 'r2', 3: 'r3', 4: 'r4'}      # 2025 cut-off column for the same round


def _s(v):
    return str(v).strip() if v is not None else ''


def _int(v):
    try:
        return int(str(v).replace(',', '').strip())
    except (TypeError, ValueError):
        return None


def _college_type(it):
    it = (it or '').lower()
    if 'deemed' in it:
        return 'Deemed'
    if it.startswith('central'):
        return 'Central University'
    if 'private' in it:
        return 'Private'
    if 'afms' in it or 'armed' in it:
        return 'Armed Forces'
    return 'Government' if it else ''


def cutoff_authority(code):
    """Our authority code → the authority label used in the 2025 cut-offs ('MCC (All India)', 'Karnataka', …)."""
    if code == 'mcc':
        return 'MCC (All India)'
    from pg_admin.authorities import get_authority
    a = get_authority(code) or {}
    st = (a.get('state') if isinstance(a, dict) else a[2]) or ''
    # the 2025 cut-offs spell J&K 'Jammu and Kashmir' (authority list: 'Jammu & Kashmir') — founder 2026-12-10
    return 'Jammu and Kashmir' if st == 'Jammu & Kashmir' else st


def _qn(q):
    """2025 cut-offs split NRI into 'NRI Quota - Priority 1/2'; results and comparisons use one 'NRI Quota'."""
    return 'NRI Quota' if (q or '').startswith('NRI Quota') else (q or '')


def _college_info(conn, names):
    """standard name → (state, college type), from the cut-offs, else the College Database."""
    out = {}
    if not names:
        return out
    for r in conn.execute("SELECT institute, MAX(state) AS state, MAX(institute_type) AS it FROM pg_cutoffs "
                          "WHERE institute = ANY(?) GROUP BY institute", [list(names)]).fetchall():
        out[r['institute']] = (r['state'] or '', _college_type(r['it']))
    rest = [n for n in names if n not in out]
    if rest:
        for r in conn.execute("SELECT college_name, MAX(state) AS state, MAX(college_type) AS it FROM pg_college_master "
                              "WHERE kind='medical' AND college_name = ANY(?) GROUP BY college_name", [rest]).fetchall():
            out[r['college_name']] = (r['state'] or '', _college_type(r['it']))
    return out


def _display_college(r):
    """Standard name, else the name exactly as published. DNB hospitals are never renamed: always MCC's full text
    (founder 2026-10-24 — the site bolds the part before the first comma)."""
    if r.get('section') == 'dnb':
        return r.get('institute_raw') or ''
    return r.get('institute') or r.get('institute_raw') or ''


def _clean_names(conn, rows, field='institute', look=None):
    """Add college_id + college_clean (College Database clean name) to allotment / cut-off rows for display
    (founder 2026-11-29: same college, same name everywhere). Existing name fields are left as they are (search,
    filters and the authority's own spelling keep working). DNB hospitals keep their published name (not listed)."""
    from pg_admin.data.clean_names import lookup_fn
    look = look or lookup_fn(conn)
    for r in rows or []:
        if r.get('section') == 'dnb' or r.get('program') == 'dnb':
            r['college_id'], r['college_clean'] = None, r.get('college') or r.get(field) or r.get('institute_raw') or ''
        else:
            r['college_id'], r['college_clean'] = look(r.get(field) or r.get('institute_raw') or '')
        if r.get('prev_college'):
            r['prev_college_clean'] = r['prev_college'] if r.get('section') == 'dnb' else look(r['prev_college'])[1]
    return rows


def _program(a):
    """program=dnb → DNB seats only (DNB quota: DNB, DNB Diploma, post-MBBS DNB); default MD/MS + diploma."""
    return ["COALESCE(r.section,'') = 'dnb'"] if _s(a.get('program')).lower() == 'dnb' else _hide_dnb()


def _apply_memory(conn, fixed):
    """Write newly matched names onto results already imported (+ state / type), and refresh match counts."""
    for (kind, raw_key), std in fixed.items():
        col, scol = ('institute', 'institute_raw') if kind == 'college' else ('course', 'course_raw')
        conn.execute(f"UPDATE pg_results SET {col}=? WHERE COALESCE({col},'')='' AND "
                     f"btrim(regexp_replace(lower({scol}), '[^a-z0-9]+', ' ', 'g'))=?", [std, raw_key])
        if kind == 'college':
            info = _college_info(conn, {std}).get(std)
            if info:
                conn.execute("UPDATE pg_results SET state=?, college_type=? WHERE institute=?", [info[0], info[1], std])
    _recount_matched(conn)


def _recount_matched(conn):
    """matched_rows = rows whose college + course resolved (DNB rows always count: DNB hospitals are not in the
    College Database). One rule for the importer and the Name Matching page."""
    conn.execute("UPDATE pg_results_source s SET matched_rows=(SELECT COUNT(*) FROM pg_results r WHERE "
                 "r.authority_code=s.authority_code AND r.academic_year=s.academic_year AND r.round=s.round "
                 "AND (r.section='dnb' OR (COALESCE(r.institute,'')<>'' AND COALESCE(r.course,'')<>'')))")


def _ensure():
    from pg_admin.data.results_tables import ensure_results_tables
    ensure_results_tables()


# ───────────────────────────── import ─────────────────────────────
_ROW = ('sno', 'rank', 'quota_raw', 'quota', 'institute_raw', 'course_raw', 'section', 'allotted_category',
        'allotted_category_raw', 'candidate_category', 'remarks')


ROUND_STATUSES = ('fresh', 'upgraded', 'retained')
ROUND_STATUS_LABEL = {'fresh': 'Fresh allotment in {round}', 'upgraded': 'Upgraded in {round}',
                      'retained': 'Retained {prev} seat'}
NOT_RETAINED = "COALESCE(r.round_status,'') <> 'retained'"   # rows that took a seat IN this round


def round_status_label(status, rnd, prev_round=''):
    """'Upgraded in Round 2' / 'Fresh allotment in Round 2' / 'Retained Round 1 seat' ('' when not set)."""
    t = ROUND_STATUS_LABEL.get(status or '')
    return t.format(round=rnd or 'this round', prev=prev_round or 'earlier') if t else ''


def _fill_retained(conn, auth, year, rnd):
    """A 'retained' row keeps the earlier-round seat; the authority prints no category for it → copy category,
    standard names, state and type from that earlier row (same rank + same seat as published)."""
    conn.execute(
        "UPDATE pg_results r SET allotted_category=p.allotted_category, allotted_category_raw=p.allotted_category_raw, "
        "candidate_category=COALESCE(NULLIF(r.candidate_category,''), p.candidate_category), "
        "institute=COALESCE(NULLIF(r.institute,''), p.institute), course=COALESCE(NULLIF(r.course,''), p.course), "
        "state=COALESCE(NULLIF(r.state,''), p.state), college_type=COALESCE(NULLIF(r.college_type,''), p.college_type) "
        "FROM pg_results p WHERE r.authority_code=? AND r.academic_year=? AND r.round=? AND r.round_status='retained' "
        "AND COALESCE(r.allotted_category,'')='' AND p.authority_code=r.authority_code AND p.academic_year=r.academic_year "
        "AND p.round<>r.round AND p.rank=r.rank AND p.institute_raw=r.institute_raw AND p.course_raw=r.course_raw "
        "AND COALESCE(p.allotted_category,'')<>''", [auth, year, rnd])


def api_results_ingest():
    """POST /api/pg/results/ingest (X-News-Key)
    {authority_code, year, round, round_order, status: provisional|final, title, published_on,
     source_file_name, pdf_name, pdf_b64, notes, rows:[{sno, rank, quota_raw, quota, institute_raw,
     course_raw, section, allotted_category, allotted_category_raw, candidate_category, remarks
     [, round_status: fresh|upgraded|retained, round_status_raw, prev_quota_raw, prev_quota, prev_institute_raw,
       prev_course_raw, prev_course, prev_remarks]}]}
    Round 2+ (tools/results/mcc_r2.py): a 'retained' row prints no category → filled from the earlier round's row of
    the same rank + seat when the round is finished.
    Replaces that one (authority, year, round). Big lists go in parts so no request runs long:
    mode 'start' (clears the round, inserts its rows) → 'append' … → 'finish' (rows optional; saves the
    source row + PDF, counts taken from what is stored). No mode = all in one call."""
    from pg_admin.routes.api_news_ingest import _ok
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    d = request.get_json(silent=True) or {}
    auth, rnd = _s(d.get('authority_code')), _s(d.get('round'))
    year = _s(d.get('year')) or YEAR
    rows = d.get('rows') or []
    mode = _s(d.get('mode')) or 'all'
    # NBEMS post-MBBS diplomas printed as plain diplomas by state lists → DNB (hidden), like MCC (founder 2026-11-27)
    for r in rows:
        if _s(r.get('section')) == 'diploma' and re.search(NBEMS_DIPLOMA_RE, _s(r.get('course_raw')), re.I):
            r['section'] = 'dnb'
    if mode not in ('all', 'start', 'append', 'finish'):
        return jsonify({'ok': False, 'error': 'bad mode'}), 400
    if not auth or not rnd or (not rows and mode != 'finish'):
        return jsonify({'ok': False, 'error': 'authority_code, round and rows required'}), 400
    pdf = None
    if d.get('pdf_b64'):
        try:
            pdf = base64.b64decode(d['pdf_b64'])
        except Exception:
            return jsonify({'ok': False, 'error': 'bad pdf_b64'}), 400
    _ensure()
    conn = get_db()
    try:
        # DNB hospitals are hidden from doctors and are not in our college list — keep them as published
        # (matching them would only flood the review queue). An importer's explicit standard name wins
        # and is remembered.
        if mode in ('all', 'start'):
            NM.seed(conn)                 # what the seat matrices already matched (never overwrites)
        listed = [r for r in rows if _s(r.get('section')) != 'dnb']
        for kind, raw_f, std_f in (('college', 'institute_raw', 'institute'), ('course', 'course_raw', 'course')):
            for raw, std in {(_s(r.get(raw_f)), _s(r.get(std_f))) for r in listed if _s(r.get(std_f)) and _s(r.get(raw_f))}:
                NM.teach(conn, kind, raw, std, auth)
        colleges = NM.resolve(conn, 'college', [_s(r.get('institute_raw')) for r in listed] +
                              [_s(r.get('prev_institute_raw')) for r in listed if _s(r.get('prev_institute_raw'))], auth)
        courses = NM.resolve(conn, 'course', [_s(r.get('course_raw')) for r in listed] +
                             [_s(r.get('prev_course_raw')) for r in listed if _s(r.get('prev_course_raw'))], auth)
        info = _college_info(conn, {v['std'] for v in colleges.values() if v['std']})
        old = conn.execute("SELECT status, row_count, is_revised FROM pg_results_source WHERE authority_code=? AND academic_year=? "
                           "AND round=?", [auth, year, rnd]).fetchone()
        if mode in ('all', 'start'):
            conn.execute("DELETE FROM pg_results WHERE authority_code=? AND academic_year=? AND round=?", [auth, year, rnd])
        batch, matched = [], 0
        for r in rows:
            ir, cr = _s(r.get('institute_raw')), _s(r.get('course_raw'))
            dnb = _s(r.get('section')) == 'dnb'
            inst = '' if dnb else (colleges.get(ir) or {}).get('std', '')
            course = _s(r.get('course')) if dnb else (courses.get(cr) or {}).get('std', '')
            st, ct = info.get(inst, ('', ''))
            matched += 1 if (inst and course) or dnb else 0
            pir, pcr = _s(r.get('prev_institute_raw')), _s(r.get('prev_course_raw'))
            pinst = '' if (dnb or not pir) else (colleges.get(pir) or {}).get('std', '')
            pcourse = _s(r.get('prev_course')) if dnb else ((courses.get(pcr) or {}).get('std', '') if pcr else '')
            rs = _s(r.get('round_status')).lower()
            batch.append([auth, year, rnd, _int(r.get('sno')), _int(r.get('rank')), _int(r.get('rank_ai')),
                          _s(r.get('quota_raw')),
                          _s(r.get('quota')), ir, inst, st, ct, cr, course, _s(r.get('section')) or 'mdms',
                          _s(r.get('allotted_category')), _s(r.get('allotted_category_raw')),
                          _s(r.get('candidate_category')), _s(r.get('remarks')),
                          rs if rs in ROUND_STATUSES else '', _s(r.get('round_status_raw')),
                          _s(r.get('prev_quota_raw')), _s(r.get('prev_quota')), pir, pinst, pcr, pcourse,
                          _s(r.get('prev_remarks'))])
        if batch:
            conn.execute_batch(
                "INSERT INTO pg_results (authority_code, academic_year, round, sno, rank, rank_ai, quota_raw, quota, "
                "institute_raw, institute, state, college_type, course_raw, course, section, allotted_category, "
                "allotted_category_raw, candidate_category, remarks, round_status, round_status_raw, prev_quota_raw, "
                "prev_quota, prev_institute_raw, prev_institute, prev_course_raw, prev_course, prev_remarks) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                batch, page_size=1000)
        if mode in ('start', 'append'):
            conn.commit()
            return jsonify({'ok': True, 'mode': mode, 'rows': len(rows), 'matched_rows': matched,
                            'colleges_to_review': sorted({k for k, v in colleges.items() if v['status'] != 'ok'})})
        if mode in ('all', 'finish'):
            _fill_retained(conn, auth, year, rnd)
        if mode == 'finish':        # counts from everything stored for this round
            t = conn.execute("SELECT COUNT(*) AS n, SUM(CASE WHEN section='dnb' OR (COALESCE(institute,'')<>'' AND "
                             "COALESCE(course,'')<>'') THEN 1 ELSE 0 END) AS m FROM pg_results WHERE authority_code=? "
                             "AND academic_year=? AND round=?", [auth, year, rnd]).fetchone()
            n_rows, matched = int(t['n'] or 0), int(t['m'] or 0)
        else:
            n_rows = len(rows)
        vals = [int(d.get('round_order') or 1), _s(d.get('status')) or 'provisional', _s(d.get('title')),
                _s(d.get('published_on')), _s(d.get('source_file_name')), _s(d.get('pdf_name')), n_rows, matched,
                _s(d.get('notes'))]
        src = conn.execute("SELECT id FROM pg_results_source WHERE authority_code=? AND academic_year=? AND round=?",
                           [auth, year, rnd]).fetchone()
        if src:
            conn.execute("UPDATE pg_results_source SET round_order=?, status=?, title=?, published_on=?, "
                         "source_file_name=?, pdf_name=?, row_count=?, matched_rows=?, notes=?, "
                         "uploaded_at=CURRENT_TIMESTAMP WHERE id=?", vals + [src['id']])
            sid = src['id']
        else:
            sid = conn.execute("INSERT INTO pg_results_source (round_order, status, title, published_on, source_file_name, "
                               "pdf_name, row_count, matched_rows, notes, authority_code, academic_year, round) "
                               "VALUES (?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id", vals + [auth, year, rnd]).fetchone()['id']
        if old:
            conn.execute("UPDATE pg_results_source SET prev_status=?, prev_row_count=?, prev_replaced_at=CURRENT_TIMESTAMP "
                         "WHERE id=?", [old['status'] or '', old['row_count'], sid])
        # 'revised': true only when the importer says the authority re-published a corrected list; without it a
        # re-post of the same status keeps the earlier flag, a status change (provisional → final) clears it
        if 'revised' in d:
            revised = 1 if d.get('revised') else 0
        else:
            revised = (old['is_revised'] or 0) if old and (old['status'] or '') == vals[1] else 0
        conn.execute("UPDATE pg_results_source SET is_revised=? WHERE id=?", [revised, sid])
        if pdf:
            conn.execute("UPDATE pg_results_source SET pdf_data=? WHERE id=?", [pdf, sid])
        conn.commit()
        need = sorted({k for k, v in colleges.items() if v['status'] != 'ok'})
        needc = sorted({k for k, v in courses.items() if v['status'] != 'ok'})
        how = defaultdict(int)
        for v in colleges.values():
            how[v['how'] + ('' if v['status'] == 'ok' else '_' + v['status'])] += 1
        return jsonify({'ok': True, 'rows': n_rows, 'matched_rows': matched, 'colleges': len(colleges),
                        'college_match': dict(how), 'colleges_to_review': need[:60], 'colleges_to_review_n': len(need),
                        'courses_to_review': needc, 'replaced': dict(old) if old else None})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_results_ingest: %s", e)
        return jsonify({'ok': False, 'error': 'server_error', 'detail': str(e)[:300]}), 500
    finally:
        conn.close()


def api_name_memory_seed():
    """POST /api/pg/name-memory/seed (X-News-Key) — fill the memory from what is already matched."""
    from pg_admin.routes.api_news_ingest import _ok
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    _ensure()
    conn = get_db()
    try:
        n = NM.seed(conn)
        fixed = NM.rematch_pending(conn)          # review names that today's standards now recognise
        _apply_memory(conn, fixed)
        n['rematched'] = {k[1]: v for k, v in fixed.items()}
        conn.commit()
        tot = conn.execute("SELECT kind, status, COUNT(*) AS n FROM pg_name_memory GROUP BY kind, status").fetchall()
        return jsonify({'ok': True, 'seeded': n, 'memory': [dict(r) for r in tot]})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_name_memory_seed: %s", e)
        return jsonify({'ok': False, 'error': 'server_error', 'detail': str(e)[:300]}), 500
    finally:
        conn.close()


# ───────────────────────────── read APIs ─────────────────────────────
def _auth():
    from pg_admin.routes.api import _authorized
    return _authorized()


def _hide_dnb():
    from pg_admin.routes.api import HIDE_DNB
    return ["COALESCE(r.section,'') <> 'dnb'"] if HIDE_DNB else []


def _pick_round(conn, auth, year, rnd):
    """The round asked for, else the latest published round of that authority."""
    q = ("SELECT round, round_order, status FROM pg_results_source WHERE authority_code=? AND academic_year=? "
         "AND COALESCE(is_hidden,0)=0")
    if rnd:
        r = conn.execute(q + " AND round=?", [auth, year, rnd]).fetchone()
    else:
        # same round_order: the main list ('Round 2') before its side lists ('Round 2 (PwD)') — website 2026-11-26
        r = conn.execute(q + " ORDER BY round_order DESC, (round LIKE '%%(%%') ASC, row_count DESC LIMIT 1",
                         [auth, year]).fetchone()
    return dict(r) if r else None


SEAT_STATUS_COLS = ("r.round_status, r.round_status_raw, r.prev_quota, r.prev_quota_raw, r.prev_institute, "
                    "r.prev_institute_raw, r.prev_course, r.prev_course_raw")


def _prev_round_name(conn, auth, year, rd):
    """Name of the round before this one for the authority ('Round 1'), '' for its first round."""
    try:
        r = conn.execute("SELECT round FROM pg_results_source WHERE authority_code=? AND academic_year=? "
                         "AND round_order < ? ORDER BY round_order DESC LIMIT 1",
                         [auth, year, int(rd.get('round_order') or 1)]).fetchone()
        return r['round'] if r else ''
    except Exception:
        conn.rollback()
        return ''


def _seat_status(r, rnd, prev_round):
    """Round 2+ fields on an allotment row: round_status (fresh|upgraded|retained|''), round_status_label,
    prev_college / prev_course / prev_quota (the earlier seat, upgraded rows only). Drops the raw prev_* columns."""
    st = r.get('round_status') or ''
    r['round_status'] = st
    r['round_status_label'] = round_status_label(st, rnd, prev_round)
    pi = r.pop('prev_institute', '') or ''
    pir = r.pop('prev_institute_raw', '') or ''
    pc, pcr = r.pop('prev_course', '') or '', r.pop('prev_course_raw', '') or ''
    pq, pqr = r.pop('prev_quota', '') or '', r.pop('prev_quota_raw', '') or ''
    up = st == 'upgraded' and bool(pir)
    r['prev_college'] = (pir if r.get('section') == 'dnb' else (pi or pir)) if up else ''
    r['prev_course'] = (pc or pcr) if up else ''
    r['prev_quota'] = (pq or pqr) if up else ''
    r['prev_round'] = prev_round if up else ''
    return r


def _filters(a, conds, params):
    for key, col in (('quota', 'r.quota'), ('category', 'r.allotted_category'), ('course', 'r.course'),
                     ('state', 'r.state'), ('college_type', 'r.college_type')):
        v = _s(a.get(key))
        if v:
            conds.append(f"{col} = ?"); params.append(v)
    q = _s(a.get('q'))
    if q:
        from pg_admin.routes.api import smart_name_clause
        f1, p1 = smart_name_clause("r.institute", q)
        f2, p2 = smart_name_clause("r.institute_raw", q)
        from db import get_db as _gdb
        _sc = _gdb()
        try:     # + rows printed differently from the clean name the website shows (2026-11-30)
            from pg_admin.data.clean_names import search_clause as _clean_search
            f3, p3 = _clean_search(_sc, "r.institute_raw", q)
        finally:
            _sc.close()
        conds.append(f"(({f1}) OR ({f2}){' OR (' + f3 + ')' if f3 else ''})"); params.extend(p1 + p2 + p3)


def api_results_rounds():
    if not _auth():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    _ensure()
    from pg_admin.authorities import get_authority, short_name
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT authority_code, academic_year, round, round_order, status, title, published_on, row_count, "
            "matched_rows, (pdf_data IS NOT NULL) AS has_pdf, uploaded_at, prev_status, prev_replaced_at, "
            "COALESCE(is_revised, 0) AS is_revised, COALESCE(notice, '') AS notice, "
            "COALESCE(notice_url, '') AS notice_url FROM pg_results_source "
            "WHERE COALESCE(is_hidden,0)=0 ORDER BY (authority_code<>'mcc'), authority_code, round_order, "
            "(round LIKE '%%(%%'), round").fetchall()   # main list before its side lists ('Round 2 (PwD)') on a tie
        try:     # DNB rows per list — the website's DNB page drops lists with none (2026-12-02)
            dnb = {(d['authority_code'], d['academic_year'], d['round']): int(d['n']) for d in conn.execute(
                "SELECT authority_code, academic_year, round, COUNT(*) AS n FROM pg_results "
                "WHERE COALESCE(section,'')='dnb' GROUP BY 1,2,3").fetchall()}
        except Exception:
            conn.rollback()
            dnb = None
        out = []
        for r in rows:
            r = dict(r)
            if dnb is not None:
                r['dnb_count'] = dnb.get((r['authority_code'], r['academic_year'], r['round']), 0)
            a = get_authority(r['authority_code'])
            r['authority_name'] = (a.get('name') if isinstance(a, dict) else (a[1] if a else '')) or r['authority_code']
            r['state'] = (a.get('state') if isinstance(a, dict) else (a[2] if a else '')) or ''
            r['uploaded_at'] = str(r['uploaded_at'])[:16] if r.get('uploaded_at') else ''
            r['short_name'] = short_name(r['authority_code'])
            r['revised'] = bool(r.pop('is_revised'))           # authority re-published a corrected list
            rep = r.pop('prev_replaced_at')
            r['replaced_at'] = str(rep)[:16] if rep else ''
            out.append(r)
        return jsonify({'ok': True, 'rounds': out})
    finally:
        conn.close()


def _ist(dt):
    from pg_admin.routes.events_admin import _ist_str
    return _ist_str(dt)


def _clean_notice(notice, url):
    """→ (notice, url, error). Plain text up to 200 chars; the link is our own path ('/news/…') or an https URL."""
    notice, url = ' '.join(_s(notice).split())[:200], _s(url)
    if url and not (url.startswith('/') or url.startswith('https://')):
        return notice, url, 'The link must start with / (our page) or https:// (official site).'
    if url and not notice:
        return notice, url, 'Write the notice text first (a link alone is not shown).'
    return notice, url[:500], ''


def _set_notice(conn, auth, year, rnd, notice, url, who):
    return len(conn.execute("UPDATE pg_results_source SET notice=?, notice_url=?, notice_by=?, notice_at=CURRENT_TIMESTAMP "
                            "WHERE authority_code=? AND academic_year=? AND round=? RETURNING id",
                            [notice, url, who, auth, year, rnd]).fetchall())


NBEMS_DIPLOMA_RE = r'(post[ _]*mbbs[ _]*(pg[ _]*)?dip|nbems|\(post mbbs diploma\))'


def api_results_reclassify():
    """POST /api/pg/results/reclassify (X-News-Key) {authority_code, round, year?, dry_run?, by}
    — file NBEMS seats a state list printed as a plain diploma ("Post MBBS Diploma", "POST MBBS PG DIP",
    "(NBEMS-DIPLOMA) …", "… (POST MBBS DIPLOMA)") as DNB, like MCC's DNB quota (founder 2026-11-27: hidden for now;
    a 2026 DNB cut-off + DNB hospital list come later). Only `section` changes; every other field stays.
    Returns the rows matched per course before / after."""
    from pg_admin.routes.api_news_ingest import _ok
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    d = request.get_json(silent=True) or {}
    auth, rnd, year = _s(d.get('authority_code')), _s(d.get('round')), _s(d.get('year')) or YEAR
    if not auth or not rnd:
        return jsonify({'ok': False, 'error': 'authority_code and round needed'}), 400
    conn = get_db()
    try:
        where = ("authority_code=? AND academic_year=? AND round=? AND COALESCE(section,'')='diploma' "
                 "AND course_raw ~* ?")
        params = [auth, year, rnd, NBEMS_DIPLOMA_RE]
        found = [dict(r) for r in conn.execute(
            f"SELECT course_raw, COUNT(*) AS n FROM pg_results WHERE {where} GROUP BY 1 ORDER BY 1", params).fetchall()]
        n = sum(int(r['n']) for r in found)
        if not d.get('dry_run') and n:
            conn.execute(f"UPDATE pg_results SET section='dnb' WHERE {where}", params)
            _recount_matched(conn)
            conn.execute("UPDATE pg_results_source SET notes = COALESCE(notes,'') || ? WHERE authority_code=? "
                         "AND academic_year=? AND round=?",
                         [f" [{_s(d.get('by')) or 'portal'}: {n} NBEMS post-MBBS diploma lines filed as DNB (hidden) — "
                          "founder 2026-11-27]", auth, year, rnd])
            conn.commit()
        return jsonify({'ok': True, 'dry_run': bool(d.get('dry_run')), 'lines': n, 'by_course': found})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_results_reclassify: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def api_results_notice():
    """POST /api/pg/results/notice (X-News-Key) {authority_code, round, year?, notice, notice_url, by}
    — set (or clear with notice '') the line the website shows on that result round."""
    from pg_admin.routes.api_news_ingest import _ok
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    d = request.get_json(silent=True) or {}
    auth, rnd, year = _s(d.get('authority_code')).lower(), _s(d.get('round')), _s(d.get('year')) or YEAR
    notice, url, err = _clean_notice(d.get('notice'), d.get('notice_url'))
    if err:
        return jsonify({'ok': False, 'error': err}), 400
    _ensure()
    conn = get_db()
    try:
        n = _set_notice(conn, auth, year, rnd, notice, url, (_s(d.get('by')) or 'portal (Mac)')[:60])
        if not n:
            conn.rollback()
            return jsonify({'ok': False, 'error': 'no such round'}), 404
        conn.commit()
        return jsonify({'ok': True, 'authority_code': auth, 'round': rnd, 'notice': notice, 'notice_url': url})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_results_notice: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def api_results_status():
    """POST /api/pg/results/status (X-News-Key) {authority_code, round, year?, status: provisional|final}
    — relabel a loaded round WITHOUT re-posting its rows (founder 2026-11-11: West Bengal / Goa / Odisha R1
    lists are the actual allotments, the authority never called them provisional). The old status is kept
    in prev_status, like a re-post that changes status."""
    from pg_admin.routes.api_news_ingest import _ok
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    d = request.get_json(silent=True) or {}
    auth, rnd, year = _s(d.get('authority_code')).lower(), _s(d.get('round')), _s(d.get('year')) or YEAR
    status = _s(d.get('status')).lower()
    if status not in ('provisional', 'final') or not auth or not rnd:
        return jsonify({'ok': False, 'error': 'authority_code, round and status (provisional|final) required'}), 400
    _ensure()
    conn = get_db()
    try:
        old = conn.execute("SELECT id, status FROM pg_results_source WHERE authority_code=? AND academic_year=? "
                           "AND round=?", [auth, year, rnd]).fetchone()
        if not old:
            return jsonify({'ok': False, 'error': 'no such round'}), 404
        if (old['status'] or '') != status:
            conn.execute("UPDATE pg_results_source SET prev_status=?, status=?, is_revised=0 WHERE id=?",
                         [old['status'] or '', status, old['id']])
            conn.commit()
        return jsonify({'ok': True, 'authority_code': auth, 'round': rnd, 'status': status,
                        'was': old['status'] or ''})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_results_status: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


@login_required
def result_rounds_admin():
    """/admin/pg/result-rounds — every loaded result round (what the website shows) + its notice line."""
    if not _require_admin():
        flash('Access denied', 'error')
        return redirect(url_for('dashboard'))
    _ensure()
    from pg_admin.authorities import short_name
    conn = get_db()
    try:
        rounds = []
        for r in conn.execute(
                "SELECT authority_code, academic_year, round, round_order, status, title, published_on, row_count, "
                "matched_rows, COALESCE(is_revised, 0) AS is_revised, COALESCE(is_hidden, 0) AS is_hidden, "
                "COALESCE(notice, '') AS notice, COALESCE(notice_url, '') AS notice_url, "
                "COALESCE(notice_by, '') AS notice_by, notice_at, uploaded_at FROM pg_results_source "
                "ORDER BY (authority_code<>'mcc'), authority_code, academic_year, round_order, "
                "(round LIKE '%%(%%'), round").fetchall():
            r = dict(r)
            r['short_name'] = short_name(r['authority_code'])
            r['notice_at'] = _ist(r['notice_at'])
            r['uploaded_at'] = _ist(r['uploaded_at'])
            rounds.append(r)
    finally:
        conn.close()
    return render_template('pg_admin/result_rounds.html', rounds=rounds, active_section='goocampus_in')


@login_required
def result_rounds_notice():
    u = _require_admin()
    if not u:
        flash('Access denied', 'error')
        return redirect(url_for('dashboard'))
    f = request.form
    notice, url, err = _clean_notice(f.get('notice'), f.get('notice_url'))
    if err:
        flash(err, 'error')
        return redirect(url_for('pg_result_rounds'))
    conn = get_db()
    try:
        n = _set_notice(conn, _s(f.get('authority_code')), _s(f.get('year')) or YEAR, _s(f.get('round')),
                        notice, url, u.get('name') or u.get('emp_code') or 'admin')
        conn.commit()
        flash(('Notice saved — the website shows it within about 5 minutes.' if notice else 'Notice removed.')
              if n else 'That round was not found.', 'success' if n else 'error')
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("result_rounds_notice: %s", e)
        flash('Could not save — please try again.', 'error')
    finally:
        conn.close()
    return redirect(url_for('pg_result_rounds'))


def api_results():
    """GET /api/pg/results?authority=mcc&round=Round 1&rank=&rank_from=&rank_to=&q=&course=&quota=&category=
    &state=&college_type=&page=&page_size=  (&rank_list=all: rank= also matches rows ranked on another list)
    Each row: rank_is_state_merit — false for MCC and for rows whose rank is another list's own rank
    (allotments.OTHER_LIST_RANKS, e.g. Tamil Nadu MQ / NRI)."""
    if not _auth():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    _ensure()
    a = request.args
    auth, year = _s(a.get('authority')) or 'mcc', _s(a.get('year')) or YEAR
    conn = get_db()
    try:
        rd = _pick_round(conn, auth, year, _s(a.get('round')))
        if not rd:
            return jsonify({'ok': True, 'round': None, 'rows': [], 'total_matched': 0})
        conds = ["r.authority_code=?", "r.academic_year=?", "r.round=?"] + _program(a)
        params = [auth, year, rd['round']]
        rank, rf, rt = _int(a.get('rank')), _int(a.get('rank_from')), _int(a.get('rank_to'))
        if rank:
            conds.append("r.rank = ?"); params.append(rank)
            # rank= is a doctor's STATE MERIT rank: skip rows ranked on another list (TN Management Quota / NRI
            # carry the MQ merit rank) unless rank_list=all (2026-11-05)
            if _s(a.get('rank_list')) != 'all':
                other = [q for c, q in OTHER_LIST_RANKS if c == auth]
                if other:
                    conds.append("COALESCE(trim(r.quota_raw),'') <> ALL(?)"); params.append(other)
        air = _int(a.get('air'))          # a doctor's NEET All-India rank (state lists also print a state rank)
        if air:
            conds.append("COALESCE(r.rank_ai, r.rank) = ?"); params.append(air)
        if rf:
            conds.append("r.rank >= ?"); params.append(rf)
        if rt:
            conds.append("r.rank <= ?"); params.append(rt)
        _filters(a, conds, params)
        where = " AND ".join(conds)
        page = max(1, _int(a.get('page')) or 1)
        size = min(500, max(1, _int(a.get('page_size')) or 100))
        total = conn.execute(f"SELECT COUNT(*) AS n FROM pg_results r WHERE {where}", params).fetchone()['n']
        rows = conn.execute(
            f"SELECT r.sno, r.rank, r.rank_ai, r.quota, r.quota_raw, r.institute, r.institute_raw, r.state, r.college_type, "
            f"r.course, r.course_raw, r.section, r.allotted_category, r.candidate_category, r.remarks, {SEAT_STATUS_COLS} "
            f"FROM pg_results r "
            f"WHERE {where} ORDER BY r.rank ASC NULLS LAST, r.sno LIMIT {size} OFFSET {(page - 1) * size}",
            params).fetchall()
        prev_round = _prev_round_name(conn, auth, year, rd)
        out = []
        for r in rows:
            r = dict(r)
            _seat_status(r, rd['round'], prev_round)
            r['college'] = _display_college(r)       # standard name, else as published (DNB: before the first comma)
            r['program'] = 'dnb' if r.get('section') == 'dnb' else 'mdms'
            r['course_name'] = r['course'] or r['course_raw']
            r['rank_is_state_merit'] = auth != 'mcc' and (auth, (r.get('quota_raw') or '').strip()) not in OTHER_LIST_RANKS
            if (auth, (r.get('quota_raw') or '').strip()) in OTHER_LIST_RANKS:   # rank from another list (2026-11-16)
                from pg_admin.allotments import other_list_label
                r['state_rank_label'] = other_list_label(auth, r)
            out.append(r)
        _clean_names(conn, out)
        return jsonify({'ok': True, 'authority': auth, 'round': rd, 'rows': out, 'total_matched': total,
                        'page': page, 'page_size': size, 'total_pages': (total + size - 1) // size})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_results: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


FACET_DIMS = (('quotas', 'quota', 'r.quota'), ('categories', 'category', 'r.allotted_category'),
              ('courses', 'course', 'r.course'), ('states', 'state', 'r.state'),
              ('college_types', 'college_type', 'r.college_type'))
FACET_LISTS = ('allotments', 'colleges', 'cutoffs', 'leftover')


def _facet_sel(a):
    """The doctor's current dropdown choices {dim: value} (only the ones set)."""
    return {d: _s(a.get(d)) for _, d, _c in FACET_DIMS if _s(a.get(d))}


def _facet_rows(rows, sel, field=None):
    """Standard faceting over row dicts: each dimension's counts apply every OTHER chosen filter, not its own
    (so a doctor can still switch within one dropdown). The chosen value is always listed (0 if nothing left)."""
    field = field or {}
    out = {}
    for key, d, _c in FACET_DIMS:
        f = field.get(d, d)
        cnt = Counter()
        for r in rows:
            if all(r.get(field.get(o, o)) == v for o, v in sel.items() if o != d):
                v = r.get(f)
                if v not in (None, ''):
                    cnt[v] += 1
        if sel.get(d) and sel[d] not in cnt:
            cnt[sel[d]] = 0
        out[key] = [[v, cnt[v]] for v in sorted(cnt)]
    return out


LEFTOVER_OK = ('mcc',)     # authorities whose per-seat 'seats left' list is reliable (Round 1 only)
# Next-round lists that hold ONLY seats added for that round, not the seats still open (founder 2026-11-30):
# Gujarat Round 2 = newly added seats, AP Phase-II = enhanced / newly sanctioned seats → never shown as "seats left".
NEXT_LIST_NOT_LEFTOVER = ('acpmec', 'ntruhs')


def _next_list_rows(conn, auth, year, rnd_no, dnb=False):
    """Seats left after Round N = the authority's OFFICIAL Round N+1 vacant seat list (founder 2026-11-30: "after
    Round 2 it is nothing but the Round 3 vacancy list") — the later-round list stored in the Seat Matrix
    (superseded=2, round_no=N+1, list_type 'vacancy'). Seats newly added for Round N+1 stay in, tagged added_seats.
    → (rows, seats, round_label) or None when there is no such list (or it is an added-seats-only list).
    dnb=True (2026 DNB Closing Ranks section, founder 2026-12-02): the DNB lines of that list ONLY, hospital and
    course exactly as the authority printed them (never matched to our college list)."""
    if auth in NEXT_LIST_NOT_LEFTOVER:
        return None
    from pg_admin.routes.api_seat_matrix import _NO_DNB
    from pg_admin.routes.api import HIDE_DNB
    no_dnb = _NO_DNB.replace('course_name', 'm.course_name').replace("COALESCE(section", "COALESCE(m.section")
    if dnb:
        sec_sql, inst_sql, sc_sql = f"AND NOT {no_dnb} ", "m.college_name", "m.course_name"
    else:
        sec_sql = f"AND {no_dnb} " if HIDE_DNB else ""
        inst_sql, sc_sql = "COALESCE(NULLIF(m.cutoff_institute,''), m.college_name)", "COALESCE(m.cutoff_course,'')"
    try:
        found = conn.execute(
            f"SELECT {inst_sql} AS i, {sc_sql} AS sc, "
            "m.course_name AS rc, regexp_replace(COALESCE(m.course_code,''), '[[:space:]]', '', 'g') AS cc, "
            "COALESCE(NULLIF(m.cutoff_quota,''), m.quota) AS q, "
            "COALESCE(NULLIF(m.cutoff_category,''), m.category) AS k, m.state, m.institute_type, "
            "SUM(m.seats) AS s, SUM(COALESCE(m.new_in_round,0)) AS n, MAX(s.round_label) AS lbl FROM pg_seat_matrix m "
            "JOIN pg_seat_matrix_source s ON s.counselling_body=m.counselling_body AND s.academic_year=m.academic_year "
            "WHERE COALESCE(s.superseded,0)=2 AND COALESCE(s.round_no,1)=? AND COALESCE(s.list_type,'')='vacancy' "
            "AND COALESCE(NULLIF(m.authority_code,''), s.authority_code)=? AND m.academic_year=? "
            "AND COALESCE(m.college_name,'')<>'' " + sec_sql +
            "GROUP BY 1,2,3,4,5,6,7,8", [rnd_no + 1, auth, year]).fetchall()
        # standard course name per printed course code, from the authority's lines that ARE linked to a cut-off
        # (a seat new this year has none: 'ASTH' → 'MD - Anaesthesiology', not MCC's 'M.D. Anaesthesiology (ASTH)')
        cmap = {}
        for r in conn.execute(
                "SELECT regexp_replace(course_code, '[[:space:]]', '', 'g') AS cc, cutoff_course AS sc, COUNT(*) AS n "
                "FROM pg_seat_matrix WHERE authority_code=? AND academic_year=? AND COALESCE(cutoff_course,'')<>'' "
                "AND COALESCE(course_code,'')<>'' GROUP BY 1,2 ORDER BY 3 DESC", [auth, year]).fetchall():
            cmap.setdefault(r['cc'], r['sc'])
        dmap = {}
        if dnb:     # DNB course as the closing-ranks tab names it: the authority's own results print the same text
            for r in conn.execute(  # without the code — '(NBEMS) GENERAL MEDICINE (DMED)' → 'DNB - General Medicine'
                    "SELECT course_raw AS cr, course AS c, COUNT(*) AS n FROM pg_results WHERE authority_code=? "
                    "AND academic_year=? AND COALESCE(section,'')='dnb' AND COALESCE(course,'')<>'' "
                    "AND COALESCE(course_raw,'')<>'' GROUP BY 1,2 ORDER BY 3 DESC", [auth, year]).fetchall():
                dmap.setdefault(NM.norm(r['cr']).replace(' ', ''), r['c'])   # spaces off: PDFs split words
    except Exception as e:
        conn.rollback()
        logging.warning("_next_list_rows: %s", e)
        return None

    def _dnb_course(rc):
        t = rc = rc or ''
        for _ in range(3):      # drop trailing codes one at a time: '… (ENT) (DENT)' → '… (ENT)' → '…'
            hit = dmap.get(NM.norm(t).replace(' ', ''))
            if hit:
                return hit
            t = re.sub(r'\s*\([^()]*\)\s*$', '', t)
        return rc
    total, new = sum(int(m['s'] or 0) for m in found), sum(int(m['n'] or 0) for m in found)
    if not total or new >= total:              # nothing, or a list of added seats only
        return None
    agg, label = {}, ''
    for m in found:
        course = _dnb_course(m['rc']) if dnb else (m['sc'] or cmap.get(m['cc']) or m['rc'] or '')
        k = (m['i'], course, _qn(m['q']), m['k'] or '')
        label = label or (m['lbl'] or '')
        a = agg.setdefault(k, {'institute': m['i'], 'course': course, 'quota': _qn(m['q']), 'category': m['k'] or '',
                               'state': (_canon_state(m['state']) if dnb else m['state']) or '', 'college_type': _college_type(m['institute_type']),
                               'seats': 0, 'allotted': None, 'left': 0, 'added_seats': 0, 'from_round': rnd_no + 1})
        a['seats'] += int(m['s'] or 0)
        a['left'] += int(m['s'] or 0)
        a['added_seats'] += int(m['n'] or 0)
    seats = defaultdict(int, {k: a['seats'] for k, a in agg.items()})
    return list(agg.values()), seats, label


def _leftover_rows(conn, auth, year, rd, dnb=False):
    """Every seat type with seats still left after this round (no filters) → (rows, seats, taken).
    Round 1: the authority's current full seat matrix minus every seat allotted so far.
    Round 2+ (2026-11-17): THAT round's own seat list (the vacancy list published for the round, stored as a
    later-round list: pg_seat_matrix_source superseded=2, round_no=N — it already holds the seats added for the
    round, new_in_round) minus the seats taken IN that round (fresh + upgraded; a doctor who kept the earlier seat
    takes nothing from the list). No seat list for that round yet → no rows (the response says seat_list=False)."""
    from pg_admin.routes.api_seat_matrix import _NO_DNB
    from pg_admin.routes.api import HIDE_DNB
    no_dnb = _NO_DNB.replace('course_name', 'm.course_name').replace("COALESCE(section", "COALESCE(m.section")
    rnd_no = int(rd.get('round_order') or 1)
    later = rnd_no >= 2
    seats, added = defaultdict(int), defaultdict(int)
    # Round 2+ hidden (founder 2026-11-26): a round also re-allots seats that are on no published list (non-joiners,
    # seats given up by upgrades) and quota/category spellings differ between lists, so "list − allotted" per seat
    # line was wrong (e.g. MCC R2 4,559, KEA R2 2,117). The seats still open after Round N are the authority's
    # official Round N+1 list (Seat Matrix); the totals estimate lives in the seat-matrix round summary.
    # Round 1 too, except where the seat-line match is near complete (2026-11-26 audit: MCC 99%; states 33–78% because
    # results print the candidate's category / another quota spelling than the matrix, e.g. Goa showed 29 "left" with
    # all 72 seats filled). Totals per round come from the seat-matrix round summary (counts, no matching).
    nxt = _next_list_rows(conn, auth, year, rnd_no, dnb)
    if nxt:                                   # the authority's official next-round vacant list (2026-11-30)
        return nxt[0], nxt[1], defaultdict(int)
    if dnb:                                   # DNB: only the official list, never a calculation (2026-12-02)
        return [], seats, defaultdict(int)
    if later or auth not in LEFTOVER_OK:
        return [], seats, defaultdict(int)
    meta = {}
    if later:
        src_cond = ("COALESCE(s.superseded,0)=2 AND COALESCE(s.round_no,1)=? AND "
                    "COALESCE(NULLIF(m.authority_code,''), s.authority_code)=? ")
        src_params = [rnd_no, auth]
        new_col = "SUM(COALESCE(m.new_in_round,0))"
    else:
        src_cond, src_params, new_col = "COALESCE(s.superseded,0)=0 AND m.authority_code=? ", [auth], "0"
    try:
        found = conn.execute(
            "SELECT m.cutoff_institute AS i, m.cutoff_course AS c, m.cutoff_quota AS q, m.cutoff_category AS k, "
            f"m.state, m.institute_type, SUM(m.seats) AS s, {new_col} AS n FROM pg_seat_matrix m "
            "JOIN pg_seat_matrix_source s ON s.counselling_body=m.counselling_body AND s.academic_year=m.academic_year "
            "WHERE " + src_cond + "AND m.academic_year=? AND COALESCE(m.cutoff_institute,'')<>'' " +
            (f"AND {no_dnb} " if HIDE_DNB else "") + "GROUP BY 1,2,3,4,5,6", src_params + [year]).fetchall()
    except Exception as e:                    # round columns missing on an old DB → no later-round list
        conn.rollback()
        logging.warning("_leftover_rows: %s", e)
        found = []
    for m in found:
        k = (m['i'], m['c'], _qn(m['q']), m['k'])
        seats[k] += int(m['s'] or 0)
        added[k] += int(m['n'] or 0)
        meta[k] = (m['state'] or '', _college_type(m['institute_type']))
    taken = defaultdict(int)
    # round 1: seats taken in this round and every earlier one; later rounds: only seats taken IN the round
    rq = ("s.round_order=? AND " + NOT_RETAINED) if later else "s.round_order<=?"
    for r in conn.execute(
            "SELECT r.institute, r.course, r.quota, r.allotted_category, COUNT(*) AS n FROM pg_results r "
            "JOIN pg_results_source s ON s.authority_code=r.authority_code AND s.academic_year=r.academic_year "
            f"AND s.round=r.round WHERE r.authority_code=? AND r.academic_year=? AND {rq} "
            "AND COALESCE(r.institute,'')<>'' GROUP BY 1,2,3,4",
            [auth, year, rnd_no]).fetchall():
        taken[(r['institute'], r['course'], _qn(r['quota']), r['allotted_category'])] += int(r['n'])
    rows = []
    for k, s in seats.items():
        left = s - taken.get(k, 0)
        if left <= 0:
            continue
        st, ct = meta[k]
        row = {'institute': k[0], 'course': k[1], 'quota': k[2], 'category': k[3], 'state': st,
               'college_type': ct, 'seats': s, 'allotted': taken.get(k, 0), 'left': left}
        if later:
            row['added_seats'] = added.get(k, 0)      # seats newly added for this round (part of `seats`)
        rows.append(row)
    return rows, seats, taken


def _allot_conds(a, auth, year, rnd):
    """WHERE pieces of the allotments list (/api/pg/results) WITHOUT the dropdown dimensions: round, program,
    q, rank (+ rank_list rule), air, rank_from / rank_to."""
    conds = ["r.authority_code=?", "r.academic_year=?", "r.round=?"] + _program(a)
    params = [auth, year, rnd]
    rank, rf, rt, air = _int(a.get('rank')), _int(a.get('rank_from')), _int(a.get('rank_to')), _int(a.get('air'))
    if rank:
        conds.append("r.rank = ?"); params.append(rank)
        if _s(a.get('rank_list')) != 'all':
            other = [q for c, q in OTHER_LIST_RANKS if c == auth]
            if other:
                conds.append("COALESCE(trim(r.quota_raw),'') <> ALL(?)"); params.append(other)
    if air:
        conds.append("COALESCE(r.rank_ai, r.rank) = ?"); params.append(air)
    if rf:
        conds.append("r.rank >= ?"); params.append(rf)
    if rt:
        conds.append("r.rank <= ?"); params.append(rt)
    _filters({'q': a.get('q')}, conds, params)
    return conds, params


def api_results_facets():
    """GET /api/pg/results/facets?authority=&round=  → dropdown values with counts for one round.
    Interrelated dropdowns (2026-11-13): pass the doctor's current choices and the list being viewed —
      &list=allotments (default) | colleges | cutoffs | leftover
      &q= &course= &quota= &category= &state= &college_type=
      allotments: &rank= &air= &rank_from= &rank_to= (same meaning as /api/pg/results)
      cutoffs:    &trend= &compare_group=compared|new &rank= (open at that rank) &program=dnb
    Each dimension's counts apply every OTHER choice, not its own (standard faceting). Counts are in the list's
    units: allotment rows / colleges / seat types (cutoffs, leftover). Same shape as before: quotas, categories,
    courses, states, college_types as [value, count]; totals (round-wide, unchanged) + matched (all choices
    applied) + list. With no list and no choices the answer is exactly the old one."""
    if not _auth():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    _ensure()
    a = request.args
    auth, year = _s(a.get('authority')) or 'mcc', _s(a.get('year')) or YEAR
    lst = _s(a.get('list')).lower()
    lst = lst if lst in FACET_LISTS else 'allotments'
    sel = _facet_sel(a)
    conn = get_db()
    try:
        rd = _pick_round(conn, auth, year, _s(a.get('round')))
        if not rd:
            return jsonify({'ok': True, 'round': None})
        base = " AND ".join(["r.authority_code=?", "r.academic_year=?", "r.round=?"] + _program(a))
        p = [auth, year, rd['round']]
        out = {'ok': True, 'round': rd, 'list': lst}
        if lst in ('allotments', 'colleges'):
            conds, params = _allot_conds(a, auth, year, rd['round'])
            what = ("COUNT(DISTINCT CASE WHEN r.section='dnb' THEN r.institute_raw "
                    "ELSE COALESCE(NULLIF(r.institute,''), r.institute_raw) END)") if lst == 'colleges' else "COUNT(*)"
            for key, d, col in FACET_DIMS:
                c2, p2 = list(conds), list(params)
                for _k, o, ocol in FACET_DIMS:
                    if o != d and sel.get(o):
                        c2.append(f"{ocol} = ?"); p2.append(sel[o])
                cnt = {x['v']: x['n'] for x in conn.execute(
                    f"SELECT {col} AS v, {what} AS n FROM pg_results r WHERE {' AND '.join(c2)} "
                    f"AND COALESCE({col},'')<>'' GROUP BY {col}", p2).fetchall()}
                if sel.get(d) and sel[d] not in cnt:
                    cnt[sel[d]] = 0
                out[key] = [[v, cnt[v]] for v in sorted(cnt)]
            c2, p2 = list(conds), list(params)
            for _k, o, ocol in FACET_DIMS:
                if sel.get(o):
                    c2.append(f"{ocol} = ?"); p2.append(sel[o])
            out['matched'] = conn.execute(f"SELECT {what} AS n FROM pg_results r WHERE {' AND '.join(c2)}",
                                          p2).fetchone()['n']
        elif lst == 'cutoffs':
            dnb = _s(a.get('program')).lower() == 'dnb'
            a2 = {'q': a.get('q'), 'program': a.get('program')}
            rows = _dnb_closing_rows(conn, auth, year, rd, a2) if dnb else _closing_rows(conn, auth, year, rd, a2)
            trend, rank, grp = _s(a.get('trend')), _int(a.get('rank')), _s(a.get('compare_group'))
            rows = [r for r in rows if (not trend or r['trend'] == trend) and (not rank or r['closing'] >= rank)
                    and (not grp or r['compare_group'] == grp)]
            out.update(_facet_rows(rows, sel))
            out['matched'] = sum(1 for r in rows if all(r.get(d) == v for d, v in sel.items()))
        else:                                                   # leftover
            rows, _seats, _taken = _leftover_rows(conn, auth, year, rd, _s(a.get('program')).lower() == 'dnb')
            q = NM.norm(_s(a.get('q')))
            if q:
                rows = [r for r in rows if all(w in NM.norm(r['institute']) for w in q.split())]
            out.update(_facet_rows(rows, sel))
            out['matched'] = sum(1 for r in rows if all(r.get(d) == v for d, v in sel.items()))
        t = conn.execute(f"SELECT COUNT(*) AS n, MIN(rank) AS lo, MAX(rank) AS hi, COUNT(DISTINCT institute_raw) AS c, "
                         f"MIN(r.rank_ai) AS lo_ai, MAX(r.rank_ai) AS hi_ai, "
                         f"SUM(CASE WHEN r.rank_ai IS NOT NULL AND r.rank <> r.rank_ai THEN 1 ELSE 0 END) AS st, "
                         f"SUM(CASE WHEN r.round_status='retained' THEN 1 ELSE 0 END) AS kept, "
                         f"SUM(CASE WHEN r.round_status='upgraded' THEN 1 ELSE 0 END) AS up, "
                         f"SUM(CASE WHEN r.round_status='fresh' THEN 1 ELSE 0 END) AS fr "
                         f"FROM pg_results r WHERE {base}", p).fetchone()
        out['totals'] = {'allotted': t['n'], 'first_rank': t['lo'], 'last_rank': t['hi'], 'colleges': t['c'],
                         # Round 2+: of `allotted`, how many kept the earlier seat / moved / got a first seat
                         'retained': int(t['kept'] or 0), 'upgraded': int(t['up'] or 0), 'fresh': int(t['fr'] or 0),
                         # both-ranks rule (website 2026-11-24): first/last_rank are the list's own rank — the STATE
                         # merit rank for RJ/TN etc. — so the All-India figures + which basis rank is ride alongside
                         'first_rank_ai': t['lo_ai'], 'last_rank_ai': t['hi_ai'],
                         'rank_basis': 'state' if int(t['st'] or 0) else 'air'}
        return jsonify(out)
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_results_facets: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def api_results_rank():
    """GET /api/pg/results/rank?rank=1234 (or ?me=1 with X-PG-User-Token) → every allotment for that rank,
    all authorities and rounds (newest round first)."""
    if not _auth():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    _ensure()
    conn = get_db()
    try:
        rank = _int(request.args.get('rank'))
        if not rank and _s(request.args.get('me')) in ('1', 'true'):
            from pg_admin.routes.api import _resolve_pg_user
            uid = _resolve_pg_user(conn)
            if uid:
                u = conn.execute("SELECT neet_pg_rank FROM pg_users WHERE id=?", [uid]).fetchone()
                rank = u['neet_pg_rank'] if u else None
        if not rank:
            return jsonify({'ok': True, 'rank': None, 'allotments': []})
        rows = conn.execute(
            "SELECT r.authority_code, r.round, s.round_order, s.status, s.published_on, r.section, r.quota, r.institute, "
            "r.institute_raw, r.state, r.college_type, r.course, r.course_raw, r.allotted_category, "
            "r.candidate_category, r.remarks, r.academic_year, " + SEAT_STATUS_COLS + " FROM pg_results r "
            "JOIN pg_results_source s ON s.authority_code=r.authority_code "
            "AND s.academic_year=r.academic_year AND s.round=r.round WHERE COALESCE(r.rank_ai, r.rank)=? "
            "AND COALESCE(s.is_hidden,0)=0 "
            "ORDER BY s.round_order DESC", [rank]).fetchall()
        out = []
        for r in rows:
            r = dict(r)
            _seat_status(r, r['round'], _prev_round_name(conn, r['authority_code'], r['academic_year'],
                                                          {'round': r['round'], 'round_order': r['round_order']}))
            r['college'] = _display_college(r)
            r['course_name'] = r['course'] or r['course_raw']
            r['program'] = 'dnb' if r.get('section') == 'dnb' else 'mdms'
            out.append(r)
        _clean_names(conn, out)
        return jsonify({'ok': True, 'rank': rank, 'allotments': out,
                        'note': 'Matched on the NEET-PG All-India rank (state lists also print a state merit rank).'})
    finally:
        conn.close()


def api_results_colleges():
    """GET /api/pg/results/colleges?authority=&round=&program=dnb|mdms&q=&state=&course=&quota=&category=&page=
    → the colleges / hospitals with allotments in this round: {college, state, college_type, allotted, courses[],
    opening, closing}, most seats first."""
    if not _auth():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    _ensure()
    a = request.args
    auth, year = _s(a.get('authority')) or 'mcc', _s(a.get('year')) or YEAR
    conn = get_db()
    try:
        rd = _pick_round(conn, auth, year, _s(a.get('round')))
        if not rd:
            return jsonify({'ok': True, 'round': None, 'rows': []})
        # seats taken IN this round (a Round 2 doctor who kept the Round 1 seat is not a Round 2 allotment here)
        conds = ["r.authority_code=?", "r.academic_year=?", "r.round=?", NOT_RETAINED] + _program(a)
        params = [auth, year, rd['round']]
        _filters(a, conds, params)
        g = {}
        for r in conn.execute(
                f"SELECT r.institute, r.institute_raw, r.section, MAX(r.state) AS state, MAX(r.college_type) AS ct, "
                f"r.course, COALESCE(NULLIF(r.course,''), r.course_raw) AS cname, COUNT(*) AS n, MIN(r.rank) AS lo, "
                f"MAX(r.rank) AS hi FROM pg_results r WHERE {' AND '.join(conds)} "
                f"GROUP BY r.institute, r.institute_raw, r.section, r.course, r.course_raw", params).fetchall():
            name = _display_college(dict(r))
            c = g.setdefault(name, {'college': name, 'state': '', 'college_type': '', 'allotted': 0, 'courses': set(),
                                    'opening': r['lo'], 'closing': r['hi']})
            c['state'] = c['state'] or r['state'] or ''
            c['college_type'] = c['college_type'] or r['ct'] or ''
            c['allotted'] += int(r['n'] or 0)
            c['courses'].add(r['cname'])
            c['opening'] = min(c['opening'], r['lo']) if r['lo'] is not None else c['opening']
            c['closing'] = max(c['closing'], r['hi']) if r['hi'] is not None else c['closing']
        rows = list(g.values())
        for c in rows:
            c['courses'] = sorted(c['courses'])
        if _s(a.get('program')).lower() != 'dnb':
            _clean_names(conn, rows, field='college')
        if _s(a.get('sort')) in ('institute', 'college'):     # A–Z on the clean name (2026-11-30)
            rows.sort(key=lambda c: ((c.get('college_clean') or c['college']).lower(),))
        else:
            rows.sort(key=lambda c: (-c['allotted'], (c.get('college_clean') or c['college']).lower()))
        page = max(1, _int(a.get('page')) or 1)
        size = min(500, max(1, _int(a.get('page_size')) or 100))
        total = len(rows)
        return jsonify({'ok': True, 'authority': auth, 'round': rd,
                        'program': 'dnb' if _s(a.get('program')).lower() == 'dnb' else 'mdms',
                        'rows': rows[(page - 1) * size: page * size], 'total_matched': total, 'page': page,
                        'page_size': size, 'total_pages': (total + size - 1) // size})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_results_colleges: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def _was_in_note(auths):
    """'In 2025: Tamil Nadu state counselling' / 'In 2025: MCC (All India)' for a college new to this authority."""
    names = sorted(a for a in auths if a)
    if not names:
        return 'New to this counselling in 2026'
    return 'In 2025: ' + ', '.join(a if a.startswith('MCC') else f'{a} state counselling' for a in names)


# Every authority is compared on the ALL-INDIA rank (founder 2026-11-01): 2026 = rank_ai (else rank, which is
# the AIR for MCC); 2025 = the cut-offs' All-India columns (pg_cutoffs *_ai — Tamil Nadu's state ranks converted
# through its 2025-26 rank lists, see pg_admin/data/rank_bridge.py). The state ranks travel alongside
# (opening_state / closing_state / closing_2025_state) so the site shows AIR first and the state rank under it.
STATE_RANK_CUTOFFS = set()         # (was {'dmer_tn'} before TN's 2025 ranks could be converted)


def _cmp_rank(auth):
    return "r.rank" if auth in STATE_RANK_CUTOFFS else "COALESCE(r.rank_ai, r.rank)"


def _closing_rows(conn, auth, year, rd, a):
    """2026 opening/closing per college × course × quota × category for this round, joined to the 2025
    closing rank of the same round."""
    rk = _cmp_rank(auth)
    conds = ["r.authority_code=?", "r.academic_year=?", "r.round=?", "COALESCE(r.course,'')<>''",
             f"{rk} IS NOT NULL", NOT_RETAINED] + _hide_dnb()     # closing = seats allotted IN this round
    params = [auth, year, rd['round']]
    _filters(a, conds, params)
    # a college without a standard name only counts when the team CONFIRMED it is not in our list (a genuinely
    # new college); names still waiting in the review queue stay out until they are matched
    confirmed_new = {r['raw_key'] for r in conn.execute(
        "SELECT raw_key FROM pg_name_memory WHERE kind='college' AND status='unmatched' AND how='confirmed'").fetchall()}
    rows = []
    for r in conn.execute(
            f"SELECT r.institute, r.institute_raw, r.course, r.quota, r.allotted_category AS category, MAX(r.state) AS state, "
            f"MAX(r.college_type) AS college_type, COUNT(*) AS allotted, MIN({rk}) AS opening, "
            f"MAX({rk}) AS closing, "
            # the state merit rank alongside (state lists carry both; MCC's rank IS the AIR → none)
            f"MIN(CASE WHEN r.rank_ai IS NOT NULL THEN r.rank END) AS opening_state, "
            f"MAX(CASE WHEN r.rank_ai IS NOT NULL THEN r.rank END) AS closing_state "
            f"FROM pg_results r WHERE {' AND '.join(conds)} "
            f"GROUP BY r.institute, r.institute_raw, r.course, r.quota, r.allotted_category", params).fetchall():
        r = dict(r)
        if not r['institute']:
            if NM.norm(r['institute_raw']) not in confirmed_new:
                continue
            r['institute'], r['unlisted'] = r['institute_raw'].split(',')[0].strip(), True
        rows.append(r)
    merged = {}
    for r in rows:   # one line per standard college (several MCC spellings can map to one college)
        k = (r['institute'], r['course'], r['quota'], r['category'])
        if k in merged:
            m = merged[k]
            m['allotted'] += r['allotted']; m['opening'] = min(m['opening'], r['opening'])
            m['closing'] = max(m['closing'], r['closing'])
            for f2, fn in (('opening_state', min), ('closing_state', max)):
                if r.get(f2) is not None:
                    m[f2] = fn(m[f2], r[f2]) if m.get(f2) is not None else r[f2]
        else:
            merged[k] = r
    rows = list(merged.values())
    col = ROUND_COL.get(int(rd.get('round_order') or 1), 'closing_rank')
    rnd_no = int(rd.get('round_order') or 1)
    # all of last year's cut-off lines for this authority, to say WHY a seat type has no direct comparison
    # and to give the nearest 2025 reference (founder 2026-10-24: keep new colleges apart from the comparison)
    prev, later, by_icq, inst, ic, icq = {}, {}, defaultdict(list), set(), set(), set()
    cats_2025 = set()                 # every category this authority's 2025 cut-offs carry at all
    # every college in ANY authority's 2025 cut-offs — only a college missing from all of them is "new in 2026"
    # + where each one was counselled, for the "New in 2026" note (founder 2026-10-27: a college with no 2025
    # result HERE goes to the New tab even if another authority had it — the note says where it was)
    here = cutoff_authority(auth)
    auths_2025 = defaultdict(set)
    cn = _college_key_fn(conn)        # 2025 + 2026 spellings of ONE College Database college compare as one (2026-11-27)
    for c in conn.execute("SELECT DISTINCT institute, authority FROM pg_cutoffs "
                          "WHERE year=2025 AND COALESCE(institute,'')<>''").fetchall():
        auths_2025[cn(c['institute'])].add(c['authority'] or '')
    known_2025 = set(auths_2025)
    from pg_admin.data import rank_bridge as _RB
    _RB.ensure_cols(conn)
    prev_state = {}                   # 2025 state rank of the same seat type (state-rank cut-offs only)
    fee_icq, fee_iq = defaultdict(set), defaultdict(set)   # 2025 fees per college+course+quota / college+quota
    for c0 in conn.execute(
            "SELECT institute, course, quota, category, r1, r2, r3, r4, stray, closing_rank, fee, "
            f"{_RB.SELECT_AI} FROM pg_cutoffs WHERE authority=? AND year=2025", [cutoff_authority(auth)]).fetchall():
        c0 = dict(c0)
        q = _qn(c0['quota'])
        k = (cn(c0['institute']), c0['course'], q, c0['category'])
        if c0.get('rank_basis') == 'state' and c0.get(col) is not None:
            if k not in prev_state or c0[col] > prev_state[k]:
                prev_state[k] = c0[col]
        # compare on the All-India value: the *_ai columns once filled (state ranks converted, NULL if not)
        c = {kk: (c0.get(_RB.AI_COL[kk]) if c0.get('rank_basis') in ('air', 'state') else c0.get(kk))
             if kk in _RB.AI_COL else c0.get(kk) for kk in c0}
        inst.add(k[0]); ic.add(k[:2]); icq.add(k[:3]); cats_2025.add(c['category'])
        if c['fee'] is not None:
            fee_icq[k[:3]].add(float(c['fee'])); fee_iq[(k[0], k[2])].add(float(c['fee']))
        v = c[col]
        if v is not None:
            if k not in prev or v > (prev[k][0] or 0):
                prev[k] = (v, c['fee'])
            by_icq[k[:3]].append((c['category'], v))
        else:
            # filled only in a later round in 2025 → the first later round that has a closing rank
            for n, rc in ((2, 'r2'), (3, 'r3'), (4, 'r4'), (5, 'stray')):
                if n > rnd_no and c[rc] is not None:
                    later.setdefault(k, (c[rc], 'Stray' if rc == 'stray' else f'Round {n}', c['fee']))
                    break
    out = []
    for r in rows:
        r.pop('institute_raw', None)
        unlisted = r.pop('unlisted', False)
        k = (cn(r['institute']), r['course'], r['quota'], r['category'])
        p = prev.get(k)
        r['closing_2025'] = r['closing_2025_round'] = r['change'] = r['change_pct'] = None
        r['closing_2025_state'] = prev_state.get(k)    # the 2025 state rank as published (state-rank cut-offs)
        r['fee_2025'] = float(p[1]) if p and p[1] is not None else None
        r['filled_earlier'] = False
        if p and p[0]:
            # same seat type, same round last year — the true like-for-like comparison
            r['closing_2025'], r['closing_2025_round'], r['compare'] = p[0], rd['round'], 'direct'
        elif k in later:
            # last year this seat type was first filled in a later round → show THAT closing, with its round
            # (founder 2026-10-24: "show the rank with a bracket saying Round 2 / Round 3 / mop-up")
            v, rn, fee = later[k]
            r['closing_2025'], r['closing_2025_round'], r['compare'] = v, rn, 'later_round'
            r['fee_2025'] = float(fee) if fee is not None else r['fee_2025']
            r['filled_earlier'] = True        # 2025: needed a later round · 2026: gone in this round
        elif not inst:
            # founder 2026-12-10 ("some authorities not showing any results"): we hold NO 2025 cut-offs for this
            # authority at all (Assam, J&K, Manipur, Arunachal) — list its 2026 closing ranks in the main table,
            # marked "2025 not on record", instead of moving every seat to the New in 2026 tab
            r['compare'] = 'no_2025_data'
        elif unlisted or k[0] not in known_2025:
            r['compare'] = 'new_college'      # in no authority's 2025 cut-offs — a genuinely new college
            r['new_note'] = 'New college'
        elif k[0] not in inst:
            r['compare'] = 'new_to_authority'  # existed in 2025 (another authority, e.g. state quota) but not here
            r['new_note'] = _was_in_note(auths_2025[k[0]] - {here})
        elif k[:2] not in ic:
            r['compare'] = 'new_course'       # course new at this college
        elif k[:3] not in icq:
            r['compare'] = 'new_quota'        # quota not offered for this course in 2025
        elif r['category'] not in cats_2025:
            # last year's data for this authority has NO row in this category at all (e.g. Tamil Nadu 2025 has
            # no PwD lines) — we can't say there was no seat, only that 2025 figures aren't on record (2026-11-01)
            r['compare'] = 'no_2025_data'
        else:
            r['compare'] = 'no_2025_seat'     # 2025 had this course + quota, but no seat in this category
        if r['closing_2025']:
            r['change'] = r['closing'] - r['closing_2025']           # + = closed at a higher rank (easier)
            r['change_pct'] = round(100.0 * r['change'] / r['closing_2025'], 1)
            r['trend'] = 'easier' if r['change'] > 0 else 'tougher' if r['change'] < 0 else 'same'
        elif r['compare'] in ('new_college', 'new_to_authority'):
            r['trend'] = 'new'
        else:
            r['trend'] = r['compare']         # no_2025_seat | no_2025_data | new_course | new_quota
        # New tab = a college with no 2025 result at THIS authority (new college, or counselled elsewhere in 2025 —
        # see new_note); an old college's new course / quota stays in the table (founder 2026-10-27, option B)
        r['compare_group'] = 'new' if r['compare'] in ('new_college', 'new_to_authority') else 'compared'
        r.setdefault('new_note', None)
        out.append(r)
    # the fee to show next to an allotment: verified 2026-27 fee, else the 2025 fee (fee_2025 unchanged)
    from pg_admin.data import fees as _FEES
    # founder 2026-12-10 ("where no fee, put the 2025 fee if available"): a seat type with no 2025 line of its own
    # (category / quota / course new this year) takes the 2025 fee of the same college + course + quota, else of
    # the same college + quota — only when that 2025 fee is one single figure (never a guess between two)
    for r in out:
        fee = r.get('fee_2025')
        if fee is None:
            k = (cn(r['institute']), r['course'], r['quota'])
            for s in (fee_icq.get(k), fee_iq.get((k[0], k[2]))):
                if s and len(s) == 1:
                    fee = next(iter(s))
                    break
        r['fee'] = fee
        r['fee_year'] = 2025 if fee is not None else None
    _FEES.attach(conn, out, authority=cutoff_authority(auth), siblings=True)
    _clean_names(conn, out)
    return out


def _college_key_fn(conn):
    """name → one key per College Database college (its master id), so every spelling of a college — 2025 cut-off,
    2026 result, former name — compares as the same college. Names with no College Database link keep their own name."""
    k2m = {}
    try:
        for r in conn.execute("SELECT a.alias_key, a.master_id FROM pg_college_alias a JOIN pg_college_master m "
                              "ON m.id = a.master_id WHERE COALESCE(a.is_active,1)=1 AND m.kind = 'medical' "
                              "AND COALESCE(a.alias_key,'')<>'' ORDER BY a.master_id").fetchall():
            k2m.setdefault(r['alias_key'], r['master_id'])
        for r in conn.execute("SELECT id, college_name FROM pg_college_master WHERE kind='medical' ORDER BY id").fetchall():
            k2m.setdefault(re.sub(r'[^a-z0-9]+', ' ', (r['college_name'] or '').lower()).strip(), r['id'])
    except Exception:
        try: conn.rollback()
        except Exception: pass

    def key(name):
        mid = k2m.get(re.sub(r'[^a-z0-9]+', ' ', (name or '').lower()).strip())
        return ('college', mid) if mid else name
    return key


_DNB_STATE = {'at': 0.0, 'auth': None, 'exact': {}, 'first': {}, 'pats': []}
_STATE_ALIAS = {'new delhi': 'Delhi', 'delhi nct': 'Delhi', 'orissa': 'Odisha', 'pondicherry': 'Puducherry',
                'bangalore': 'Karnataka', 'bengaluru': 'Karnataka', 'mumbai': 'Maharashtra', 'kolkata': 'West Bengal',
                'chennai': 'Tamil Nadu', 'hyderabad': 'Telangana', 'srinagar': 'Jammu and Kashmir',
                'gurugram': 'Haryana', 'gurgaon': 'Haryana', 'noida': 'Uttar Pradesh'}


def _canon_state(s):
    s = ' '.join((s or '').split())
    return 'Jammu and Kashmir' if s.lower() in ('jammu and kashmir', 'jammu & kashmir') else s


def _dnb_state_of(conn, auth, names):
    """{hospital text as published: state}. DNB results carry no state (hospitals are never matched to our college
    list), so (founder 2026-11-11, state filter on DNB closing ranks): a state authority -> its own state; MCC -> the
    same hospital in MCC's DNB seat matrix (exact text, else a first-segment match unique to one state), else the
    last state named in the address (agrees with the seat matrix on 99% of hospitals)."""
    import re as _re
    from pg_admin.authorities import get_authority
    au = get_authority(auth) or {}
    if au.get('kind') == 'state' and au.get('state'):
        return {n: _canon_state(au['state']) for n in names}
    norm = lambda t: _re.sub(r'[^a-z0-9]+', ' ', (t or '').lower()).strip()
    c = _DNB_STATE
    if c['auth'] != auth or time.time() - c['at'] > 3600:
        exact, first, states = {}, defaultdict(set), set()
        for r in conn.execute("SELECT DISTINCT college_name, state FROM pg_seat_matrix WHERE authority_code=? "
                              "AND COALESCE(section,'')='dnb' AND COALESCE(state,'')<>''", [auth]).fetchall():
            st = _canon_state(r['state'])
            exact.setdefault(norm(r['college_name']), st)
            first[norm((r['college_name'] or '').split(',')[0])].add(st)
        for r in conn.execute("SELECT DISTINCT state FROM pg_seat_matrix WHERE COALESCE(state,'')<>''").fetchall():
            states.add(_canon_state(r['state']))
        pats = [(norm(x), x) for x in states] + [(k, v) for k, v in _STATE_ALIAS.items()]
        c.update(at=time.time(), auth=auth, exact=exact,
                 first={k: next(iter(v)) for k, v in first.items() if len(v) == 1}, pats=pats)
    out = {}
    for n in names:
        k = norm(n)
        st = c['exact'].get(k) or c['first'].get(norm((n or '').split(',')[0]))
        if not st:
            t, pos = ' ' + k + ' ', -1
            for p, name in c['pats']:
                i = t.rfind(' ' + p + ' ')
                if i > pos:
                    pos, st = i, name
        out[n] = st or ''
    return out


def _dnb_closing_rows(conn, auth, year, rd, a):
    """DNB 2026 opening/closing per hospital × course × quota × category for this round — information only, no
    2025 comparison (we hold no 2025 DNB cut-offs). Hospitals stay as published (never matched to our college list);
    rank = AIR. Never used by the predictor / lists / rankings. (founder 2026-11-11)"""
    conds = ["r.authority_code=?", "r.academic_year=?", "r.round=?", "COALESCE(r.section,'')='dnb'", NOT_RETAINED,
             "COALESCE(r.rank_ai, r.rank) IS NOT NULL"]
    params = [auth, year, rd['round']]
    a2 = {k: v for k, v in a.items() if k not in ('course', 'state')}    # state is derived below
    _filters(a2, conds, params)
    course = _s(a.get('course'))
    if course:
        conds.append("COALESCE(NULLIF(r.course,''), r.course_raw) = ?"); params.append(course)
    out = []
    for r in conn.execute(
            "SELECT r.institute_raw AS institute, COALESCE(NULLIF(r.course,''), r.course_raw) AS course, r.quota, "
            "r.allotted_category AS category, MAX(r.state) AS state, MAX(r.college_type) AS college_type, "
            "COUNT(*) AS allotted, MIN(COALESCE(r.rank_ai, r.rank)) AS opening, MAX(COALESCE(r.rank_ai, r.rank)) AS closing, "
            "MIN(CASE WHEN r.rank_ai IS NOT NULL THEN r.rank END) AS opening_state, "
            "MAX(CASE WHEN r.rank_ai IS NOT NULL THEN r.rank END) AS closing_state "
            f"FROM pg_results r WHERE {' AND '.join(conds)} "
            "GROUP BY r.institute_raw, COALESCE(NULLIF(r.course,''), r.course_raw), r.quota, r.allotted_category",
            params).fetchall():
        r = dict(r)
        r.update(closing_2025=None, closing_2025_round=None, closing_2025_state=None, change=None, change_pct=None,
                 fee_2025=None, filled_earlier=False, compare='no_2025_data', trend='no_2025_data',
                 compare_group='compared', new_note=None, program='dnb')
        out.append(r)
    st = _dnb_state_of(conn, auth, {r['institute'] for r in out})
    for r in out:
        r['state'] = r['state'] or st.get(r['institute'], '')
    want = _canon_state(_s(a.get('state')))
    return [r for r in out if r['state'] == want] if want else out


def api_results_cutoffs():
    """GET /api/pg/results/cutoffs?authority=&round=&q=&course=&quota=&category=&state=&college_type=
    &trend=tougher|easier|same|new&rank=<open at your rank>&sort=closing (default, lowest first)|change|change_pct|institute&page=
    &compare_group=compared|new  (new = a college with no 2025 result at THIS authority — compare 'new_college'
    (in no authority's 2025 cut-offs) or 'new_to_authority' (counselled elsewhere in 2025); each has new_note,
    e.g. 'New college' / 'In 2025: Tamil Nadu state counselling'. Everything else is compared: closing_2025 is last year's closing in the SAME round, or — when that seat type was first filled in
    a later round — that later closing with closing_2025_round 'Round 2' / 'Round 3' / 'Stray' and filled_earlier;
    trend 'no_2025_seat' = 2025 had the course + quota but no seat in this category; 'no_2025_data' = this
    authority's 2025 cut-offs carry no row in this category at all (e.g. Tamil Nadu PwD), so no comparison exists; 'new_course' / 'new_quota' =
    an existing college's course / quota not offered in 2025)
    &compare=direct|later_round|no_2025_seat|new_course|new_quota|new_to_authority|new_college. Has group_counts.
    &program=dnb → DNB closing ranks per hospital (as published) × course × quota × category, no 2025 columns
    (compared_with null, trend 'no_2025_data') — information only (2026-11-11)."""
    if not _auth():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    _ensure()
    a = request.args
    auth, year = _s(a.get('authority')) or 'mcc', _s(a.get('year')) or YEAR
    conn = get_db()
    try:
        rd = _pick_round(conn, auth, year, _s(a.get('round')))
        if not rd:
            return jsonify({'ok': True, 'round': None, 'rows': []})
        dnb = _s(a.get('program')).lower() == 'dnb'     # DNB closing ranks, info only (2026-11-11)
        rows = _dnb_closing_rows(conn, auth, year, rd, a) if dnb else _closing_rows(conn, auth, year, rd, a)
        states = None
        if dnb:                                         # dropdown: every state in this round's DNB list
            base = rows if not _s(a.get('state')) else _dnb_closing_rows(
                conn, auth, year, rd, {k: v for k, v in a.items() if k != 'state'})
            states = sorted({r['state'] for r in base if r['state']})
        trend, rank = _s(a.get('trend')), _int(a.get('rank'))
        if trend:
            rows = [r for r in rows if r['trend'] == trend]
        if rank:
            rows = [r for r in rows if r['closing'] >= rank]
        group_counts = {'compared': 0, 'new': 0}                       # for the tab badges (0 sent explicitly)
        group_counts.update(Counter(r['compare_group'] for r in rows))
        group_seats, group_colleges = {'compared': 0, 'new': 0}, {'compared': set(), 'new': set()}
        for r in rows:                        # seats (sum of allotted) + distinct colleges per tab (2026-11-27)
            g = r['compare_group']
            group_seats[g] = group_seats.get(g, 0) + (r.get('allotted') or 0)
            group_colleges.setdefault(g, set()).add(r['institute'])
        group_colleges = {g: len(s) for g, s in group_colleges.items()}
        reason_counts = dict(Counter(r['compare'] for r in rows))
        grp, cmp_ = _s(a.get('compare_group')), _s(a.get('compare'))
        if grp:                                   # compared | new
            rows = [r for r in rows if r['compare_group'] == grp]
        if cmp_:
            rows = [r for r in rows if r['compare'] == cmp_]
        sort = _s(a.get('sort')) or 'closing'     # default: lowest 2026 closing rank first (founder 2026-10-24)
        key = {'closing': lambda r: r['closing'], 'change': lambda r: (r['change'] is None, r['change'] or 0),
               'change_pct': lambda r: (r['change_pct'] is None, r['change_pct'] or 0),
               # A–Z on the clean name the website shows (2026-11-30), the authority's spelling when not linked
               'institute': lambda r: ((r.get('college_clean') or r['institute']).lower(), r['course'], r['quota'],
                                       r['category'])}.get(sort)
        rows.sort(key=key or (lambda r: r['institute']), reverse=_s(a.get('desc')) in ('1', 'true'))
        page = max(1, _int(a.get('page')) or 1)
        size = min(500, max(1, _int(a.get('page_size')) or 100))
        total = len(rows)
        return jsonify({'ok': True, 'authority': auth, 'round': rd, 'program': 'dnb' if dnb else 'mdms',
                        'compared_with': None if dnb else f"2025 {rd['round']}", 'states': states,
                        'rank_basis': 'state' if auth in STATE_RANK_CUTOFFS else 'all_india',
                        'group_counts': group_counts, 'group_seats': group_seats,
                        'group_colleges': group_colleges, 'reason_counts': reason_counts,
                        'rows': rows[(page - 1) * size: page * size], 'total_matched': total, 'page': page,
                        'page_size': size, 'total_pages': (total + size - 1) // size})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_results_cutoffs: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def _summary(rows, key):
    g = defaultdict(list)
    for r in rows:
        g[r.get(key) or '—'].append(r)
    out = []
    for k, rs in g.items():
        comp = [r for r in rs if r['compare'] == 'direct']      # medians: same round both years only
        pct = [r['change_pct'] for r in comp]
        out.append({key: k, 'seat_types': len(rs), 'compared': len(comp),
                    'tougher': sum(1 for r in comp if r['change'] < 0), 'easier': sum(1 for r in comp if r['change'] > 0),
                    'median_closing_2026': int(statistics.median([r['closing'] for r in rs])),
                    'median_closing_2025': int(statistics.median([r['closing_2025'] for r in comp])) if comp else None,
                    'median_change_pct': round(statistics.median(pct), 1) if pct else None})
    # toughest first; groups with fewer than 5 comparable seat types (noisy) go after the rest
    out.sort(key=lambda x: (x['median_change_pct'] is None, x['compared'] < 5, x['median_change_pct'] or 0))
    return out


def api_results_trends():
    """GET /api/pg/results/trends?authority=&round=&quota=&category= → 2026 vs 2025 (same round) by course,
    state and college type, + the biggest movers. median_change_pct < 0 = tougher in 2026."""
    if not _auth():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    _ensure()
    a = request.args
    auth, year = _s(a.get('authority')) or 'mcc', _s(a.get('year')) or YEAR
    conn = get_db()
    try:
        rd = _pick_round(conn, auth, year, _s(a.get('round')))
        if not rd:
            return jsonify({'ok': True, 'round': None})
        rows = _closing_rows(conn, auth, year, rd, a)
        comp = [r for r in rows if r['compare'] == 'direct']
        # movers: seat types with 2+ seats and a 2025 closing beyond rank 100 (a single seat swings wildly)
        mv = sorted([r for r in comp if r['allotted'] >= 2 and (r['closing_2025'] or 0) >= 100],
                    key=lambda r: r['change_pct'])
        return jsonify({'ok': True, 'authority': auth, 'round': rd, 'rank_basis': 'state' if auth in STATE_RANK_CUTOFFS else 'all_india', 'compared_with': f"2025 {rd['round']}",
                        'totals': {'seat_types': len(rows), 'compared': len(comp),
                                   'tougher': sum(1 for r in comp if r['change'] < 0),
                                   'easier': sum(1 for r in comp if r['change'] > 0),
                                   'new': sum(1 for r in rows if r['trend'] == 'new'),
                                   'filled_earlier': sum(1 for r in rows if r['filled_earlier']),
                                   'no_2025_seat': sum(1 for r in rows if r['compare'] == 'no_2025_seat'),
                                   'by_group': dict(Counter(r['compare_group'] for r in rows)),
                                   'by_reason': dict(Counter(r['compare'] for r in rows))},
                        'by_course': _summary(rows, 'course'), 'by_state': _summary(rows, 'state'),
                        'by_college_type': _summary(rows, 'college_type'),
                        'most_tougher': mv[:25], 'most_easier': mv[::-1][:25]})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_results_trends: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def api_results_leftover():
    """GET /api/pg/results/leftover?authority=&round=&q=&course=&quota=&category=&state=&college_type=
    → round 1: seats in the authority's current seat matrix minus seats allotted up to this round;
    round 2+: that round's seat list (vacancy list incl. added seats; rows carry added_seats) minus seats allotted
    IN that round (seat_basis, seat_list).
    &program=dnb → DNB seats left = the DNB lines of the authority's official next-round vacant list, hospital +
    course as printed; no list published yet → no rows (seat_list False). (2026 DNB Closing Ranks, 2026-12-02)"""
    if not _auth():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    _ensure()
    a = request.args
    auth, year = _s(a.get('authority')) or 'mcc', _s(a.get('year')) or YEAR
    conn = get_db()
    try:
        rd = _pick_round(conn, auth, year, _s(a.get('round')))
        if not rd:
            return jsonify({'ok': True, 'round': None, 'rows': []})
        dnb = _s(a.get('program')).lower() == 'dnb'
        allrows, seats, taken = _leftover_rows(conn, auth, year, rd, dnb)
        f = {k: _s(a.get(k)) for k in ('course', 'quota', 'category', 'state', 'college_type')}
        q = NM.norm(_s(a.get('q')))
        if not dnb:                                # DNB hospitals stay exactly as printed
            _clean_names(conn, allrows)            # before the search: the clean name is searchable too (2026-11-30)
        rows = []
        for row in allrows:
            if any(f[x] and row[x] != f[x] for x in f):
                continue
            if q and not all(w in NM.norm(row['institute']) for w in q.split()) \
                    and not all(w in NM.norm(row.get('college_clean') or '') for w in q.split()):
                continue
            rows.append(row)
        rows.sort(key=lambda r: (r['state'], (r.get('college_clean') or r['institute']).lower(), r['course'],
                                 r['quota'], r['category']))
        page = max(1, _int(a.get('page')) or 1)
        size = min(500, max(1, _int(a.get('page_size')) or 100))
        later = int(rd.get('round_order') or 1) >= 2
        nxt_round = next((r.get('from_round') for r in allrows if r.get('from_round')), None)
        if nxt_round:      # official next-round vacant list (founder 2026-11-30)
            return jsonify({'ok': True, 'authority': auth, 'round': rd, 'seats_in_matrix': sum(seats.values()),
                            'program': 'dnb' if dnb else 'mdms',
                            'seat_basis': 'next_round_list', 'next_round': nxt_round, 'seat_list': True,
                            'seats_allotted': None, 'seats_left': sum(r['left'] for r in rows),
                            'seats_added': sum(r.get('added_seats') or 0 for r in rows),
                            'rows': rows[(page - 1) * size: page * size],
                            'total_matched': len(rows), 'page': page, 'total_pages': (len(rows) + size - 1) // size,
                            'hidden': False,
                            'note': (f"Seats left after {rd['round']} = the authority's official Round {nxt_round} vacant "
                                     f"seat list (same as Seat Matrix → Round {nxt_round}). Seats newly added for Round "
                                     f"{nxt_round} are marked 'new'.")})
        if dnb:
            return jsonify({'ok': True, 'authority': auth, 'round': rd, 'program': 'dnb', 'seats_in_matrix': 0,
                            'seat_basis': 'next_round_list', 'next_round': None, 'seat_list': False,
                            'seats_allotted': None, 'seats_left': 0, 'seats_added': 0, 'rows': [],
                            'total_matched': 0, 'page': 1, 'total_pages': 0, 'hidden': False,
                            'note': (f"DNB seats left after {rd['round']} appear when the authority publishes the next "
                                     "round's official vacant seat list.")})
        return jsonify({'ok': True, 'authority': auth, 'round': rd, 'seats_in_matrix': sum(seats.values()),
                        # Round 2+: the seats come from that round's own seat list (vacancy list incl. added seats)
                        'seat_basis': 'round_seat_list' if later else 'seat_matrix', 'seat_list': bool(seats),
                        'seats_allotted': sum(min(taken.get(k, 0), s) for k, s in seats.items()),
                        'seats_left': sum(r['left'] for r in rows), 'rows': rows[(page - 1) * size: page * size],
                        'total_matched': len(rows), 'page': page, 'total_pages': (len(rows) + size - 1) // size,
                        'hidden': later or auth not in LEFTOVER_OK,
                        'note': (f"Seats still open after {rd['round']} are shown when the authority publishes the next "
                                 "round's official vacant seat list (see Seat Matrix)." if (later or auth not in LEFTOVER_OK) else
                                 'Seat matrix minus seats allotted so far. Seats freed by resignations / non-joining '
                                 'are not in this count until the authority publishes them.')})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_results_leftover: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def api_results_pdf():
    """GET /api/pg/results/pdf?authority=&round=&year= — the official result PDF (file lock like every other
    PG document file: X-PG-Key unless PG_FILES_PUBLIC)."""
    from pg_admin.routes.api import file_key_block
    from flask import Response
    blk = file_key_block()
    if blk:
        return blk
    _ensure()
    a = request.args
    conn = get_db()
    try:
        row = conn.execute("SELECT pdf_name, pdf_data FROM pg_results_source WHERE authority_code=? AND academic_year=? "
                           "AND round=?", [_s(a.get('authority')) or 'mcc', _s(a.get('year')) or YEAR,
                                           _s(a.get('round')) or 'Round 1']).fetchone()
    finally:
        conn.close()
    if not row or not row['pdf_data']:
        return jsonify({'ok': False, 'error': 'not_found'}), 404
    return Response(bytes(row['pdf_data']), mimetype='application/pdf',
                    headers={'Content-Disposition': f'inline; filename="{row["pdf_name"] or "result.pdf"}"'})


def api_announce():
    """POST /api/pg/announce (X-News-Key) {key, mode: status | test | all, to?, confirm?}
    One-off announcement email to all goocampus.in users (pg_admin/announce_email.py). 'test' sends to one
    address; 'all' needs confirm == "SEND <key>" and never emails anyone twice."""
    from pg_admin.routes.api_news_ingest import _ok
    from pg_admin import announce_email as AE
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    d = request.get_json(silent=True) or {}
    key, mode = _s(d.get('key')), _s(d.get('mode')) or 'status'
    if key not in AE.ANNOUNCEMENTS:
        return jsonify({'ok': False, 'error': 'unknown announcement'}), 400
    try:
        if mode == 'test':
            to = _s(d.get('to'))
            if '@' not in to:
                return jsonify({'ok': False, 'error': 'to required'}), 400
            return jsonify({'ok': AE.send_test(key, to), 'sent_to': to})
        if mode == 'all':
            if _s(d.get('confirm')) != f'SEND {key}':
                return jsonify({'ok': False, 'error': f'confirm must be "SEND {key}"'}), 400
            AE.start_send_all(key)
            return jsonify({'ok': True, 'started': True, **AE.status(key)})
        return jsonify({'ok': True, **AE.status(key)})
    except Exception as e:
        logging.error("api_announce: %s", e)
        return jsonify({'ok': False, 'error': 'server_error', 'detail': str(e)[:200]}), 500


# ───────────────────────────── admin: name memory review ─────────────────────────────
def _require_admin():
    from core.users import get_user
    u = get_user()
    return u if (u and u.get('is_admin')) else None


@login_required
def name_memory_admin():
    if not _require_admin():
        flash('Access denied', 'error')
        return redirect(url_for('dashboard'))
    _ensure()
    kind = _s(request.args.get('kind')) or 'college'
    show = _s(request.args.get('show')) or 'review'
    conn = get_db()
    try:
        counts = {(r['kind'], r['status']): r['n'] for r in conn.execute(
            "SELECT kind, status, COUNT(*) AS n FROM pg_name_memory GROUP BY kind, status").fetchall()}
        # still waiting for a decision: unsure matches + no-match names nobody has decided yet (a team
        # "not a college we list" is stored as unmatched + confirmed — that is done, not waiting)
        waiting_sql = "(status='review' OR (status='unmatched' AND COALESCE(how,'') <> 'confirmed'))"
        waiting = {r['kind']: r['n'] for r in conn.execute(
            f"SELECT kind, COUNT(*) AS n FROM pg_name_memory WHERE {waiting_sql} GROUP BY kind").fetchall()}
        # DNB-only names (founder 2026-11-27): a hospital that appears ONLY on DNB seats in the imported results is
        # hidden from doctors (HIDE_DNB) and never feeds the MD/MS cut-offs, so it waits in its own tab and does not
        # crowd 'Needs review'. Key = the same normalised spelling the confirm step uses.
        dnb_only = set()
        if kind == 'college':
            try:
                md_keys, dnb_keys = set(), set()
                for r in conn.execute(
                        "SELECT institute_raw AS n, (COALESCE(section,'') = 'dnb') AS dnb FROM pg_results "
                        "WHERE COALESCE(institute_raw,'') <> '' GROUP BY 1, 2").fetchall():
                    (dnb_keys if r['dnb'] else md_keys).add(NM.norm(r['n']))
                dnb_only = dnb_keys - md_keys
            except Exception:
                conn.rollback()
        if dnb_only:
            n_dnb = 0
            for r in conn.execute(f"SELECT raw_key FROM pg_name_memory WHERE kind='college' AND {waiting_sql}").fetchall():
                if r['raw_key'] in dnb_only:
                    n_dnb += 1
            waiting['college_dnb'] = n_dnb
            waiting['college'] = max(0, (waiting.get('college') or 0) - n_dnb)
        where, params = "kind=?", [kind]
        if show in ('review', 'dnb'):
            where += " AND " + waiting_sql
        elif show == 'unmatched':
            where += " AND status=?"; params.append(show)
        elif show == 'learned':
            where += " AND how IN ('exact','fuzzy','confirmed')"
        rows = [dict(r) for r in conn.execute(
            f"SELECT id, raw_name, raw_key, std_name, authority_code, how, score, status, candidates, seen_count, "
            f"confirmed_by, confirmed_at, first_seen FROM pg_name_memory WHERE {where} "
            f"ORDER BY (status='review') DESC, seen_count DESC, raw_name LIMIT 3000", params).fetchall()]
        if show == 'review' and dnb_only:
            rows = [r for r in rows if r['raw_key'] not in dnb_only]
        elif show == 'dnb':
            rows = [r for r in rows if r['raw_key'] in dnb_only]
        rows = rows[:500]
        import json as _j
        for r in rows:
            try:
                r['cands'] = _j.loads(r['candidates'] or '[]')
            except Exception:
                r['cands'] = []
        std = NM.standard_names(conn, kind)
        rounds = [dict(r) for r in conn.execute(
            "SELECT authority_code, academic_year, round, status, row_count, matched_rows, uploaded_at FROM pg_results_source "
            "ORDER BY uploaded_at DESC").fetchall()]
        return render_template('pg_admin/name_memory.html', rows=rows, std=sorted(std), kind=kind, show=show,
                               counts=counts, waiting=waiting, rounds=rounds)
    finally:
        conn.close()


@login_required
def name_memory_confirm():
    u = _require_admin()
    if not u:
        flash('Access denied', 'error')
        return redirect(url_for('dashboard'))
    kind = _s(request.form.get('kind')) or 'college'
    raw_key, std = _s(request.form.get('raw_key')), _s(request.form.get('std_name'))
    conn = get_db()
    try:
        if std and std not in set(NM.standard_names(conn, kind)):
            flash(f'"{std}" is not one of our standard names — pick it from the list.', 'error')
            return redirect(request.referrer or url_for('pg_name_memory'))
        NM.confirm(conn, kind, raw_key, std, u.get('name') or u.get('emp_code') or 'admin')
        # results already imported with this spelling pick up the decision straight away
        col, scol = ('institute', 'institute_raw') if kind == 'college' else ('course', 'course_raw')
        conn.execute(f"UPDATE pg_results SET {col}=? WHERE btrim(regexp_replace(lower({scol}), '[^a-z0-9]+', ' ', 'g'))=?",
                     [std, raw_key])
        if kind == 'college' and std:
            info = _college_info(conn, {std}).get(std)
            if info:
                conn.execute("UPDATE pg_results SET state=?, college_type=? WHERE institute=?", [info[0], info[1], std])
        _recount_matched(conn)
        conn.commit()
        flash('Saved — this spelling will be recognised in every future file.', 'success')
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("name_memory_confirm: %s", e)
        flash('Could not save — please try again.', 'error')
    finally:
        conn.close()
    return redirect(url_for('pg_name_memory', kind=kind, show=_s(request.form.get('show')) or 'review'))
