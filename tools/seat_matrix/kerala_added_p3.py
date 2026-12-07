"""Kerala (CEE, authority `cee_kerala`) PG Medical 2026 — NEWLY ADDED seats, available from the Third Phase onward
(the REVISED lists, 05.12.2026). Two PDFs, both pinned by SHA-256:

  category.pdf  (inbox 2492, 5 pages, landscape, text layer — kerala.py's GO annexure layout exactly: "<CODE>:<name>",
                Course / Total / category columns, one line per course, a Total line, a Summary per group)
     p1    "Category-wise distribution of the State Quota Seats (excluding In-Service quota seats) in Government MEDICAL
           Colleges and RCC" — KTM 1, PKM 3, TCM 1, TVM 3 = Summary 8 (UR EZ LA BX KU EW)
     p2-3  "... (excluding NRI quota seats) in Self Financing (Non Minority) MEDICAL Colleges" — DMM 33, GMC 14, KDM 19 =
           Summary 66 (UR SC ST EZ BH MU LA KU EW)
     p4-5  "... (excluding Minority/NRI quota seats) in Self Financing (Minority) MEDICAL Colleges" — EMC 21, JMC 11,
           KCM 29, MMC 4 = Summary 65 (UR SC ST EZ BH MU LA BX KU)
     each group's first page also carries "Newly Added Seats (Available from Third Phase Onward)".
  minority.pdf  (inbox 2493, 2 pages) "Minority and NRI Quota Seats in Self Financing Medical Colleges(Newly Added)":
                per college "<n>. <name> <CODE>", lines Code / Course / Minority / NRI (Minority) / NRI (Open) / Total,
                a Total line per college, GRAND TOTAL (printed below the table on p2) 21 / 0 / 26 / 47.
The earlier versions (inbox 2452 / 2453, 03.12.2026: Sree Narayana Ernakulam in place of Sree Gokulam, other category
splits, 5 NRI (Minority) seats at MES) were superseded by these and are NOT read.

Labels are kerala.py's (Phase 1 body "Kerala — State Counselling"): COLLEGES / COURSES / FAMILY / cat_match are executed
straight from kerala.py, so college names (2025 CEE names, codes KL-<STANDARD-NAME>), course names and the 2025 bridge
are identical. One course spelling is new here: "M D Anatomy[AT]" (the GO printed "M S Anatomy[AT]") → same code AT,
'MD/MS - Anatomy'. The minority list prints shorter college names → MIN_NAMES (code + printed name, both must match).
Quotas = 2025 Kerala CEE spellings:
  government group          → 'Government Quota'        categories as printed (bridge as kerala.py: UR → SM …)
  both self-financing groups→ 'Private Quota'           categories as printed
  Minority                  → 'Private Quota - Minority' category = the college's 2025 minority code (MES 'MM',
                                                         Jubilee / MOSC 'AC'); must be the ONE code that college has in
                                                         2025, else stop
  NRI (Minority)            → 'NRI Quota - Minority'    same rule ('NC' / 'NM') — 0 seats in this list
  NRI (Open)                → 'NRI Quota'               category 'NR' (2025's only NRI Quota category)
Body "Kerala — Added seats (Phase 3) — State Counselling" (round_no 3, list_type 'additional' — NOT 'vacancy', so it is
never read as the official "seats left after Phase 2" list); every row new_in_round = seats. The Phase 1 body is untouched.

Checks (every printed number): group headings + sub-heading + page ranges, nothing but the headings outside the tables,
column headings, each course line = its Total, each institute = its Total line (all columns), each group = its Summary
line (all columns), institutes in the right group and printed once, course printed once per institute; minority list:
title + column headings on both pages, line = Minority + NRI (Minority) + NRI (Open), college = its Total line, columns
= GRAND TOTAL, page footers; output = 8 + 66 + 65 = 139 and 47 → 186 seats.
    /usr/bin/python3 tools/seat_matrix/kerala_added_p3.py <category_2492.pdf> <minority_2493.pdf> <cutoffs2025.json> <out.json>
"""
import ast, collections, hashlib, json, os, re, sys
import fitz
sys.path.insert(0, os.path.dirname(__file__))
from common import clean, grids, load_cuts, build, report

if len(sys.argv) != 5:
    raise SystemExit(__doc__)
CAT_PDF, MIN_PDF, CUTS, OUT = sys.argv[1:5]
PIN = {CAT_PDF: 'acfe5bc3a9e0ffec3cf6dc610512c70d2bccdce6073d8fe596d7a5bf4db15b03',     # inbox 2492 (revised)
       MIN_PDF: '1ee38183a51f29143cf0b8d58659df6ceb41681f6d3aedb1457675e7321fc7dd'}     # inbox 2493 (revised)
for p, h in PIN.items():
    got = hashlib.sha256(open(p, 'rb').read()).hexdigest()
    if got != h:
        raise SystemExit(f'{p}: SHA-256 {got} is not the pinned file {h} — CEE re-issued it; re-check the pages')

# ── Phase 1 definitions, executed from kerala.py ──
WANT = {'COLLEGES', 'COURSES', 'FAMILY', 'cat_match', 'key', 'val'}
src = open(os.path.join(os.path.dirname(__file__), 'kerala.py')).read()
nodes = [n for n in ast.parse(src).body
         if (isinstance(n, ast.FunctionDef) and n.name in WANT)
         or (isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', None) in WANT)]
K = {'clean': clean, 're': re}
exec(compile(ast.Module(body=nodes, type_ignores=[]), 'kerala.py', 'exec'), K)
if WANT - set(K):
    raise SystemExit(f'not found in kerala.py: {sorted(WANT - set(K))}')
COLLEGES, key, val = K['COLLEGES'], K['key'], K['val']
COURSES = dict(K['COURSES'])
COURSES[('AT', 'mdanatomy')] = 'MD/MS - Anatomy'          # printed "M D Anatomy[AT]" here, "M S Anatomy[AT]" in the GO
GOVT = {'ALP', 'CMC', 'KKM', 'KLM', 'KNM', 'KTM', 'MCG', 'MLP', 'PKM', 'RCC', 'TCM', 'TVM'}
SUB = 'Newly Added Seats (Available from Third Phase Onward)'
GROUPS = [  # (label, heading, pages (0-based), category columns, quota, expansions line)
    ('Government', 'Category-wise distribution of the State Quota Seats (excluding In-Service quota seats) in Government '
                   'MEDICAL Colleges and RCC', [0], ['UR', 'EZ', 'LA', 'BX', 'KU', 'EW'], 'Government Quota',
     'UR - Unreserved, EZ - Ezhava, LA - Latin Catholic & Anglo Indians, BX - Backward Christian, KU - Kudumbi, '
     'EW - Economically Weaker Sections of General Category'),
    ('Self Financing (Non Minority)', 'Category-wise distribution of the seats (excluding NRI quota seats) in Self '
                                      'Financing (Non Minority) MEDICAL Colleges', [1, 2],
     ['UR', 'SC', 'ST', 'EZ', 'BH', 'MU', 'LA', 'KU', 'EW'], 'Private Quota',
     'UR - Unreserved, SC - Scheduled Caste, ST - Scheduled Tribe, EZ - Ezhava, MU - Muslim, BH - Backward Hindu, '
     'LA - Latin Catholic & Anglo Indians, KU - Kudumbi, EW - Economically Weaker Sections of General Category'),
    ('Self Financing (Minority)', 'Category-wise distribution of the seats (excluding Minority/NRI quota seats) in Self '
                                  'Financing (Minority) MEDICAL Colleges', [3, 4],
     ['UR', 'SC', 'ST', 'EZ', 'BH', 'MU', 'LA', 'BX', 'KU'], 'Private Quota',
     'UR - Unreserved, SC - Scheduled Caste, ST - Scheduled Tribe, EZ - Ezhava, MU - Muslim, BH - Backward Hindu, '
     'LA - Latin Catholic & Anglo Indians, BX - Backward Christian, KU - Kudumbi')]
PRINTED = {'Government': 8, 'Self Financing (Non Minority)': 66, 'Self Financing (Minority)': 65}   # Summary totals

MIN_TITLE = 'PG MEDICAL COURSES 2026 Minority and NRI Quota Seats in Self Financing Medical Colleges(Newly Added)'
MIN_HEAD = 'Code Course Minority NRI (Minority) NRI (Open) Total'
MIN_NAMES = {  # code → name exactly as printed in the minority / NRI list (the code must also be in kerala.py COLLEGES)
    'MMC': 'Malankara Orthodox Syrian Church Medical College, Kolenchery',
    'KCM': 'KMCT Medical College, Mukkom, Kozhikode',
    'EMC': 'MES Medical College, Perinthalmanna, Malappuram',
    'KDM': 'P K Das Institute of Medical Sciences, Ottapalam',
    'DMM': "Dr. Moopen's Medical College, Meppadi, Wayanad",
    'JMC': 'Jubilee Mission Medical College, Thrissur',
    'GMC': 'Sree Gokulam Medical College, Venjaramoodu, Thiruvananthapuram'}
MIN_QUOTAS = [('Minority', 'Private Quota - Minority'), ('NRI (Minority)', 'NRI Quota - Minority'),
              ('NRI (Open)', 'NRI Quota')]
GRAND = (21, 0, 26, 47)

rows, checks = [], {}


def inside(w, tabs):
    cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
    return any(t.bbox[0] <= cx <= t.bbox[2] and t.bbox[1] <= cy <= t.bbox[3] for t in tabs)


def course_of(code, printed, label):
    k = (code, key(printed))
    if k not in COURSES:
        raise SystemExit(f'{label}: unknown course {code} {printed!r}')
    return COURSES[k]


# ── 1. category-wise list (inbox 2492) ──
doc = fitz.open(CAT_PDF)
if len(doc) != 5:
    raise SystemExit(f'{CAT_PDF}: {len(doc)} pages, expected 5')
for label, heading, pages, cats, quota, expand in GROUPS:
    head = ['Course', 'Total'] + cats
    # the text outside the tables is exactly the group heading on its first page, nothing on the others
    for p in pages:
        page = doc[p]
        tabs = page.find_tables().tables
        outside = ' '.join(w[4] for w in page.get_text('words') if not inside(w, tabs))
        want = f'PG MEDICAL - 2026 {heading} {SUB} Category Expansions: {expand}' if p == pages[0] else ''
        if clean(outside) != clean(want):
            raise SystemExit(f'p{p + 1}: text outside the tables changed:\n  {outside!r}\n  expected {want!r}')
    group_sum, summary, college, codes = [0] * (len(cats) + 1), None, None, []
    for p in pages:
        g = grids(doc[p])
        if len(g) != 1:
            raise SystemExit(f'p{p + 1}: {len(g)} tables, expected 1')
        t, i = g[0], 0
        while i < len(t):
            r = [clean(c) if c is not None else None for c in t[i]]
            if r[0] == 'Summary' and all(c is None for c in r[1:]):
                if college is not None or summary is not None:
                    raise SystemExit(f'p{p + 1}: Summary inside an institute table / printed twice')
                if [clean(c) for c in t[i + 1][1:]] != ['Total'] + cats or clean(t[i + 2][0]) != 'Total':
                    raise SystemExit(f'p{p + 1}: Summary headings changed: {t[i + 1]} / {t[i + 2]}')
                summary = [val(c, f'{label} Summary') for c in t[i + 2][1:]]
                i += 3
                continue
            m = re.fullmatch(r'([A-Z]{3}):(.+)', r[0] or '')
            if m and all(c is None for c in r[1:]):
                if college is not None:
                    raise SystemExit(f'p{p + 1}: {college[0]} has no Total line')
                code, name = m.group(1), m.group(2)
                if code not in COLLEGES or COLLEGES[code][0] != name:
                    raise SystemExit(f'p{p + 1}: unknown institute {code!r} {name!r}')
                if (code in GOVT) != (label == 'Government'):
                    raise SystemExit(f'p{p + 1}: {code} printed in the wrong group ({label})')
                if code in {x['code'] for x in rows} or code in codes:
                    raise SystemExit(f'p{p + 1}: {code} printed twice')
                codes.append(code)
                if [clean(c) for c in t[i + 1]] != head:
                    raise SystemExit(f'p{p + 1}: {code} column headings changed: {t[i + 1]}')
                college, acc = (code, COLLEGES[code][1]), [0] * (len(cats) + 1)
                i += 2
                continue
            if college is None:
                raise SystemExit(f'p{p + 1}: line outside an institute table: {r}')
            if len(r) != len(head):
                raise SystemExit(f'p{p + 1}: {college[0]} line has {len(r)} cells: {r}')
            if r[0] == 'Total':
                printed = [val(c, f'{college[0]} Total') for c in r[1:]]
                if acc != printed:
                    raise SystemExit(f'{college[0]}: course lines add to {acc}, Total line {printed}')
                checks[f'{label} {college[0]} Total'] = (acc[0], printed[0])
                group_sum = [a + b for a, b in zip(group_sum, acc)]
                college = None
                i += 1
                continue
            cm = re.fullmatch(r'(.+)\[([A-Z]{2})\]', r[0] or '')
            if not cm:
                raise SystemExit(f'p{p + 1}: {college[0]} unreadable course {r[0]!r}')
            course = course_of(cm.group(2), cm.group(1), f'p{p + 1} {college[0]}')
            v = [val(c, f'{college[0]} {r[0]}') for c in r[1:]]
            if sum(v[1:]) != v[0] or v[0] == 0:
                raise SystemExit(f'{college[0]} {r[0]}: categories {v[1:]} add to {sum(v[1:])}, Total {v[0]}')
            if any(x['college'] == college[1] and x['course'] == course and x['quota'] == quota for x in rows):
                raise SystemExit(f'{college[0]}: {course} printed twice')
            acc = [a + b for a, b in zip(acc, v)]
            for cat, n in zip(cats, v[1:]):
                if n:
                    rows.append({'college': college[1], 'course': course, 'quota': quota, 'seats': n, 'category': cat,
                                 'section': 'diploma' if course.startswith('Diploma') else 'mdms', 'group': label,
                                 'code': college[0]})
            i += 1
    if college is not None:
        raise SystemExit(f'{label}: {college[0]} has no Total line')
    if summary is None:
        raise SystemExit(f'{label}: no Summary line')
    for c, a, b in zip(['Total'] + cats, group_sum, summary):
        checks[f'{label} Summary {c}'] = (a, b)
    checks[f'{label} seats = printed Summary'] = (sum(x['seats'] for x in rows if x['group'] == label), PRINTED[label])
n_cat = sum(x['seats'] for x in rows)
checks['category-wise list = 8 + 66 + 65'] = (n_cat, 139)

# ── 2. minority / NRI list (inbox 2493) ──
cuts = load_cuts(CUTS, 'Kerala')


def community_code(std, quota):
    """The ONE 2025 category this college's minority / NRI-minority seats carried (e.g. MES 'MM'), else stop."""
    got = sorted({c['category'] for c in cuts if c['institute'] == std and c['quota'] == quota})
    if len(got) != 1:
        raise SystemExit(f'{std}: 2025 {quota!r} categories {got} — cannot name the category of its added seats')
    return got[0]


nri_cats = sorted({c['category'] for c in cuts if c['quota'] == 'NRI Quota'})
if nri_cats != ['NR']:
    raise SystemExit(f"2025 'NRI Quota' categories {nri_cats}, expected ['NR']")
doc2 = fitz.open(MIN_PDF)
if len(doc2) != 2:
    raise SystemExit(f'{MIN_PDF}: {len(doc2)} pages, expected 2')
grand, college, n0 = None, None, len(rows)
col_sum, seen = [0, 0, 0, 0], []
for p, page in enumerate(doc2):
    tabs = page.find_tables().tables
    outside = clean(' '.join(w[4] for w in page.get_text('words') if not inside(w, tabs)))
    m = re.fullmatch(re.escape(MIN_TITLE) + r'(?: GRAND TOTAL (\d+) (\d+) (\d+) (\d+))? Page (\d) of 2', outside)
    if not m or int(m.group(5)) != p + 1 or (m.group(1) is not None) != (p == 1):
        raise SystemExit(f'minority p{p + 1}: text outside the table changed: {outside!r}')
    if m.group(1):
        grand = tuple(int(m.group(k)) for k in range(1, 5))
    g = grids(page)
    if len(g) != 1 or clean(g[0][0][0]) != MIN_HEAD or any(c is not None for c in g[0][0][1:]):
        raise SystemExit(f'minority p{p + 1}: column headings changed: {g[0][0] if g else g}')
    for r in g[0][1:]:
        r = [clean(c) if c is not None else None for c in r]
        h = re.fullmatch(r'(\d+)\. (.+) ([A-Z]{3})', r[0] or '')
        if h and all(c is None for c in r[1:]):
            if college is not None:
                raise SystemExit(f'minority: {college[0]} has no Total line')
            code, name = h.group(3), h.group(2)
            if code not in MIN_NAMES or MIN_NAMES[code] != name or code not in COLLEGES or code in GOVT:
                raise SystemExit(f'minority p{p + 1}: unknown college {code!r} {name!r}')
            if code in seen or int(h.group(1)) != len(seen) + 1:
                raise SystemExit(f'minority p{p + 1}: {code} printed twice / serial {h.group(1)} out of order')
            seen.append(code)
            college, acc = (code, COLLEGES[code][1]), [0, 0, 0, 0]
            continue
        if college is None or len(r) != 6:
            raise SystemExit(f'minority p{p + 1}: line outside a college block: {r}')
        nums = [0 if c == '-' else val(c, f'minority {college[0]} {r[:2]}') for c in r[2:]]
        if r[0] == 'Total' and r[1] is None:
            if acc != nums:
                raise SystemExit(f'minority {college[0]}: lines add to {acc}, Total line {nums}')
            checks[f'minority {college[0]} Total'] = (acc[3], nums[3])
            col_sum = [a + b for a, b in zip(col_sum, acc)]
            college = None
            continue
        course = course_of(r[0], r[1], f'minority p{p + 1} {college[0]}')
        if sum(nums[:3]) != nums[3] or nums[3] == 0:
            raise SystemExit(f'minority {college[0]} {r[1]}: {nums[:3]} add to {sum(nums[:3])}, Total {nums[3]}')
        acc = [a + b for a, b in zip(acc, nums)]
        for (col, quota), n in zip(MIN_QUOTAS, nums[:3]):
            if not n:
                continue
            if any(x['college'] == college[1] and x['course'] == course and x['quota'] == quota for x in rows):
                raise SystemExit(f'minority {college[0]}: {course} {col} printed twice')
            cat = 'NR' if quota == 'NRI Quota' else community_code(college[1], quota)
            rows.append({'college': college[1], 'course': course, 'quota': quota, 'seats': n, 'category': cat,
                         'section': 'mdms', 'group': 'Minority / NRI', 'code': college[0]})
if college is not None:
    raise SystemExit(f'minority: {college[0]} has no Total line')
if grand is None:
    raise SystemExit('minority: no GRAND TOTAL line')
for c, a, b, w in zip(['Minority', 'NRI (Minority)', 'NRI (Open)', 'Total'], col_sum, grand, GRAND):
    checks[f'minority GRAND TOTAL {c}'] = (a, b)
    checks[f'minority GRAND TOTAL {c} (expected)'] = (b, w)
checks['minority colleges'] = (len(seen), len(MIN_NAMES))
checks['minority / NRI seats stored'] = (sum(x['seats'] for x in rows[n0:]), 47)
checks['all seats = 139 + 47'] = (sum(x['seats'] for x in rows), 186)

per_college = collections.Counter()
for x in rows:
    per_college[x.pop('code')] += x['seats']
    x.pop('group')

FAMILY = dict(K['FAMILY'])
FAMILY.update({'Private Quota - Minority': ('Private Quota - Minority$',), 'NRI Quota': ('NRI Quota$',),
               'NRI Quota - Minority': ('NRI Quota - Minority$',)})


def cat_match(x):
    if x['quota'] in ('Government Quota', 'Private Quota'):
        return K['cat_match'](x)
    return (x['category'],)


known = {c['institute'] for c in cuts}
missing = sorted({x['college'] for x in rows} - known)
if missing:
    raise SystemExit(f'college names not in the 2025 cut-offs: {missing}')
out = build(rows, cuts, 'Kerala', 'KL', lambda q: FAMILY[q], cat_match)
for r in out:
    r['new_in_round'] = r['seats']
json.dump({'rows': out, 'checks': checks}, open(OUT, 'w'), ensure_ascii=False, indent=0)
report(out, checks)
print('per college:', dict(per_college))
print('by course:', dict(collections.Counter({c: sum(r['seats'] for r in out if r['course_name'] == c)
                                             for c in sorted({r['course_name'] for r in out})})))
