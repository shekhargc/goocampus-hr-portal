"""Karnataka (KEA) IN-SERVICE Round 2+ seat allotment ("PG NEET -2026 MEDICAL (MD/MS) INSERVICE 2nd ROUND FINAL SEAT
ALLOTMENT", published 07-12-2026) → rows for POST /api/pg/results/ingest, stored as its own round
'Round 2 (In-service)' so KEA's main 'Round 2' is never touched.

Same 8-column table as karnataka.py / karnataka_r2.py. College, course and government-category tables are read from
karnataka.py's source (ast, no copy to drift). In-service lists hold only government ('G') seats; quota =
'In-service Quota' (the KEA seat-matrix spelling, as karnataka.py's in-service Round 1 — the 2025 KEA cut-offs have no
in-service quota). No name, roll or application number is printed.
  * Status column: 'Reported' (the candidate reported to the Round 1 in-service seat and keeps it) / 'Allotted'.
    Stored as round_status_raw.
  * round_status by AIR against the Round 1 (In-service) rows (--prev, karnataka.py output):
      Reported → retained (must be the Round 1 seat: same college + course, else stop; KEA may reprint the category,
                 the Round 1 category is kept in remarks);
      Allotted → upgraded when the candidate had a different Round 1 in-service seat (prev_* = that seat),
                 fresh when not in Round 1; Allotted to the SAME Round 1 seat stops the run (not expected).
  * Category 'SCG' / 'SCH' (new in the in-service Round 2 list): SC printed WITHOUT the 2026 sub-group (S1–S4) —
    stored exactly as printed (SCG), never mapped to a sub-group; seat-matrix check pools SC-A/B/C/C (20%).
  * --seat-matrix (one or more staging dumps, seats summed per college × course × category over the files' In-service
    Quota rows): informational — every seat HELD after the round (retained + upgraded + fresh) within that pool.
    karnataka_inservice_r2.py <allotment.pdf> <out.json> --prev <r1_inservice_rows.json>
        [--seat-matrix a.json[,b.json]] [--round "Round 2 (In-service)"] [--round-order 2] [--status final]"""
import ast, json, os, re, sys, collections
import fitz

args = sys.argv[1:]
opt = {'--round': 'Round 2 (In-service)', '--round-order': '2'}
for f in ('--seat-matrix', '--round', '--round-order', '--status', '--prev'):
    if f in args:
        i = args.index(f); opt[f] = args[i + 1]; del args[i:i + 2]
if len(args) != 2 or '--prev' not in opt:
    raise SystemExit(__doc__)
PDF, OUT = args
HERE = os.path.dirname(os.path.abspath(__file__))
SHEET = os.path.join(HERE, '..', '..', 'pg_admin', 'data', 'specialty_sheet.json')

# --- tables from karnataka.py (single source) ---
_k = {}
for node in ast.parse(open(os.path.join(HERE, 'karnataka.py')).read()).body:
    if isinstance(node, ast.Assign) and len(node.targets) == 1 and getattr(node.targets[0], 'id', '') in (
            'COLLEGES', 'COURSES', 'GOV_ROOT', 'HEAD'):
        _k[node.targets[0].id] = ast.literal_eval(node.value)
COLLEGES, COURSES, GOV_ROOT, HEAD = _k['COLLEGES'], _k['COURSES'], _k['GOV_ROOT'], _k['HEAD']
GOV_ROOT = dict(GOV_ROOT, SC=('SC', 'SC'))   # undivided SC (in-service R2) — kept as printed
TITLE = re.compile(r'PG NEET -2026 MEDICAL \(MD/MS\) INSERVICE (\d+)(?:st|nd|rd|th) ROUND (PROVISIONAL|FINAL) SEAT ALLOTMENT')
SC_SUB = ('SC-A', 'SC-B', 'SC-C', 'SC-C (20%)')

clean = lambda s: re.sub(r'\s+', ' ', (s or '').replace('\n', ' ')).strip()


def seat(stype, cat):
    """→ (allotted_category in 2025 spelling, seat-matrix category, region). Government seats only."""
    if stype != 'G':
        raise SystemExit(f'in-service list: seat type {stype!r} (only G expected)')
    m = re.fullmatch(r'(P?)(GM|1|2A|2B|3A|3B|ST|S1|S2|S3|S4|SC)([GH]?)', cat)
    if not m or m.group(3) not in (('', 'H') if m.group(2) == 'GM' else ('G', 'H')):
        raise SystemExit(f'unknown government-seat category {cat!r}')
    pwd, (root25, rootsm), kk = m.group(1), GOV_ROOT[m.group(2)], m.group(3) == 'H'
    code = pwd + (('GMH' if kk else 'GM') if root25 == 'GM' else root25 + ('H' if kk else 'G'))
    return code, rootsm + ('-PwD' if pwd else '') + (' (KK)' if kk else ''), 'KK' if kk else 'RK'


approved = {c['course'] for c in json.load(open(SHEET))['courses']}
bad = [v[1] for v in COURSES.values() if v[1] not in approved]
if bad:
    raise SystemExit(f'not in specialty_sheet.json: {bad}')

doc = fitz.open(PDF)
lines, dates, titles = [], set(), set()
for pg in doc:
    text = clean(pg.get_text())
    d = re.findall(r'PUBLISHED ON \[ (\d\d)-(\d\d)-(\d{4}) \]', text)
    t = TITLE.findall(text)
    if 'Karnataka Examinations Authority' not in text or len(t) != 1 or len(d) != 1:
        raise SystemExit(f'p{pg.number + 1}: page header changed')
    dates.add(d[0]); titles.add(t[0])
    for tb in pg.find_tables().tables:
        for r in tb.extract():
            c = [clean(x) for x in r]
            if c[0] == 'SL.NO':
                if c != HEAD:
                    raise SystemExit(f'p{pg.number + 1}: column headings changed')
                continue
            if len(c) != len(HEAD) or not c[0].isdigit() or not c[1].isdigit():
                raise SystemExit(f'p{pg.number + 1}: unexpected line')
            lines.append(c)
if len(dates) != 1 or len(titles) != 1:
    raise SystemExit(f'dates {dates} / titles {titles}: not one each')
round_no, kind = titles.pop()
list_status = 'final' if kind == 'FINAL' else 'provisional'
if opt.get('--status', list_status) != list_status:
    raise SystemExit(f'--status {opt["--status"]} but the list says {list_status}')
if opt['--round'] != f'Round {round_no} (In-service)':
    raise SystemExit(f'--round {opt["--round"]!r} but the list says in-service round {round_no}')
dd, mm, yyyy = dates.pop()
published = f'{yyyy}-{mm}-{dd}'
# every SL.NO line in the page text must be in a table line (nothing lost by find_tables)
txt_rows = sum(len(re.findall(r'\n(\d+)\n(\d+)\n(M\d\d[GPQN][A-H][0-9A])\n', p.get_text())) for p in doc)
if txt_rows != len(lines):
    raise SystemExit(f'{txt_rows} lines in the page text, {len(lines)} table lines')

rows, fees = [], []
for n, c in enumerate(lines, 1):
    sl, air, code, inst_raw, course_raw, cat_raw, fee, status = c
    if int(sl) != n:
        raise SystemExit(f'SL.NO {sl} where {n} was expected')
    if status not in ('Allotted', 'Reported'):
        raise SystemExit(f'SL.NO {sl}: status {status!r}')
    if not re.fullmatch(r'\d+', fee.replace(' ', '')):
        raise SystemExit(f'SL.NO {sl}: fee {fee!r}')
    fees.append(int(fee.replace(' ', '')))
    m = re.fullmatch(r'(M\d\d)([GPQN])([A-H][0-9A])', code)
    if not m:
        raise SystemExit(f'SL.NO {sl}: course code {code!r}')
    ccode, stype, crs = m.groups()
    if ccode not in COLLEGES or COLLEGES[ccode][0] != inst_raw:
        raise SystemExit(f'SL.NO {sl}: college {ccode} {inst_raw!r} not known')
    if crs not in COURSES or COURSES[crs][0] != course_raw:
        raise SystemExit(f'SL.NO {sl}: course {crs} {course_raw!r} not known')
    cat, sm_c, region = seat(stype, cat_raw)
    _, course, section = COURSES[crs]
    rows.append({'sno': n, 'rank': int(air), 'rank_ai': int(air), 'quota_raw': 'Government seat',
                 'quota': 'In-service Quota', 'institute_raw': inst_raw, 'institute': COLLEGES[ccode][1],
                 'course_raw': course_raw, 'course': course, 'section': section, 'allotted_category': cat,
                 'allotted_category_raw': cat_raw, 'candidate_category': '', 'remarks': f'Course code {code}',
                 'round_status_raw': status, '_sm': sm_c, '_region': region})

a = [x['rank'] for x in rows]
if any(y <= x for x, y in zip(a, a[1:])):
    raise SystemExit('All India Rank not strictly ascending')
checks = {'allotted': len(rows), 'sl_no_1_to_n': True, 'air_ascending_unique': True, 'text_lines_eq_table_lines': True,
          'published_on_pdf': published, 'pdf_pages': len(doc), 'fee_range_not_stored': [min(fees), max(fees)]}

prev = {x['rank']: x for x in json.load(open(opt['--prev']))['rows']}
if any(p['quota'] != 'In-service Quota' for p in prev.values()):
    raise SystemExit('--prev is not an in-service list')
recat = same_again = 0
for x in rows:
    p = prev.get(x['rank'])
    same_seat = bool(p) and (p['institute_raw'], p['course_raw']) == (x['institute_raw'], x['course_raw'])
    if x['round_status_raw'] == 'Reported' and not same_seat:
        raise SystemExit(f"SL.NO {x['sno']}: 'Reported' but not the Round 1 in-service seat")
    if same_seat:
        # Reported = kept the Round 1 seat; 'Allotted' to the SAME seat = given the Round 1 seat again (no move) —
        # both hold the seat they had after Round 1 → retained (as karnataka_r2.py: same seat = retained)
        x['round_status'] = 'retained'
        if x['round_status_raw'] == 'Allotted':
            same_again += 1
            x['remarks'] += ' · Allotted again to the Round 1 in-service seat'
        if p['allotted_category'] != x['allotted_category']:
            recat += 1
            x['remarks'] += f" · Round 1 category {p['allotted_category']}, reprinted as {x['allotted_category']}"
    elif p:
        x['round_status'] = 'upgraded'
        x.update(prev_institute_raw=p['institute_raw'], prev_course_raw=p['course_raw'], prev_course=p['course'],
                 prev_quota_raw=p['quota_raw'], prev_quota=p['quota'],
                 prev_remarks=f"Round 1 (In-service): {p['remarks']} · {p['allotted_category']}")
    else:
        x['round_status'] = 'fresh'
checks['retained_category_reprinted'] = recat
checks['allotted_again_same_seat'] = same_again
checks['by_round_status'] = dict(collections.Counter(x['round_status'] for x in rows))
checks['by_status_column'] = dict(collections.Counter(x['round_status_raw'] for x in rows))
checks['round1_not_in_round2'] = sorted(set(prev) - {x['rank'] for x in rows})

if '--seat-matrix' in opt:
    sm, pool = collections.Counter(), 0
    for f in opt['--seat-matrix'].split(','):
        for x in json.load(open(f))['rows']:
            if x['quota'] == 'In-service Quota':
                sm[(x['college_name'], x['course_name'], x['category'])] += x['seats']
                pool += x['seats']
    for (ci, co, cg), v in list(sm.items()):          # undivided SC pool = all SC sub-groups
        root, kk = (cg[:-5], ' (KK)') if cg.endswith(' (KK)') else (cg, '')
        if root in SC_SUB:
            sm[(ci, co, 'SC' + kk)] += v
    got = collections.Counter((x['institute'], x['course'], x['_sm']) for x in rows)
    over = {' · '.join(k): f'{v} held / {sm.get(k, 0)} seats' for k, v in got.items() if v > sm.get(k, 0)}
    checks['seat_matrix_informational'] = (f'{len(got) - len(over)}/{len(got)} college × course × category groups of '
                                           f'seats held after the round within the in-service pool '
                                           f'({pool} seats)')
    checks['seat_matrix_over'] = over

C = lambda f: dict(collections.Counter(x[f] for x in rows).most_common())
checks.update({'by_quota': C('quota'), 'by_section': C('section'),
               'government_seats_by_region': dict(collections.Counter(x['_region'] for x in rows)),
               'by_allotted_category': C('allotted_category'), 'by_institute': C('institute')})
for x in rows:
    del x['_sm'], x['_region']
out = {'authority_code': 'kea', 'round': opt['--round'], 'round_order': int(opt['--round-order']),
       'status': list_status,
       'title': f'{list_status.title()} Seat Allotment — {opt["--round"]}, PG NEET 2026 Medical (MD/MS), Karnataka (KEA)',
       'published_on': published, 'source_file_name': os.path.basename(PDF),
       'notes': (f'KEA PG NEET-2026 Medical (MD/MS) IN-SERVICE {opt["--round"].split(" (")[0]} {list_status} seat '
                 'allotment, stored as its own round so the regular rounds are untouched. rank = rank_ai = the printed '
                 'All India Rank. Quota = In-service Quota (seat-matrix spelling; KEA published no 2025 in-service '
                 'cut-offs); government-seat categories in the 2025 KEA code spellings (GM, 2AG, GMH = Kalyana '
                 'Karnataka; S1–S4 = SC-A/B/C/C (20%)); SCG = SC printed without a sub-group, kept as printed. Status '
                 'column Reported (kept the Round 1 in-service seat → retained) / Allotted (upgraded from another '
                 'Round 1 in-service seat, or fresh). No names or roll numbers printed; course fees not stored.'),
       'rows': rows, 'checks': checks}
json.dump(out, open(OUT, 'w'), ensure_ascii=False)
print(out['title'], '|', out['status'], out['published_on'])
for k, v in checks.items():
    if k != 'by_institute':
        print(k, v)
