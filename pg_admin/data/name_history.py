"""College name history (founder 2026-11-30): every spelling a college was printed under — which authority, which
year, which round / list, which file, how many rows, when it was loaded — and how that spelling was matched to the
College Database (importer / team-confirmed, who and when).

READ-ONLY and built live from what is already stored, so it is always up to date and nothing old is touched:
    pg_results (+ pg_results_source)            2026 allotment lists
    pg_seat_matrix (+ pg_seat_matrix_source)    seat matrices, incl. superseded versions (marked)
    pg_cutoffs                                  2025 cut-offs
    pg_name_memory                              Name Matching decisions (how / status / confirmed_by / confirmed_at)
    pg_college_alias                            the College Database's remembered names (+ merge / rename notes)
A printed spelling belongs to a college when the College Database lookup (clean_names) links it there — the same rule
the website uses to show the clean name. No candidate data is read (pg_results has none).
"""
import logging

from pg_admin.data import clean_names as CN

_NORM_SQL = "btrim(regexp_replace(lower({c}), '[^a-z0-9]+', ' ', 'g'))"


def _pats(keys):
    return list(keys) + [k + ' %' for k in keys if ' ' in k]


def _where(col, pats):
    """(sql, params) limiting col to the given spellings (None = every college, for the Excel)."""
    if pats is None:
        return "1=1", []
    return _NORM_SQL.format(c=col) + " LIKE ANY(?)", [pats]


def _safe(conn, sql, params):
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        logging.warning("name_history: %s", e)
        return []


def _memory(conn, pats):
    """normalised spelling → [Name Matching entries]."""
    w, p = _where("raw_name", pats)
    out = {}
    for r in _safe(conn, "SELECT raw_name, std_name, COALESCE(authority_code,'') AS authority_code, how, status, "
                         "seen_count, CAST(first_seen AS TEXT) AS first_seen, CAST(last_seen AS TEXT) AS last_seen, "
                         "COALESCE(confirmed_by,'') AS confirmed_by, CAST(confirmed_at AS TEXT) AS confirmed_at "
                         f"FROM pg_name_memory WHERE kind='college' AND {w}", p):
        out.setdefault(CN.norm(r['raw_name']), []).append(r)
    return out


def _how(mem, spelling, authority=''):
    """'Team-confirmed by X on 2026-11-29' / 'Importer (automatic)' / '' for one sighting."""
    es = mem.get(CN.norm(spelling)) or []
    if not es:
        return ''
    e = next((x for x in es if authority and x['authority_code'] == authority), None) or \
        next((x for x in es if x['how'] == 'confirmed'), None) or es[0]
    if e['how'] == 'confirmed':
        return f"Team-confirmed by {e['confirmed_by'] or '—'} on {(e['confirmed_at'] or '')[:10]}"
    if e['status'] != 'ok':
        return f"Waiting in Name Matching ({e['status']})"
    return {'importer': 'Matched by the importer (reader)', 'seed_alias': 'Known College Database spelling',
            'exact': 'Exact name match', 'fuzzy': 'Close-spelling match (automatic)',
            'auto': 'Matched automatically'}.get(e['how'], f"Matched ({e['how']})")


def sightings(conn, master_id=None):
    """→ list of dicts, one per (college, spelling, where it appeared). master_id=None → every college."""
    look = CN.lookup_fn(conn)
    pats = None
    if master_id is not None:
        keys = CN.keys_for_id(conn, master_id)
        if not keys:
            return []
        pats = _pats(keys)
    mem = _memory(conn, pats)
    out = []

    def add(cid_name, spelling, **kw):
        cid, clean = look(spelling) if cid_name is None else cid_name
        if cid is None or (master_id is not None and cid != master_id):
            return
        out.append({'college_id': cid, 'college': clean, 'spelling': spelling,
                    'same_as_clean': CN.norm(spelling) == CN.norm(clean), **kw})

    # 2026 allotment lists
    w, p = _where("r.institute_raw", pats)
    for r in _safe(conn, "SELECT r.institute_raw AS sp, r.authority_code AS a, r.academic_year AS y, r.round AS rd, "
                         "COUNT(*) AS n, MAX(s.source_file_name) AS f, CAST(MAX(s.uploaded_at) AS TEXT) AS t "
                         "FROM pg_results r LEFT JOIN pg_results_source s ON s.authority_code=r.authority_code "
                         "AND s.academic_year=r.academic_year AND s.round=r.round "
                         f"WHERE COALESCE(r.institute_raw,'')<>'' AND {w} "
                         "GROUP BY r.institute_raw, r.authority_code, r.academic_year, r.round", p):
        add(None, r['sp'], where='Allotment list', authority=r['a'], year=r['y'], round=r['rd'],
            file=r['f'] or '', rows=int(r['n'] or 0), loaded=(r['t'] or '')[:16], how=_how(mem, r['sp'], r['a']))
    # seat matrices (every version kept; superseded ones marked)
    w, p = _where("m.college_name", pats)
    for r in _safe(conn, "SELECT m.college_name AS sp, m.counselling_body AS b, m.academic_year AS y, COUNT(*) AS n, "
                         "SUM(COALESCE(m.seats,0)) AS seats, MAX(s.source_file_name) AS f, "
                         "CAST(MAX(s.uploaded_at) AS TEXT) AS t, MAX(COALESCE(s.superseded,0)) AS sup, "
                         "MAX(COALESCE(s.authority_code,'')) AS a "
                         "FROM pg_seat_matrix m LEFT JOIN pg_seat_matrix_source s ON s.counselling_body=m.counselling_body "
                         "AND s.academic_year=m.academic_year "
                         f"WHERE COALESCE(m.college_name,'')<>'' AND {w} "
                         "GROUP BY m.college_name, m.counselling_body, m.academic_year", p):
        sup = int(r['sup'] or 0)
        add(None, r['sp'], where='Seat matrix' + (' (older version)' if sup == 1 else ''), authority=r['b'],
            year=r['y'], round='', file=r['f'] or '', rows=int(r['n'] or 0), seats=int(r['seats'] or 0),
            loaded=(r['t'] or '')[:16], how=_how(mem, r['sp'], r['a']))
    # 2025 cut-offs
    w, p = _where("institute", pats)
    for r in _safe(conn, "SELECT institute AS sp, COALESCE(authority,'') AS a, year AS y, COUNT(*) AS n FROM pg_cutoffs "
                         f"WHERE COALESCE(institute,'')<>'' AND {w} GROUP BY institute, authority, year", p):
        add(None, r['sp'], where='Cut-offs', authority=r['a'], year=r['y'], round='', file='',
            rows=int(r['n'] or 0), loaded='', how=_how(mem, r['sp']))
    # College Database remembered names (+ merge / rename notes)
    aw = "a.master_id=?" if master_id is not None else "1=1"
    ap = [master_id] if master_id is not None else []
    masters = {}
    for r in _safe(conn, "SELECT a.master_id, a.alias_name, COALESCE(a.alias_source,'') AS src, COALESCE(a.note,'') AS note, "
                         "m.college_name FROM pg_college_alias a JOIN pg_college_master m ON m.id=a.master_id "
                         f"WHERE COALESCE(a.is_active,1)=1 AND COALESCE(m.kind,'medical')<>'merged' AND {aw}", ap):
        masters[r['master_id']] = r['college_name']
        add((r['master_id'], r['college_name']), r['alias_name'], where='College Database name',
            authority='', year='', round='', file='', rows=0, loaded='',
            how={'canonical': 'Display name', 'cutoff': '2025 cut-off spelling', 'former': 'Former name',
                 'variant': 'Other spelling'}.get(r['src'], r['src']) + (f" — {r['note']}" if r['note'] else ''))
    order = {'College Database name': 0, 'Cut-offs': 1, 'Seat matrix': 2, 'Seat matrix (older version)': 3,
             'Allotment list': 4}
    out.sort(key=lambda x: (x['college'].lower(), x['same_as_clean'] is False, CN.norm(x['spelling']),
                            order.get(x['where'], 9), str(x['authority']), str(x['year']), str(x['round'])))
    return out


def xlsx(conn):
    """All colleges' name history as one Excel (S.No first) → bytes."""
    import io
    import openpyxl
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font, PatternFill
    rows = sightings(conn)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Name history'
    heads = ['S.No', 'College ID', 'College (clean name)', 'Printed spelling', 'Same as clean?', 'Where', 'Authority',
             'Year', 'Round', 'File', 'Rows', 'Seats', 'Loaded (UTC)', 'How it was matched']
    ws.append(heads)
    for c in ws[1]:
        c.font = Font(bold=True, color='FFFFFF')
        c.fill = PatternFill('solid', fgColor='1F3A5F')

    def s(v):
        return ILLEGAL_CHARACTERS_RE.sub('', v) if isinstance(v, str) else v
    for i, r in enumerate(rows, 1):
        ws.append([i, r['college_id'], s(r['college']), s(r['spelling']), 'Yes' if r['same_as_clean'] else 'No',
                   r['where'], s(str(r['authority'] or '')), s(str(r['year'] or '')), s(str(r['round'] or '')),
                   s(r['file']), r['rows'] or None, r.get('seats'), r['loaded'], s(r['how'])])
    for col, w in zip('ABCDEFGHIJKLMN', (7, 10, 52, 58, 9, 22, 26, 9, 22, 34, 7, 7, 17, 48)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = ws.dimensions
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), len(rows)
