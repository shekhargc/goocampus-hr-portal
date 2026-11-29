"""Puducherry (CENTAC) PG Medical 2026-27 — "Seat Matrix for Additional seats" (Health Secretariat letter No.
27209/Health/H5/2026-27 dt 28.11.2026 to CENTAC, inbox 2053, 3 pages, scanned). Every number is hard-coded from the page
images (as puducherry.py) and checked against every printed total; the PDF is pinned by SHA-256.

  p1  covering letter
  p2  "Seat Sharing of Private Medical Colleges": per course — Overall Govt Quota | PIMS Total Govt Management |
      SMVMC Total Govt Management | IGMCRI Total Govt AIQ, TOTAL A (clinical) / B (non-clinical) / GRAND, and the footer
      Total 44+36+10 = 90, Govt 22+18+5 = 45, Management 22+18 = 40, AIQ 5.
  p3  Government-quota category matrix per course × college (GEN OBC MBC SC BCM EBC ST BT vertical; FF PH EXM MSP
      horizontal — inside the vertical seats, they add none), clinical TOTAL 43, non-clinical TOTAL 2, horizontal box
      45 seats: FF 2, PH 2, EXM 1, MSP 0.
  SVMC (Sri Venkateswaraa) is NOT in this matrix (note: interim stay, Madras High Court W.P. 46350/2026).

Stored (as puducherry.py): Government Quota per category, Management Quota (PIMS, SMVMC; category OPEN); IGMCRI's 5 AIQ
seats are MCC's (checked, not stored) → 85 seats. Body "Puducherry — Round 2 — State Counselling" (round_no 2,
list_type additional; every seat is new in Round 2). Names / quota spellings / 2025 bridge exactly as puducherry.py.
    /usr/bin/python3 tools/seat_matrix/puducherry_added_r2.py <added.pdf> <cutoffs2025.json> <out.json>
"""
import collections, hashlib, json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
from common import load_cuts, build, report

if len(sys.argv) != 4:
    raise SystemExit(__doc__)
PDF, CUTS, OUT = sys.argv[1:4]
PIN = '62561520210751f8'          # first 16 hex of the SHA-256 of inbox 2053
got = hashlib.sha256(open(PDF, 'rb').read()).hexdigest()
if not got.startswith(PIN):
    raise SystemExit(f'{PDF}: SHA-256 {got[:16]} is not the pinned file (inbox 2053) — re-check the pages')

COLLEGES = {'PIMS': ('Puducherry Institute of Medical Sciences, Puducherry', 'Management Quota'),
            'SMVMC': ('Sri Manakula Vinayagar Medical College & Hospital, Puducherry', 'Management Quota'),
            'IGMCRI': ('Indira Gandhi Medical College and Research Institute, Puducherry', None)}   # 2nd = AIQ (MCC)
COURSES = {'Anes': 'MD - Anaesthesiology', 'DVL': 'MD - Dermatology', 'EM': 'MD - Emergency Medicine',
           'ENT': 'MS - ENT (Otorhinolaryngology)', 'GM': 'MD - General Medicine', 'GS': 'MS - General Surgery',
           'OBG': 'MS - Obstetrics and Gynaecology', 'Oph': 'MS - Ophthalmology', 'Ortho': 'MS - Orthopaedics',
           'Paed': 'MD - Paediatrics', 'Psy': 'MD - Psychiatry', 'RD': 'MD - Radio-Diagnosis',
           'Resp': 'MD - Respiratory Medicine',
           'CM': 'MD - Social & Preventive Medicine / Community Medicine', 'Pharm': 'MD - Pharmacology'}
NONCLIN = {'CM', 'Pharm'}

# ---- p2: course: overall govt | PIMS T G M | SMVMC T G M | IGMCRI T G AIQ
P2 = [('Anes', '7 | 4 2 2 | 4 2 2 | 6 3 3'), ('DVL', '4 | 2 1 1 | 4 2 2 | 2 1 1'), ('EM', '2 | 3 2 1 | 0 0 0 | 0 0 0'),
      ('ENT', '3 | 2 1 1 | 4 2 2 | 0 0 0'), ('GM', '4 | 4 2 2 | 4 2 2 | 0 0 0'), ('GS', '2 | 4 2 2 | 0 0 0 | 0 0 0'),
      ('OBG', '4 | 4 2 2 | 4 2 2 | 0 0 0'), ('Oph', '1 | 2 1 1 | 0 0 0 | 0 0 0'), ('Ortho', '4 | 4 2 2 | 4 2 2 | 0 0 0'),
      ('Paed', '5 | 4 2 2 | 4 2 2 | 2 1 1'), ('Psy', '1 | 2 1 1 | 0 0 0 | 0 0 0'), ('RD', '4 | 4 2 2 | 4 2 2 | 0 0 0'),
      ('Resp', '2 | 1 0 1 | 4 2 2 | 0 0 0'),
      ('CM', '1 | 2 1 1 | 0 0 0 | 0 0 0'), ('Pharm', '1 | 2 1 1 | 0 0 0 | 0 0 0')]
P2_TOTALS = {'A': '43 | 40 20 20 | 36 18 18 | 10 5 5', 'B': '2 | 4 2 2 | 0 0 0 | 0 0 0',
             'GRAND': '45 | 44 22 22 | 36 18 18 | 10 5 5'}
FOOTER = {'total': (44 + 36 + 10, 90), 'govt': (22 + 18 + 5, 45), 'management': (22 + 18, 40), 'aiq': (5, 5)}

# ---- p3: (course (N printed), college, total, {category: seats}, {horizontal: seats})
VCATS = ['GEN', 'OBC', 'MBC', 'SC', 'BCM', 'EBC', 'ST', 'BT']
HCATS = ['FF', 'PH', 'EXM', 'MSP']
P3 = [('DVL', 4, 'IGMCRI', 1, {'SC': 1}, {}), ('DVL', 4, 'PIMS', 1, {'OBC': 1}, {}),
      ('DVL', 4, 'SMVMC', 2, {'OBC': 1, 'SC': 1}, {}),
      ('EM', 2, 'PIMS', 2, {'GEN': 1, 'SC': 1}, {}),
      ('ENT', 3, 'PIMS', 1, {'GEN': 1}, {}), ('ENT', 3, 'SMVMC', 2, {'GEN': 1, 'MBC': 1}, {'FF': 1}),
      ('GM', 4, 'PIMS', 2, {'OBC': 1, 'SC': 1}, {}), ('GM', 4, 'SMVMC', 2, {'GEN': 1, 'OBC': 1}, {}),
      ('GS', 2, 'PIMS', 2, {'GEN': 1, 'SC': 1}, {}),
      ('OBG', 4, 'PIMS', 2, {'GEN': 1, 'MBC': 1}, {'PH': 1}), ('OBG', 4, 'SMVMC', 2, {'GEN': 2}, {}),
      ('Oph', 1, 'PIMS', 1, {'MBC': 1}, {}),
      ('Ortho', 4, 'PIMS', 2, {'GEN': 1, 'EBC': 1}, {'FF': 1}), ('Ortho', 4, 'SMVMC', 2, {'GEN': 1, 'SC': 1}, {'PH': 1}),
      ('Paed', 5, 'IGMCRI', 1, {'GEN': 1}, {}), ('Paed', 5, 'PIMS', 2, {'GEN': 2}, {}),
      ('Paed', 5, 'SMVMC', 2, {'GEN': 1, 'BCM': 1}, {}),
      ('Psy', 1, 'PIMS', 1, {'GEN': 1}, {}),
      ('RD', 4, 'PIMS', 2, {'GEN': 1, 'OBC': 1}, {}), ('RD', 4, 'SMVMC', 2, {'GEN': 2}, {}),
      ('Resp', 2, 'SMVMC', 2, {'GEN': 1, 'MBC': 1}, {'EXM': 1}),
      ('Anes', 7, 'IGMCRI', 3, {'GEN': 2, 'MBC': 1}, {}), ('Anes', 7, 'PIMS', 2, {'GEN': 1, 'MBC': 1}, {}),
      ('Anes', 7, 'SMVMC', 2, {'MBC': 1, 'SC': 1}, {}),
      ('CM', 1, 'PIMS', 1, {'GEN': 1}, {}), ('Pharm', 1, 'PIMS', 1, {'MBC': 1}, {})]
P3_TOTALS = {'clinical': (43, [22, 5, 7, 7, 1, 1, 0, 0], [2, 2, 1, 0]),
             'non-clinical': (2, [1, 0, 1, 0, 0, 0, 0, 0], [0, 0, 0, 0])}
HORIZ_BOX = {'FF': 2, 'PH': 2, 'EXM': 1, 'MSP': 0}     # of 45 Govt seats

nums = lambda s: [int(x) for x in s.replace('|', ' ').split()]
checks, rows = {}, []
p2 = {}
for course, s in P2:
    v = nums(s)
    overall, (pt, pg, pm), (st, sg, sm), (it, ig, ia) = v[0], v[1:4], v[4:7], v[7:10]
    for name, t, a, b in (('PIMS', pt, pg, pm), ('SMVMC', st, sg, sm), ('IGMCRI', it, ig, ia)):
        if t != a + b:
            raise SystemExit(f'p2 {course} {name}: total {t} != {a} + {b}')
    if overall != pg + sg + ig:
        raise SystemExit(f'p2 {course}: overall govt {overall} != {pg} + {sg} + {ig}')
    p2[course] = {'PIMS': (pt, pg, pm), 'SMVMC': (st, sg, sm), 'IGMCRI': (it, ig, ia), 'overall': overall}
for blk, s in P2_TOTALS.items():
    cs = [c for c in p2 if blk == 'GRAND' or (c in NONCLIN) == (blk == 'B')]
    got = [sum(p2[c]['overall'] for c in cs)] + [sum(p2[c][k][i] for c in cs) for k in ('PIMS', 'SMVMC', 'IGMCRI')
                                                 for i in range(3)]
    checks[f'p2 TOTAL {blk}'] = (got, nums(s))
for k, (a, b) in FOOTER.items():
    checks[f'p2 footer {k}'] = (a, b)
checks['p2 footer total = GRAND'] = (sum(p2[c][k][0] for c in p2 for k in ('PIMS', 'SMVMC', 'IGMCRI')), 90)

acc = {b: ([0] * 8, [0] * 4) for b in P3_TOTALS}
per_course, seen = collections.Counter(), set()
for course, n_course, col, n, v, h in P3:
    if sum(v.values()) != n:
        raise SystemExit(f'p3 {course} {col}: categories {sum(v.values())} != {n}')
    if sum(h.values()) > n:
        raise SystemExit(f'p3 {course} {col}: more horizontal than seats')
    if p2[course][col][1] != n:
        raise SystemExit(f'p3 {course} {col}: govt {n} != p2 {p2[course][col][1]}')
    if p2[course]['overall'] != n_course:
        raise SystemExit(f'p3 {course}: ({n_course}) != p2 overall {p2[course]["overall"]}')
    per_course[course] += n
    seen.add((course, col))
    blk = 'non-clinical' if course in NONCLIN else 'clinical'
    for i, c in enumerate(VCATS):
        acc[blk][0][i] += v.get(c, 0)
    for i, c in enumerate(HCATS):
        acc[blk][1][i] += h.get(c, 0)
    for c, m in v.items():
        rows.append({'college': COLLEGES[col][0], 'course': COURSES[course], 'quota': 'Government Quota',
                     'seats': m, 'section': 'mdms', 'category': c})
for c in p2:
    if per_course[c] != p2[c]['overall']:
        raise SystemExit(f'p3 {c}: colleges add to {per_course[c]}, p2 overall {p2[c]["overall"]}')
miss = [(c, k) for c in p2 for k in COLLEGES if p2[c][k][1] and (c, k) not in seen]
if miss:
    raise SystemExit(f'p2 govt seats with no p3 line: {miss}')
for blk, (n, vt, ht) in P3_TOTALS.items():
    checks[f'p3 {blk} TOTAL ({n}) vertical'] = (acc[blk][0], vt)
    checks[f'p3 {blk} TOTAL ({n}) horizontal'] = (acc[blk][1], ht)
    checks[f'p3 {blk} = ({n})'] = (sum(acc[blk][0]), n)
for i, hc in enumerate(HCATS):
    checks[f'horizontal box {hc} (of 45)'] = (acc['clinical'][1][i] + acc['non-clinical'][1][i], HORIZ_BOX[hc])

for course in p2:                                       # management (PIMS, SMVMC): no category printed → OPEN
    for k in ('PIMS', 'SMVMC'):
        m = p2[course][k][2]
        if m:
            rows.append({'college': COLLEGES[k][0], 'course': COURSES[course], 'quota': COLLEGES[k][1],
                         'seats': m, 'section': 'mdms', 'category': 'OPEN'})
checks['stored seats (90 − 5 AIQ)'] = (sum(x['seats'] for x in rows), 85)

cuts = load_cuts(CUTS, 'Puducherry')
UCAT = {'GEN': 'UGE', 'OBC': 'UOB', 'MBC': 'UMB', 'SC': 'USC', 'BCM': 'UBM', 'EBC': 'UEB', 'ST': 'UST', 'BT': 'UBT'}
fam = {'Government Quota': ('Government Quota$',), 'Management Quota': ('Management Quota$',)}
cat = lambda x: ('AGE', 'UGE') if x['category'] == 'OPEN' else (UCAT[x['category']], 'UGE')
out = build(rows, cuts, 'Puducherry', 'PY', lambda q: fam[q], cat)
for r in out:
    r['new_in_round'] = r['seats']
json.dump({'rows': out, 'checks': checks}, open(OUT, 'w'), ensure_ascii=False, indent=0)
report(out, checks)
for k, (name, _) in COLLEGES.items():
    print(f'   {k}: {sum(r["seats"] for r in out if r["college_name"] == name)} seats,',
          {q: sum(r['seats'] for r in out if r['college_name'] == name and r['quota'] == q)
           for q in sorted({r['quota'] for r in out if r['college_name'] == name})})
