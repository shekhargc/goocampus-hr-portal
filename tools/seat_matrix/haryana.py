"""Haryana (DMER Haryana / UHSR, authority `dmer_hr`) NEET-PG 2026 seat matrix → rows for POST /api/pg/seat-matrix/ingest.

Sources (counselling-portal notice feed, archived in our News Inbox, source dmer_hr_pg):
  --round 1 : "Tentative seat matrix for round-1 …" (ADMINMD12-FinalSeatMatrixPG.pdf, 11-11-2026) — 757 seats
              → body "Haryana — State Counselling"
  --round 2 : "Tentative seat matrix for round-2 … as on 23-11-2026 4:30 PM" (ADMINMD12-Vacant_Seat_Matrix_MD_Round_2)
              → body "Haryana — Round 2 — State Counselling" (round_no 2, list_type vacancy; Round 1 body untouched)
One table on every page: College Name | Course Name | 45 category columns (the same codes the allotment lists print:
BCA … UR PWD, Mgmt, Minority, NRI) | Total. College / course / category → the SAME maps as tools/results/haryana.py
(read with ast, so both stay in step): standard college = 2025 Haryana cut-off institute, course = approved name,
quota + category in the 2025 spellings (Mgmt → Management Quota / MNG, Minority, NRI, State / Private Quota[-Inservice],
DNB Quota). Post-MBBS DNB and Post-MBBS diploma lines → section dnb (as the results ingest files them).
Checks (stop on failure): heading row, every line's categories add to its Total, the printed grand Total row (round 1)
per category, every name known. Bridge to the 2025 cut-offs with common.build().
Round 2: new_in_round = seats of a college + course + quota the Round 1 body does not have.
Run with /usr/bin/python3:  haryana.py <matrix.pdf> <cutoffs2025.json> <out.json> --round 1|2 [--r1 <round1_out.json>]"""
import ast, collections, json, os, re, sys
import fitz
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import load_cuts, build, report

args = sys.argv[1:]
opt = {'--round': '1', '--r1': ''}
for f in ('--round', '--r1'):
    if f in args:
        i = args.index(f); opt[f] = args[i + 1]; del args[i:i + 2]
if len(args) != 3:
    raise SystemExit(__doc__)
PDF, CUTS, OUT = args
RND = int(opt['--round'])
HERE = os.path.dirname(os.path.abspath(__file__))
_src = ast.parse(open(os.path.join(HERE, '..', 'results', 'haryana.py')).read())
_lit = {t.id: ast.literal_eval(n.value) for n in _src.body if isinstance(n, ast.Assign)
        for t in n.targets if isinstance(t, ast.Name) and t.id in ('COLLEGES', 'COURSES', 'CAT_TOKENS')}
COLLEGES, COURSES, CAT_TOKENS = _lit['COLLEGES'], _lit['COURSES'], _lit['CAT_TOKENS']
cl = lambda s: re.sub(r'\s+', ' ', (s or '').replace('\n', ' ')).strip()


def quota_cat(college, course, cat):
    if course.startswith('Post MBBS DNB'):       # Post-MBBS diplomas keep State Quota, as the allotment lists
        q = 'DNB Quota'
    elif cat == 'Mgmt':
        return 'Management Quota', 'MNG'
    elif cat == 'Minority':
        return 'Minority Quota', 'Minority'
    elif cat == 'NRI':
        return 'NRI Quota', 'NRI'
    else:
        q = None
    toks = cat.split()
    if any(t not in CAT_TOKENS for t in toks):
        raise SystemExit(f'unknown category column {cat!r}')
    if q is None:
        govt = COLLEGES[college][1] == 'Government Institute'
        q = ('State Quota' if govt else 'Private Quota') + ('-Inservice' if 'IS' in toks else '')
    return q, '-'.join('PH' if t == 'PWD' else t for t in toks)


doc = fitz.open(PDF)
head, lines, printed_total = None, [], None
for pno, page in enumerate(doc, 1):
    for t in page.find_tables().tables:
        for r in t.extract():
            r = [cl(x) for x in r]
            if r[0] == 'College Name':
                if head and r != head:
                    raise SystemExit(f'p{pno}: heading changed')
                head = r
                continue
            if 'Total' in r[:2] and not r[1].startswith(('MD', 'MS', 'Post')):
                printed_total = [x for x in r if x.isdigit()]
                continue
            if head and len(r) == len(head) and r[1] and all(x.isdigit() for x in r[2:]):
                lines.append(r)
if not head or head[1] != 'Course Name' or head[-1] != 'Total':
    raise SystemExit('table heading not found / changed')
cats = head[2:-1]
rows, unknown = [], collections.Counter()
for r in lines:
    if sum(int(x) for x in r[2:-1]) != int(r[-1]):
        raise SystemExit(f'{r[0]} | {r[1]}: categories do not add to the Total')
    if r[0] not in COLLEGES:
        unknown['college: ' + r[0]] += 1; continue
    if r[1] not in COURSES:
        unknown['course: ' + r[1]] += 1; continue
    for c, n in zip(cats, r[2:-1]):
        if int(n):
            q, cat = quota_cat(r[0], r[1], c)
            rows.append({'college': COLLEGES[r[0]][0], 'course': COURSES[r[1]], 'quota': q, 'category': cat,
                         'seats': int(n), 'section': 'dnb' if r[1].startswith('Post MBBS') else 'mdms',
                         'institute_type': COLLEGES[r[0]][1]})
if unknown:
    raise SystemExit('NOT IN THE MAPS:\n  ' + '\n  '.join(f'{k} x{v}' for k, v in sorted(unknown.items())))
checks = {'seats = sum of line Totals': (sum(x['seats'] for x in rows), sum(int(r[-1]) for r in lines))}
if printed_total is not None:
    col = [sum(int(r[i]) for r in lines) for i in range(2, len(head))]
    checks['grand Total row = column sums'] = (col, [int(x) for x in printed_total])
    checks['TOTAL'] = (sum(x['seats'] for x in rows), int(printed_total[-1]))
elif RND == 1:
    raise SystemExit('round 1 matrix has no printed grand Total row')

cuts = load_cuts(CUTS, 'Haryana')
def family(q):
    if q == 'DNB Quota':
        return ('State Quota$',)
    if q.endswith('-Inservice'):
        return (q + '$',)
    return (q + '$',)
out = build(rows, cuts, 'Haryana', 'HR', family,
            lambda x: (x['category'],) if x['category'] not in ('MNG', 'NRI', 'Minority') else (x['category'],))
if RND == 2 and opt['--r1']:
    r1 = json.load(open(opt['--r1']))['rows']
    have = {(x['college_name'], x['course_name'], x['quota']) for x in r1}
    for o in out:
        o['new_in_round'] = 0 if (o['college_name'], o['course_name'], o['quota']) in have else o['seats']
json.dump({'rows': out, 'checks': checks}, open(OUT, 'w'), ensure_ascii=False, indent=0)
report(out, checks)
print('by section', dict(collections.Counter(r['section'] for r in out)),
      {s: sum(r['seats'] for r in out if r['section'] == s) for s in ('mdms', 'dnb')})
if RND == 2 and opt['--r1']:
    print('new_in_round', sum(o.get('new_in_round', 0) for o in out),
          sorted({(o['college_name'][:40], o['course_name']) for o in out if o.get('new_in_round')}))
