"""Puducherry (CENTAC) PG Medical 2026-27 — "LIST OF VACANCIES IN PG MEDICAL COURSES AFTER ROUND 2)" (DATE 12-12-2026,
inbox 2549, 6 pages, text layer; page 6 blank) → rows for a SEPARATE body "Puducherry — Round 3 — State Counselling"
(authority `centac`, round_no 3, list_type 'vacancy' → superseded=2). The Round 1 ("Puducherry — State Counselling") and
Round 2 bodies are never touched.

  p1 IGMC&RI (Government Quota Seats), p2 PIMS (Government Quota Seats), p3 SRI MANAKULA VINAYAGAR (Government Quota
     Seats): Degree | Course Name | Quota GQ | GEN OBC MBC EBC BCM SC ST BT | Total | PWD FF ESM MSP
  p4 PIMS (Management Quota Seats), p5 SRI MANAKULA VINAYAGAR (Management Quota Seats): Degree | Course | MQ | Total
  Sri Venkateswaraa (SVMC, Telugu minority) is not printed. '-' = 0. No grand total is printed.
Stored as the earlier Puducherry bodies: Government Quota per vertical category (horizontal PWD / FF / ESM / MSP sit
inside the vertical seats and add none — counted only), Management Quota category OPEN. Names / courses = puducherry.py
(seat matrix) + the CENTAC branch spellings of tools/results/puducherry.py. cutoff_category is blanked (as the Round 2
vacancy body) so "seats left" shows GEN / SC … not the 2025 UGE codes; the 2025 closing rank stays.
new_in_round = max(0, Round 3 − the larger of the Round 1 / Round 2 seats of the same college + course + quota).
Checks (stop on failure): sha256, title + date on every page, one known section heading per page, column headings, every
GQ line's 8 categories = its Total, every line's course known, 5 sections in the expected order.
    /usr/bin/python3 tools/seat_matrix/puducherry_round3.py <vacancy.pdf> <round1_rows.json> <round2_rows.json> <cutoffs2025.json> <out.json>
"""
import collections, hashlib, json, os, re, sys
import fitz
sys.path.insert(0, os.path.dirname(__file__))
from common import load_cuts, build, report

if len(sys.argv) != 6:
    raise SystemExit(__doc__)
PDF, R1, R2, CUTS, OUT = sys.argv[1:6]
SHA = '953edbbc40b5e0b8605c5f9366eafb7c57d8a3298426f9dab1ea455ba72c25a9'
if hashlib.sha256(open(PDF, 'rb').read()).hexdigest() != SHA:
    raise SystemExit('PDF changed (sha256) — re-check the file')
TITLE = 'LIST OF VACANCIES IN PG MEDICAL COURSES AFTER ROUND 2)'
SECTIONS = [  # page heading -> (college, quota)
    ('IGMC&RI (Government Quota Seats)', 'Indira Gandhi Medical College and Research Institute, Puducherry', 'Government Quota'),
    ('PIMS (Government Quota Seats)', 'Puducherry Institute of Medical Sciences, Puducherry', 'Government Quota'),
    ('SRI MANAKULA VINAYAGAR (Government Quota Seats)', 'Sri Manakula Vinayagar Medical College & Hospital, Puducherry',
     'Government Quota'),
    ('PIMS (Management Quota Seats)', 'Puducherry Institute of Medical Sciences, Puducherry', 'Management Quota'),
    ('SRI MANAKULA VINAYAGAR (Management Quota Seats)', 'Sri Manakula Vinayagar Medical College & Hospital, Puducherry',
     'Management Quota')]
VCATS = ['GEN', 'OBC', 'MBC', 'EBC', 'BCM', 'SC', 'ST', 'BT']
HCATS = ['PWD', 'FF', 'ESM', 'MSP']
key = lambda s: re.sub(r'[^A-Z]', '', s.upper())
COURSES = {   # CENTAC branch spelling (letters only) -> approved course name (= tools/results/puducherry.py)
    'ANESTHESIOLOGY': 'MD - Anaesthesiology', 'DVLDERMATOLOGY': 'MD - Dermatology',
    'ENTOTORHINOLARYNGOLOGY': 'MS - ENT (Otorhinolaryngology)', 'GENERALMEDICINE': 'MD - General Medicine',
    'GENERALSURGERY': 'MS - General Surgery', 'OBSGYN': 'MS - Obstetrics and Gynaecology',
    'OPHTHALMOLOGY': 'MS - Ophthalmology', 'ORTHOPAEDICS': 'MS - Orthopaedics', 'PAEDIATRICS': 'MD - Paediatrics',
    'PSYCHIATRY': 'MD - Psychiatry', 'RADIODIAGNOSIS': 'MD - Radio-Diagnosis', 'EMERGENCYMEDICINE': 'MD - Emergency Medicine',
    'TBRESPIRATORYMEDICINEPULMONARYMEDICINETBCHESTDISEASE': 'MD - Respiratory Medicine',
    'ANATOMY': 'MD/MS - Anatomy', 'BIOCHEMISTRY': 'MD - Biochemistry',
    'COMMUNITYMEDICINE': 'MD - Social & Preventive Medicine / Community Medicine', 'FORENSICMEDICINE': 'MD - Forensic Medicine',
    'MICROBIOLOGY': 'MD - Microbiology', 'PATHOLOGY': 'MD - Pathology', 'PHARMACOLOGY': 'MD - Pharmacology',
    'PHYSIOLOGY': 'MD - Physiology'}
DEGREE = {'M.D': 'MD', 'M.S': 'MS'}


def val(s):
    s = s.strip()
    if s == '-':
        return 0
    if not s.isdigit():
        raise SystemExit(f'unexpected cell {s!r}')
    return int(s)


doc = fitz.open(PDF)
if doc.page_count != 6 or doc[5].get_text().strip():
    raise SystemExit('expected 5 pages of tables + a blank page 6')
rows, checks, horiz, horiz_zero_total, lines_read, zero_lines = [], {}, collections.Counter(), [], 0, 0
for pno in range(5):
    L = [x.strip() for x in doc[pno].get_text().split('\n') if x.strip()]
    if 'DATE : 12-12-2026' not in L or TITLE not in L:
        raise SystemExit(f'p{pno + 1}: title / date')
    head, college, quota = SECTIONS[pno]
    if head not in L:
        raise SystemExit(f'p{pno + 1}: section heading {head!r} missing')
    gq = quota == 'Government Quota'
    hdr = 'Quota ' + ' '.join(VCATS + ['Total'] + HCATS) if gq else 'Quota Total'
    hi = [i for i, x in enumerate(L) if ' '.join(x.split()) == hdr]
    if len(hi) != 1 or L[hi[0] - 1] != 'DegreeCourse Name':
        raise SystemExit(f'p{pno + 1}: column headings')
    i, n_page, seen = hi[0] + 1, 0, set()
    while i < len(L):
        deg = L[i]
        if deg not in DEGREE:
            raise SystemExit(f'p{pno + 1}: expected degree, got {deg!r}')
        i += 1
        name = []
        while True:
            x = L[i]; i += 1
            if x in ('GQ', 'MQ'):
                q = x; break
            if x.endswith('MQ') and not gq:      # 'MEDICINE TB & CHEST DISEASEMQ'
                name.append(x[:-2]); q = 'MQ'; break
            name.append(x)
        if q != ('GQ' if gq else 'MQ'):
            raise SystemExit(f'p{pno + 1}: quota cell {q}')
        branch = ' '.join(name)
        if key(branch) not in COURSES:
            raise SystemExit(f'p{pno + 1}: unknown course {branch!r}')
        course = COURSES[key(branch)]
        if course[:2] != DEGREE[deg] and course != 'MD/MS - Anatomy' and 'ENT' not in course:
            raise SystemExit(f'p{pno + 1}: degree {deg} vs {course}')
        if course in seen:
            raise SystemExit(f'p{pno + 1}: {course} twice')
        seen.add(course)
        n_page += 1; lines_read += 1
        if gq:
            v = [val(x) for x in L[i:i + 13]]; i += 13
            cats, tot, hz = v[:8], v[8], v[9:]
            if sum(cats) != tot:
                raise SystemExit(f'p{pno + 1} {course}: categories {cats} != Total {tot}')
            for h, n in zip(HCATS, hz):
                horiz[h] += n
                if n and not tot:
                    horiz_zero_total.append(f'{head.split(" (")[0]} {course}: {h} {n} on a Total-0 line')
            if not tot:
                zero_lines += 1
            for c, n in zip(VCATS, cats):
                if n:
                    rows.append({'college': college, 'course': course, 'quota': quota, 'seats': n, 'section': 'mdms',
                                 'category': c})
        else:
            n = val(L[i]); i += 1
            if not n:
                zero_lines += 1
            else:
                rows.append({'college': college, 'course': course, 'quota': quota, 'seats': n, 'section': 'mdms',
                             'category': 'OPEN'})
    checks[f'p{pno + 1} {head}: course lines'] = (n_page, n_page)
checks['lines read'] = (lines_read, lines_read)

# no printed totals: independent re-add of every digit cell in the text layer (GQ Total column + MQ Total) vs rows
re_add = 0
for pno in range(5):
    L = [x.strip() for x in doc[pno].get_text().split('\n') if x.strip()]
    gq = SECTIONS[pno][2] == 'Government Quota'
    i = 0
    while i < len(L):
        if L[i] in ('GQ', 'MQ') or (L[i].endswith('MQ') and L[i] != 'MQ' and not gq):
            vals = L[i + 1:i + 14] if gq else L[i + 1:i + 2]
            re_add += (sum(val(x) for x in vals[:8])) if gq else val(vals[0])
        i += 1
checks['seats = text-layer re-add'] = (sum(x['seats'] for x in rows), re_add)


def load(fp):
    d = json.load(open(fp))
    d = d['rows'] if isinstance(d, dict) else d
    c, line = collections.Counter(), collections.Counter()
    for x in d:
        c[(x['college_name'], x['course_name'], x['quota'])] += int(x['seats'])
        line[(x['college_name'], x['course_name'], x['quota'], x['category'])] += int(x['seats'])
    return c, line


r1, r1l = load(R1)
r2, r2l = load(R2)
base = {k: max(r1.get(k, 0), r2.get(k, 0)) for k in set(r1) | set(r2)}
base_l = {k: max(r1l.get(k, 0), r2l.get(k, 0)) for k in set(r1l) | set(r2l)}
r3 = collections.Counter()
for x in rows:
    r3[(x['college'], x['course'], x['quota'])] += x['seats']
for k, n3 in r3.items():
    new = max(0, n3 - base.get(k, 0))
    for x in [x for x in rows if (x['college'], x['course'], x['quota']) == k]:
        take = min(new, max(0, x['seats'] - base_l.get(k + (x['category'],), 0)))
        x['new_in_round'], new = take, new - take
    if new:
        raise SystemExit(f'{k}: {new} new seat(s) could not be placed on a category above Round 1 / 2')

cuts = load_cuts(CUTS, 'Puducherry')
UCAT = {'GEN': 'UGE', 'OBC': 'UOB', 'MBC': 'UMB', 'SC': 'USC', 'BCM': 'UBM', 'EBC': 'UEB', 'ST': 'UST', 'BT': 'UBT'}
fam = {'Government Quota': ('Government Quota$',), 'Management Quota': ('Management Quota$',)}
cat = lambda x: ('AGE', 'UGE') if x['category'] == 'OPEN' else (UCAT[x['category']], 'UGE')
out = build(rows, cuts, 'Puducherry', 'PY', lambda q: fam[q], cat)
for o, x in zip(out, rows):
    o['new_in_round'] = x['new_in_round']
    o['cutoff_category'] = ''
json.dump({'rows': out, 'checks': checks, 'horizontal': dict(horiz), 'horizontal_on_total0_lines': horiz_zero_total},
          open(OUT, 'w'), ensure_ascii=False, indent=0)
report(out, checks)
print('lines printed 0 / - (not stored):', zero_lines)
print('horizontal (inside the vertical seats, not stored):', dict(horiz))
print('horizontal marked on a Total-0 line:', horiz_zero_total)
for (c, q) in sorted({(r['college_name'], r['quota']) for r in out}):
    print(f'   {c[:45]:45} | {q:18} | {sum(r["seats"] for r in out if (r["college_name"], r["quota"]) == (c, q))}')
print('new_in_round', sum(r['new_in_round'] for r in out), [(k[0][:20], k[1], k[2], base.get(k, 0), n) for k, n in r3.items()
                                                            if n > base.get(k, 0)])
