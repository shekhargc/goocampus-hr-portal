"""Rajasthan NEET PG 2026 — "Round - 3 Provisional Seat Matrix for Rajasthan NEET PG 2026 Counselling for PG (MD/MS)
Seats of Sudha Medical College 12.12.2026" (RUHS / SMS Medical College, 1 page, text layer, inbox 2555, news 707)
→ rows for a SEPARATE body "Rajasthan — Added seats (Round 3) — State Counselling" (authority `ruhs`, round_no 3,
list_type 'additional' — like Kerala's added-seats body, never read as a "seats left" vacancy list). Every seat is
new in Round 3 (new_in_round = seats). The Round 1 / 2 / 3 bodies are never touched: the 04.12.2026 Round 3 vacancy
body (rajasthan_round3.py, 1,591 seats) stays as published; these 44 seats come on top of it.

Table: S.No | course | Sudha Medical College, Kota: AI / State / Mgmt / Total | Total PG seats in Pvt colleges |
AI Nature / State / Mgmt seats (all private colleges) | Total PG seats in Govt+Society+RUHS+Pvt colleges.
Course S.No + wording are checked against rajasthan.py (COURSES / RAW_KEY, ast). Quotas as the Round 3 private
colleges: AI → All India Quota, State → State Quota, Mgmt → Management Quota; institute type Private Institute (page:
"College Type Private"). College = the College Database name "Sudha Medical College and Hospital, Kota" (medical,
private, RUHS; not in the 2025 cut-offs — new college, est. 2024).
Checks (stop on failure): sha256, title + date, S.No 1-32, every line AI + State + Mgmt = Total, every column = the
printed 'Total Seats' row (15 / 22 / 7 / 44), and the all-college columns = the stored Round 3 body + Sudha:
per course private total / AI / State / Mgmt (private colleges of the Round 3 body) and Govt+Society+RUHS+Pvt total
(all MD/MS rows of the Round 3 body).
    /usr/bin/python3 tools/seat_matrix/rajasthan_added_r3.py <sudha_r3.pdf> <round3_rows.json> <cutoffs2025.json> <out.json>
"""
import ast, collections, hashlib, json, os, re, sys
import fitz
sys.path.insert(0, os.path.dirname(__file__))
from common import college_code

if len(sys.argv) != 5:
    raise SystemExit(__doc__)
PDF, R3, CUTS, OUT = sys.argv[1:5]
SHA = '6ff42f9e5e54ff3f6d1c8d7f0bcec3dd1b34ace54aa4b200debdfb4f0a45e04c'
if hashlib.sha256(open(PDF, 'rb').read()).hexdigest() != SHA:
    raise SystemExit('PDF changed (sha256) — re-check the file')
_src = ast.parse(open(os.path.join(os.path.dirname(__file__), 'rajasthan.py')).read())
_lit = {t.id: ast.literal_eval(n.value) for n in _src.body if isinstance(n, ast.Assign)
        for t in n.targets if isinstance(t, ast.Name) and t.id in ('COURSES', 'RAW_KEY')}
COURSES, RAW_KEY = _lit['COURSES'], _lit['RAW_KEY']
COLLEGE = 'Sudha Medical College and Hospital, Kota'
clean = lambda s: re.sub(r'\s+', ' ', (s or '').replace('\n', ' ')).strip()


def num(s):
    s = clean(s)
    if not s.isdigit():
        raise SystemExit(f'not a number: {s!r}')
    return int(s)


d = fitz.open(PDF)
if d.page_count != 1:
    raise SystemExit('expected 1 page')
t = d[0].find_tables().tables[0].extract()
title = clean(t[0][1])
if title != ('Round - 3 Provisional Seat Matrix for Rajasthan NEET PG 2026 Counselling for PG (MD/MS) Seats of '
             'Sudha Medical College 12.12.2026'):
    raise SystemExit(f'title: {title!r}')
if clean(t[1][1]) != 'College Type Private' or clean(t[2][2]) != 'Sudha Medical College, Kota':
    raise SystemExit('college type / name heading')
if [clean(x) for x in t[3][2:10]] != ['Al', 'State', 'Mgmt', 'Total Seats', '', 'AI Nature Seats', 'State Seats', 'Mgmt Seats']:
    raise SystemExit(f'sub-headings {t[3]}')
rows, printed, snos, col, total_row = [], {}, [], collections.Counter(), None
QUOTAS = [(2, 'All India Quota'), (3, 'State Quota'), (4, 'Management Quota')]
for r in t[5:]:
    if not clean(r[0]).isdigit():
        if clean(r[1]) == 'Total Seats':
            total_row = [num(x) for x in r[2:11]]
        continue
    sno = int(clean(r[0])); snos.append(sno)
    if RAW_KEY[sno] not in clean(r[1]).upper().replace('E.N.T.', 'E.N.T'):
        raise SystemExit(f'course mismatch at S.No {sno}: {r[1]!r}')
    v = [num(x) for x in r[2:11]]
    if v[0] + v[1] + v[2] != v[3]:
        raise SystemExit(f'S.No {sno}: AI + State + Mgmt != Total')
    if v[5] + v[6] + v[7] != v[4]:
        raise SystemExit(f'S.No {sno}: private AI + State + Mgmt != private total')
    for i in range(9):
        col[i] += v[i]
    printed[COURSES[sno]] = v
    for ci, q in QUOTAS:
        if v[ci - 2]:
            rows.append({'college': COLLEGE, 'course': COURSES[sno], 'quota': q, 'seats': v[ci - 2]})
if snos != list(range(1, 33)):
    raise SystemExit(f'S.No {snos}')
if total_row is None or total_row != [col[i] for i in range(9)]:
    raise SystemExit(f'Total Seats row {total_row} != columns {[col[i] for i in range(9)]}')
checks = {'Sudha AI / State / Mgmt / Total = Total Seats row': ([col[i] for i in range(4)], total_row[:4]),
          'Sudha seats stored': (sum(r['seats'] for r in rows), total_row[3])}

# cross-check with the stored Round 3 body: private colleges (+ Sudha) and all MD/MS (+ Sudha) per course
r3 = json.load(open(R3))
r3 = r3['rows'] if isinstance(r3, dict) else r3
pv, allc = collections.defaultdict(collections.Counter), collections.Counter()
for x in r3:
    if x.get('section') not in (None, '', 'mdms'):
        continue
    allc[x['course_name']] += int(x['seats'])
    if x['quota'] in ('All India Quota', 'State Quota') or (x['quota'] == 'Management Quota' and x.get('institute_type') != 'Government Institute'):
        pv[x['course_name']][x['quota']] += int(x['seats'])
diff = []
for course, v in printed.items():
    p = pv[course]
    got = [sum(p.values()) + v[3], p['All India Quota'] + v[0], p['State Quota'] + v[1], p['Management Quota'] + v[2],
           allc[course] + v[3]]
    want = [v[4], v[5], v[6], v[7], v[8]]
    if got != want:
        diff.append((course, got, want))
checks['per-course all-college columns = Round 3 body + Sudha (courses differing)'] = (len(diff), 0)
checks['private total = Round 3 body private + Sudha'] = (sum(sum(pv[c].values()) for c in pv) + total_row[3], total_row[4])
checks['Govt+Society+RUHS+Pvt total = Round 3 MD/MS + Sudha'] = (sum(allc.values()) + total_row[3], total_row[8])
bad = {k: v for k, v in checks.items() if v[0] != v[1]}
if bad:
    for x in diff:
        print('   differs (course, [pvt total, AI, State, Mgmt, all] got / printed):', x)
    raise SystemExit(f'CHECKS FAILED: {bad}')

# 2025 bridge: Sudha has no 2025 cut-off (new college) — course linked when the course exists in the cut-offs
all_courses = {c['course'] for c in json.load(open(CUTS))['rows'] if c['course']}
out = []
for i, x in enumerate(rows, 1):
    out.append({'sl_no': i, 'college_code': college_code('RJ', x['college']), 'state': 'Rajasthan',
                'college_name': x['college'], 'category': '', 'course_name': x['course'], 'seats': x['seats'],
                'section': 'mdms', 'institute_type': 'Private Institute', 'quota': x['quota'], 'category_code': '',
                'course_code': '', 'cutoff_institute': '', 'cutoff_course': x['course'] if x['course'] in all_courses else '',
                'cutoff_quota': '', 'cutoff_category': '', 'has_cutoff': 0, 'new_reason': 'new_college',
                'cr_r1': None, 'cr_r2': None, 'cr_r3': None, 'cr_closing': None, 'cutoff_fee': None,
                'new_in_round': x['seats']})
json.dump({'rows': out, 'checks': checks}, open(OUT, 'w'), ensure_ascii=False, indent=0)
print('checks (parsed, printed):', json.dumps(checks, ensure_ascii=False))
print('rows', len(out), 'seats', sum(r['seats'] for r in out),
      'by quota', {q: sum(r['seats'] for r in out if r['quota'] == q) for q, _ in [(q, 0) for _, q in QUOTAS]})
for r in out:
    print(f'   {r["course_name"]:45} | {r["quota"]:16} | {r["seats"]}')
