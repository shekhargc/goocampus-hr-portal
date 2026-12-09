"""Jammu & Kashmir NEET PG DNB 2026 Round 2 seat matrix (J&K BOPEE "SEAT MATRIX OF NEET PG DNB COURSES … SECOND ROUND OF
ONLINE COUNSELLING", V 2.0, 09-12-2026; 4 pages, text layer; inbox 2540, archive doc 1302) → Round 2 rows for a separate
body "Jammu & Kashmir — DNB — Round 2 — State Counselling" (authority jk_bopee, round_no 2, list_type 'vacancy' →
superseded=2), like the J&K MD/MS Round 2 body. The Round 1 DNB body ("Jammu & Kashmir — DNB — State Counselling",
70 seats) is never touched. DNB / DIP / RES are read from jammu_kashmir_dnb.py (ast), so both stay in step.

Usage: /usr/bin/python3 jammu_kashmir_dnb_round2.py <bopee_dnb_r2.pdf> <round1_smraw.json> <out.json>   (POST=1 to upload
to staging; round1_smraw.json = seatmatrix-dump smraw= of the Round 1 DNB body)

Same layout as Round 1, but the per-line seat columns now hold the seats AVAILABLE FOR ROUND 2, colour-coded:
  p1-2  Post MBBS DNB: S NO | PART | INSTITUTION CODE | HOSPITAL | DISCIPLINE | INTAKE | OM | CAT+UT OF LADAKH | CAT-POOL
  p3    Post MBBS Diploma: same without CAT-POOL (INTAKE headed "UT")
  p4    category table: NO. OF SEATS TO BE ALLOTTED | 1R-OLC (allotted in Round 1) | VACANT | SF-1R-OLC (Round 1
        shortfall) | SEATS FOR 2R-OLC (= VACANT + SF) — DNB 46 | 19 | 27 | 3 | 30, Diploma 24 | 6 | 18 | 3 | 21.
  INTAKE = the Round 1 line (unchanged; checked against the stored Round 1 body). OM column: dark-red (c00000) = Round 1
  OM shortfall seats, blue (0070c0) = OM seats left vacant in Round 1. CAT+UT OF LADAKH column: green (00b050) = reserved
  seats left vacant. CAT-POOL (DNB only, blue): reserved vacant seats sitting on lines whose Round 1 seat was OM (the
  OM candidates took those lines; 18 of 18 OM filled). Reserved seats are not split per category per line (only
  state-wide in p4), so they keep Round 1's "Reserved (CAT & UT Ladakh)"; category_code = the PDF column
  (OM / CAT / CAT-POOL). A white (hidden) legend under each TOTAL row repeats VACANT / 1R-OLC / SF1 / 2RC.
Names / quota / section / course names exactly as the Round 1 body: hospital = the Round 1 stored name of the same
institution code (the printed name must start with it), quota 'DNB Quota (In-service)', row section 'dnb'.
Lines with no Round 2 seat are counted, not stored. new_in_round 0 (nothing above Round 1).
Checks (stop on failure): sha256 + V 2.0 / 09-12-2026 / second-round headings, column headings, every hospital code
and course known (and in Round 1 with the same INTAKE; every Round 1 line printed), no other colour in a seat cell, per
line seats ≤ INTAKE, every column = the printed TOTAL row, the hidden legend = p4, p4 rows (allotted = 1R + VACANT,
2R = VACANT + SF) and columns, OM dark-red = OM SF, OM blue = OM VACANT, CAT + CAT-POOL = reserved VACANT, reserved
SF = 0, 2R totals 30 / 21.
"""
import ast, base64, collections, hashlib, json, os, re, sys, urllib.request
import fitz

PDF, R1, OUT = sys.argv[1:4]
SHA = '6c8b56f571276987a34008f7f9cb8a82c94c45c568709a4dec1b37cac6769ba8'
BODY = 'Jammu & Kashmir — DNB — Round 2 — State Counselling'
R1_BODY = 'Jammu & Kashmir — DNB — State Counselling'
_src = ast.parse(open(os.path.join(os.path.dirname(__file__), 'jammu_kashmir_dnb.py')).read())
_lit = {t.id: ast.literal_eval(n.value) for n in _src.body if isinstance(n, ast.Assign)
        for t in n.targets if isinstance(t, ast.Name) and t.id in ('DNB', 'DIP', 'RES')}
DNB, DIP, RES = _lit['DNB'], _lit['DIP'], _lit['RES']
RED, BLUE, GREEN, BLACK, WHITE = 'c00000', '0070c0', '00b050', '000000', 'ffffff'
CATS = ('OM', 'EWS', 'SC', 'ST-I', 'ST-II', 'RBA', 'ALC/IB', 'OBC', 'STK/STL')
cl = lambda s: ' '.join((s or '').split())
code_of = lambda c: 'JK-' + re.sub(r'[^A-Z0-9]+', '-', c.upper()).strip('-')[:40]   # as jammu_kashmir_dnb.py

data = open(PDF, 'rb').read()
if hashlib.sha256(data).hexdigest() != SHA:
    raise SystemExit(f'not the V 2.0 (09-12-2026) file: sha256 {hashlib.sha256(data).hexdigest()}')
doc = fitz.open(PDF)
if len(doc) != 4:
    raise SystemExit(f'expected 4 pages, got {len(doc)}')
for pno, title in ((0, 'Post MBBS DNB-Broad Speciality'), (2, 'Post MBBS Diploma-Broad Speciality')):
    t = cl(doc[pno].get_text())
    for need in ('09-12-2026', 'V 2.0', 'SECOND ROUND OF ONLINE COUNSELLING', title, 'UT OF JAMMU & KASHMIR'):
        if need not in t:
            raise SystemExit(f'page {pno + 1}: heading {need!r} missing')


def cell_spans(page):
    """Each table cell as a list of (colour, text) spans (span centre inside the cell box)."""
    spans = []
    for b in page.get_text('dict')['blocks']:
        for l in b.get('lines', []):
            for s in l['spans']:
                if s['text'].strip():
                    x0, y0, x1, y1 = s['bbox']
                    spans.append(((x0 + x1) / 2, (y0 + y1) / 2, '%06x' % s['color'], s['text']))
    tabs = page.find_tables().tables
    if len(tabs) != 1:
        raise SystemExit(f'page {page.number + 1}: expected one table, got {len(tabs)}')
    out = []
    for r in tabs[0].rows:
        row = []
        for c in r.cells:
            if c is None:
                row.append(None); continue
            x0, y0, x1, y1 = c
            row.append([(col, txt) for cx, cy, col, txt in spans if x0 <= cx <= x1 and y0 <= cy <= y1])
        out.append(row)
    return out


text = lambda cell: cl(' '.join(t for _, t in (cell or [])))


def seats(cell, allowed, where):
    """{colour: seats} of a seat cell; any colour outside `allowed` (white included) stops the run."""
    got = collections.Counter()
    for col, t in (cell or []):
        if not cl(t):
            continue
        if not cl(t).isdigit():
            raise SystemExit(f'{where}: not a number {t!r}')
        if col not in allowed:
            raise SystemExit(f'{where}: number {t!r} in colour {col} (expected {allowed})')
        got[col] += int(cl(t))
    return got


def plain(cell, where):
    s = text(cell)
    if not s.isdigit():
        raise SystemExit(f'{where}: not a number {s!r}')
    return int(s)


HEAD = {'dnb': ['S NO', 'PART', 'INSTITUTION CODE', 'HOSPITAL/INSTITUTION', 'DISCIPLINE', 'INTAKE', 'OM',
                'CAT+UT OF LADAKH', 'CAT-POOL'],
        'dip': ['SNO', 'PART', 'INSTITUTION CODE', 'HOSPITAL/INSTITUTION', 'DISCIPLINE', 'UT', 'OM', 'CAT+UT OF LADAKH']}
lines, printed, legend = [], {}, collections.defaultdict(dict)
for pno, kind in ((0, 'dnb'), (1, 'dnb'), (2, 'dip')):
    rows = cell_spans(doc[pno])
    if pno != 1:
        hr = next((r for r in rows if text(r[1]) == 'PART'), None)
        if hr is None or [text(c) for c in hr[:len(HEAD[kind])]] != HEAD[kind]:
            raise SystemExit(f'page {pno + 1}: column headings changed: {[text(c) for c in (hr or [])]}')
    for r in rows:
        r = (list(r) + [None] * 10)[:10]
        disc = text(r[4])
        if disc.startswith('TOTAL'):
            printed[kind] = tuple(plain(r[k], f'{kind} TOTAL') for k in ((5, 6, 7, 8) if kind == 'dnb' else (5, 6, 7)))
            continue
        m = re.fullmatch(r'(\d+) (VACANT|1R-OLC|SF1|2RC)', text(r[6]))
        if m:
            if any(col != WHITE for col, _ in r[6]):
                raise SystemExit(f'{kind}: legend {text(r[6])!r} is not the hidden white legend')
            legend[kind][m.group(2)] = int(m.group(1)); continue
        part = text(r[1])
        if not (len(part) == 1 and part in 'ABCDEFGH' and disc):
            continue
        where = f'p{pno + 1} {text(r[2])} {part} {disc}'
        om = seats(r[6], (RED, BLUE), where + ' OM')
        cat = seats(r[7], (GREEN,), where + ' CAT')
        pool = seats(r[8], (BLUE,), where + ' CAT-POOL') if kind == 'dnb' else collections.Counter()
        if kind == 'dip' and text(r[8]):
            raise SystemExit(f'{where}: text right of the CAT column: {text(r[8])!r}')
        intake = r[5]
        if any(col not in (BLACK,) for col, t in (intake or []) if cl(t)):
            raise SystemExit(f'{where}: INTAKE colour {intake}')
        lines.append({'kind': kind, 'page': pno + 1, 'part': part, 'code': text(r[2]), 'name': text(r[3]), 'disc': disc,
                      'intake': plain(intake, where + ' INTAKE'), 'om_sf': om[RED], 'om_vac': om[BLUE],
                      'cat': cat[GREEN], 'pool': pool[BLUE]})
# a hospital block = consecutive lines from a PART 'A' (or a second institution code) to the next; the code / name
# cells sit on whichever rows of the block carry them (same rule as jammu_kashmir_dnb.py)
blocks, cur = [], []
for x in lines:
    if cur and (x['part'] == 'A' or (x['code'] and any(y['code'] for y in cur)) or x['kind'] != cur[-1]['kind']):
        blocks.append(cur); cur = []
    cur.append(x)
if cur:
    blocks.append(cur)

r1 = json.load(open(R1))
r1 = r1['rows'] if isinstance(r1, dict) else r1
if {x['counselling_body'] for x in r1} != {R1_BODY} or sum(int(x['seats']) for x in r1) != 70:
    raise SystemExit(f'{R1} is not the 70-seat Round 1 DNB body')
r1_kind = lambda c: 'dnb' if c.startswith('DNB') else 'dip'
r1_name, r1_seats = {}, collections.Counter()
for x in r1:
    k = (x['college_code'], r1_kind(x['course_name']))
    if r1_name.setdefault(k, x['college_name']) != x['college_name']:
        raise SystemExit(f'Round 1 has two names for {k}')
    r1_seats[(x['college_code'], x['course_name'])] += int(x['seats'])
    if (x['quota'], x['section'], x['institute_type']) != ('DNB Quota (In-service)', 'dnb', 'Government Institute'):
        raise SystemExit(f'Round 1 row labels changed: {x["quota"]} / {x["section"]} / {x["institute_type"]}')

rows, unknown, seen, checks = [], [], set(), {}
nospace = lambda s: re.sub(r'\s+', '', s)
for b in blocks:
    codes = {x['code'] for x in b if x['code']}
    if len(codes) != 1:
        raise SystemExit(f'block without exactly one institution code: {[x["disc"] for x in b]} {codes}')
    bopee = codes.pop()
    kind = b[0]['kind']
    code = code_of(bopee)
    if (code, kind) not in r1_name:
        unknown.append(f'hospital {bopee} ({kind}) not in Round 1'); continue
    name = r1_name[(code, kind)]
    printed_name = ' '.join(x['name'] for x in b if x['name'])
    if not nospace(printed_name).startswith(nospace(name)):
        raise SystemExit(f'{bopee}: printed name {printed_name!r} does not start with the Round 1 name {name!r}')
    for x in b:
        mp = DNB if kind == 'dnb' else DIP
        if x['disc'] not in mp:
            unknown.append(f'{kind} course {x["disc"]!r}'); continue
        course = f'DNB - {mp[x["disc"]]} (Post-MBBS)' if kind == 'dnb' else mp[x['disc']]
        if (code, course) in seen:
            raise SystemExit(f'{bopee} {course} printed twice')
        seen.add((code, course))
        if r1_seats.get((code, course)) != x['intake']:
            raise SystemExit(f'{bopee} {course}: INTAKE {x["intake"]} vs Round 1 {r1_seats.get((code, course))}')
        n = x['om_sf'] + x['om_vac'] + x['cat'] + x['pool']
        if n > x['intake']:
            raise SystemExit(f'{bopee} {course}: {n} Round 2 seats > INTAKE {x["intake"]}')
        for cat, cc, k in (('OM', 'OM', x['om_sf'] + x['om_vac']), (RES, 'CAT', x['cat']), (RES, 'CAT-POOL', x['pool'])):
            if k:
                rows.append({'college_code': code, 'state': 'Jammu and Kashmir', 'college_name': name,
                             'course_name': course, 'course_code': '', 'section': 'dnb',
                             'institute_type': 'Government Institute', 'quota': 'DNB Quota (In-service)',
                             'category': cat, 'category_code': cc, 'seats': k, 'new_in_round': 0,
                             'cutoff_institute': '', 'cutoff_course': '', 'cutoff_quota': '', 'cutoff_category': '',
                             'has_cutoff': 0, 'new_reason': 'new_college', '_kind': kind})
if unknown:
    raise SystemExit(f'NOT KNOWN (no guessing): {unknown}')
missing = sorted(k for k in r1_seats if k not in seen)
if missing:
    raise SystemExit(f'Round 1 lines not printed in Round 2: {missing}')

# p4 category table
tabs = doc[3].find_tables().tables
if len(tabs) != 2:
    raise SystemExit(f'page 4: expected 2 tables, got {len(tabs)}')
p4, sec = {}, None
for r in tabs[1].extract():
    r = [cl(x) for x in r]
    if r[1].startswith('Post MBBS DNB'):
        sec = 'dnb'
    elif r[1].startswith('Post MBBS Diploma'):
        sec = 'dip'
    if r[1].startswith('Post MBBS'):
        if [x.replace(' ', '') for x in r[3:7]] != ['1R-OLC', 'VACANT', 'SF-1R-OLC', 'SEATSFOR2R-OLC']:
            raise SystemExit(f'page 4 headings changed: {r}')
        p4[sec] = {}; continue
    if sec and (r[1] in CATS or r[1].startswith('TOTAL')):
        vals = [int(v) if v else 0 for v in r[2:7]]
        if any(v and not v.isdigit() for v in r[2:7]):
            raise SystemExit(f'page 4 {sec} {r[1]}: {r[2:7]}')
        p4[sec]['TOTAL' if r[1].startswith('TOTAL') else r[1]] = vals
for k in ('dnb', 'dip'):
    if set(p4.get(k, {})) != set(CATS) | {'TOTAL'}:
        raise SystemExit(f'page 4 {k}: rows {sorted(p4.get(k, {}))}')

for kind, label, want in (('dnb', 'Post-MBBS DNB', 30), ('dip', 'Post-MBBS Diploma', 21)):
    got = [x for x in lines if x['kind'] == kind]
    t, cat_rows = p4[kind]['TOTAL'], [p4[kind][c] for c in CATS]
    col = lambda f: sum(f(x) for x in got)
    read = (col(lambda x: x['intake']), col(lambda x: x['om_sf'] + x['om_vac']), col(lambda x: x['cat']))
    if kind == 'dnb':
        read += (col(lambda x: x['pool']),)
    checks[f'{label} | columns vs printed TOTAL row'] = (read, printed.get(kind))
    checks[f'{label} | INTAKE = Round 1 body'] = (read[0], sum(v for (c, crs), v in r1_seats.items()
                                                            if r1_kind(crs) == kind))
    checks[f'{label} | p4 seats = INTAKE'] = (t[0], read[0])
    checks[f'{label} | p4 each row: seats = 1R + VACANT'] = (sum(1 for v in cat_rows if v[0] == v[1] + v[2]), len(CATS))
    checks[f'{label} | p4 each row: 2R = VACANT + SF'] = (sum(1 for v in cat_rows if v[4] == v[2] + v[3]), len(CATS))
    checks[f'{label} | p4 columns = TOTAL row'] = ([sum(v[i] for v in cat_rows) for i in range(5)], t)
    checks[f'{label} | hidden legend = p4 (VACANT, 1R-OLC, SF1, 2RC)'] = (
        [legend[kind].get(k) for k in ('VACANT', '1R-OLC', 'SF1', '2RC')], [t[2], t[1], t[3], t[4]])
    checks[f'{label} | OM dark-red = p4 OM SF'] = (col(lambda x: x['om_sf']), p4[kind]['OM'][3])
    checks[f'{label} | OM blue = p4 OM VACANT'] = (col(lambda x: x['om_vac']), p4[kind]['OM'][2])
    checks[f'{label} | CAT + CAT-POOL = p4 reserved VACANT'] = (
        col(lambda x: x['cat'] + x['pool']), sum(p4[kind][c][2] for c in CATS if c != 'OM'))
    checks[f'{label} | p4 reserved SF = 0'] = (sum(p4[kind][c][3] for c in CATS if c != 'OM'), 0)
    stored = sum(r['seats'] for r in rows if r['_kind'] == kind)
    checks[f'{label} | stored = p4 SEATS FOR 2R-OLC'] = (stored, t[4])
    checks[f'{label} | stored = {want}'] = (stored, want)
bad = {k: v for k, v in checks.items() if v[0] != v[1]}
for k, v in checks.items():
    print(('OK  ' if v[0] == v[1] else 'FAIL'), k, v[0], '|', v[1])
if bad:
    raise SystemExit(f'CHECKS FAILED: {bad}')

for i, r in enumerate(rows, 1):
    r['sl_no'] = i
    del r['_kind']
total = sum(r['seats'] for r in rows)
assert total == 51
by = collections.Counter()
for r in rows:
    by[('DNB' if r['course_name'].startswith('DNB') else 'Diploma', r['category'], r['category_code'])] += r['seats']
print('rows', len(rows), 'seats', total, '| hospitals', len({r['college_code'] for r in rows}), '|', dict(by))
print('lines printed', len(lines), '| lines with no Round 2 seat (not stored):',
      sum(1 for x in lines if not (x['om_sf'] + x['om_vac'] + x['cat'] + x['pool'])))
json.dump({'rows': rows, 'checks': checks}, open(OUT, 'w'), ensure_ascii=False, indent=0)

if os.environ.get('POST'):
    KEY = json.load(open(os.path.expanduser('~/.goocampus/news_ingest.json')))['key']
    BASE = 'https://goocampus-hr-portal-staging.onrender.com'
    src = json.load(urllib.request.urlopen(urllib.request.Request(
        BASE + '/api/pg/news-inbox/seatmatrix-dump?sources=1', headers={'X-News-Key': KEY, 'User-Agent': 'gc-tool'}),
        timeout=300))['rows']
    if any(s['counselling_body'] == BODY and s['academic_year'] == '2026-27' for s in src) and not os.environ.get('REPOST'):
        raise SystemExit(f'{BODY!r} already exists — not overwritten (REPOST=1 to re-post a corrected version)')
    p = {'body': BODY, 'year': '2026-27', 'section': 'state', 'authority_code': 'jk_bopee', 'sort_order': 2,
         'round_no': 2, 'list_type': 'vacancy', 'rows': rows,
         'source_file_name': 'J&K BOPEE Seat Matrix of NEET PG DNB Courses 2026 (Post-MBBS DNB + Post-MBBS Diploma), '
                             'Second Round of Online Counselling, V 2.0, 09-12-2026',
         'pdf_name': 'JKBOPEE_DNB2026_Seat_Matrix_Round2_2026-12-09.pdf', 'pdf_b64': base64.b64encode(data).decode(),
         'notes': f'Seats available for Round 2: 51 in-service seats (30 Post-MBBS DNB + 21 Post-MBBS Diploma) = Round 1 '
                  f'vacant (27 + 18) + Round 1 shortfall (3 + 3); OM / reserved as printed (reserved seats not split per '
                  f'category per line). Inbox 2540, archive doc 1302; sha256 {SHA}.'}
    req = urllib.request.Request(BASE + '/api/pg/seat-matrix/ingest', data=json.dumps(p).encode(),
                                 headers={'X-News-Key': KEY, 'Content-Type': 'application/json'})
    print(urllib.request.urlopen(req, timeout=600).read().decode()[:400])
