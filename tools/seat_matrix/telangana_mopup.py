"""Telangana KNRUHS "MEDICAL PG DEGREE DIPLOMA ADMISSIONS UNDER COMPETENT AUTHORITY QUOTA FOR THE AY 2026-27 —
VACANCIES FOR MOP UP PHASE OF COUNSELLING" (10.12.2026, inbox 2543, 8 pages, text layer; file title
"Vacancies_for_P3") → seat rows for a SEPARATE body "Telangana — In-Service Mop-Up — State Counselling"
(round_no 3, list_type vacancy). This mop-up is for in-service candidates only (news 698: in-service mop-up web
options 10–11 Dec): every printed line is FEE 'S'. The Round 1 and Round 2 bodies are never touched.

Same code-based layout as the Phase 2 list (tools/seat_matrix/telangana_round2.py): header "COLL CRS FEE SPCAT" +
24 category columns, one line per college × course × FEE (S/NS) × SPCAT (blank or PHO), 24 whole numbers.
College / course codes = KNRUHS allotment-list codes (COLLEGES / COURSES read from tools/results/telangana.py, which
now names AIMD = Arundathi Institute of Medical Sciences, Dundigal). Quota / category wording and the 2025 cut-off
bridge are exactly the Round 1 / Round 2 readers'. A zero is not a seat. The Round 2 body dump is read only for an
informational compare (lines not on the Phase 2 vacancy list = seats freed after Phase 2).
Strict: unknown code, a line without 24 numbers, a repeated line, a missing title/date → SystemExit. With --expect-fee S
any NS line stops the run (the body name says in-service).
    /usr/bin/python3 tools/seat_matrix/telangana_mopup.py <mopup.pdf> <round2_body_dump.json> <cutoffs2025.json> <out.json>
"""
import ast, collections, hashlib, json, os, re, sys
import fitz

if len(sys.argv) != 5:
    raise SystemExit(__doc__)
PDF, R2, CUTS, OUT = sys.argv[1:5]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import load_cuts, build, report


def _literal(name):
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'results', 'telangana.py')).read()
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', None) == name:
            return ast.literal_eval(node.value)
    raise SystemExit(f'{name} not found')


COLLEGES, COURSES = _literal('COLLEGES'), _literal('COURSES')
COLS = 'OCG OCF SC1G SC1F SC2G SC2F SC3G SC3F STG STF BCAG BCAF BCBG BCBF BCCG BCCF BCDG BCDF BCEG BCEF MING MINF BCPG BCPF'.split()
HEADER = ['COLL', 'CRS', 'FEE', 'SPCAT'] + COLS
TITLE = ['KALOJI NARAYANA RAO UNIVERSITY OF HEALTH SCIENCES, TELANGANA',
         'MEDICAL PG DEGREE DIPLOMA ADMISSIONS UNDER COMPETENT AUTHORITY QUOTA FOR THE AY 2026-27',
         'VACANCIES FOR MOP UP PHASE OF COUNSELLING']
SIGN = ['Sd/-', 'REGISTRAR']
DATE = re.compile(r'DATE:\s*(\d{2})\.(\d{2})\.(\d{4})')


def cat(col, pho):           # same wording as telangana.py / telangana_round2.py
    if col in ('MING', 'MINF'):
        c = 'MIN-' + ('GEN' if col == 'MING' else 'FEM') + '-MSM'
    elif col in ('BCPG', 'BCPF'):
        c = 'BC-POOL' if col == 'BCPG' else 'BC-POOL-FEM'
    else:
        m = re.fullmatch(r'(OC|SC[1-3]|ST|BC[A-E])([GF])', col)
        c = ('OPEN' if m.group(1) == 'OC' else m.group(1)) + '-' + ('GEN' if m.group(2) == 'G' else 'FEM')
    return c + ('-PHO' if pho else '')


text = '\n'.join(p.get_text() for p in fitz.open(PDF))
for t in TITLE + SIGN:
    if text.count(t) != 1:
        raise SystemExit(f'title/sign line {t!r} printed {text.count(t)} times (expected once)')
    text = text.replace(t, ' ')
dates = DATE.findall(text)
if len(dates) != 1:
    raise SystemExit(f'expected one DATE line, found {dates}')
published = '-'.join(reversed(dates[0]))
text = DATE.sub(' ', text)
toks = text.split()
lines, i, headers = [], 0, 0
while i < len(toks):
    if toks[i:i + len(HEADER)] == HEADER:
        headers += 1; i += len(HEADER); continue
    coll, crs, fee = toks[i], toks[i + 1], toks[i + 2]
    if coll not in COLLEGES: raise SystemExit(f'unknown college code {coll!r} (token {i})')
    if crs not in COURSES: raise SystemExit(f'unknown course code {crs!r} at {coll}')
    if fee not in ('S', 'NS'): raise SystemExit(f'FEE {fee!r} at {coll} {crs}')
    j = i + 3
    pho = toks[j] == 'PHO'
    if pho: j += 1
    nums = toks[j:j + 24]
    if len(nums) != 24 or not all(n.isdigit() for n in nums): raise SystemExit(f'bad numbers at {coll} {crs} {fee}')
    lines.append((coll, crs, fee, pho, [int(n) for n in nums]))
    i = j + 24
pages = fitz.open(PDF).page_count
if headers != pages: raise SystemExit(f'{headers} header lines on {pages} pages')
key = collections.Counter((l[0], l[1], l[2], l[3]) for l in lines)
dup = [k for k, n in key.items() if n > 1]
if dup: raise SystemExit(f'repeated lines {dup[:5]}')
fees = collections.Counter(l[2] for l in lines)
if set(fees) != {'S'}:
    raise SystemExit(f'non-service lines present {dict(fees)} — this is not an in-service-only list; rename the body')
zero_lines = [l[:4] for l in lines if not any(l[4])]

r2 = json.load(open(R2))['rows']
R2K = {(x['college_name'], x['course_name'], x['quota'], x['category']): int(x['seats']) for x in r2}
rows, not_r2, over = [], [], []
for coll, crs, fee, pho, nums in lines:
    for col, n in zip(COLS, nums):
        if not n: continue
        minority = col.startswith('MIN')
        quota = ('State Quota' if fee == 'NS' else 'In-service Quota') + (' (Muslim Minority)' if minority else '')
        x = {'college': COLLEGES[coll], 'course': COURSES[crs][1], 'quota': quota, 'seats': n, 'section': COURSES[crs][2],
             'category': cat(col, pho),
             'category_code': ('MIN' if minority else col[:-1]) + ('_PH' if pho else '') + '_' + col[-1]}
        k = (x['college'], x['course'], quota, x['category'])
        if k not in R2K: not_r2.append(k + (n,))
        elif n > R2K[k]: over.append(k + (n, R2K[k]))
        rows.append(x)

FAMILY = {'State Quota': ('Govt Quota - Non Service-Local$',), 'In-service Quota': ('Govt Quota - Service-Local$',),
          'State Quota (Muslim Minority)': ('Govt Quota - Non Service-Local$',),
          'In-service Quota (Muslim Minority)': ('Govt Quota - Service-Local$',)}


def cat_match(x):            # same fallbacks as tools/seat_matrix/telangana.py
    c = x['category']
    if c.startswith('BC-POOL'):
        return ('OPEN-GEN',)
    if c.startswith('MIN-'):
        return tuple(dict.fromkeys((c, c.replace('-PHO', ''), c.replace('FEM', 'GEN').replace('-PHO', ''))))
    base, sex = c.split('-')[0], c.split('-')[1]
    return tuple(dict.fromkeys((c, f'{base}-{sex}', f'{base}-GEN', f'OPEN-{sex}', 'OPEN-GEN')))


cuts = load_cuts(CUTS, 'Telangana')
out = build(rows, cuts, 'Telangana', 'TS', lambda q: FAMILY[q], cat_match)
for o, x in zip(out, rows):
    o['category_code'] = x['category_code']; o['new_in_round'] = 0
r2_service = sum(int(x['seats']) for x in r2 if x['quota'].startswith('In-service'))
checks = {'published_on': published, 'pages': pages, 'lines': len(lines), 'fee': dict(fees), 'pho_lines': sum(l[3] for l in lines),
          'all_zero_lines': zero_lines, 'printed_numbers': len(lines) * 24,
          'not_on_round2_list': len(not_r2), 'not_on_round2_list_seats': sum(k[-1] for k in not_r2),
          'more_than_round2': over, 'round2_in_service_seats': r2_service}
json.dump({'rows': out, 'checks': checks, 'sha256': hashlib.sha256(open(PDF, 'rb').read()).hexdigest()},
          open(OUT, 'w'), ensure_ascii=False, indent=0)
report(out, {})
q = collections.Counter(); sec = collections.Counter()
for r in out: q[r['quota']] += r['seats']; sec[r['section']] += r['seats']
print('published', published, '| lines', len(lines), '| rows', len(out), '| seats', sum(r['seats'] for r in out),
      '| colleges', len({r['college_name'] for r in out}), dict(q), dict(sec))
print('all-zero lines:', len(zero_lines), '| not on the Phase 2 list:', checks['not_on_round2_list'], 'lines /',
      checks['not_on_round2_list_seats'], 'seats | over Phase 2:', len(over), '| Phase 2 in-service seats:', r2_service)
