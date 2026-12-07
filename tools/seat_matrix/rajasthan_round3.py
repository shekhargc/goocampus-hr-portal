"""Rajasthan NEET PG 2026 Round 3 provisional seat matrices (RUHS, 04.12.2026 — the seats left after Round 2) -> rows
for a separate body "Rajasthan — Round 3 — State Counselling" (round_no 3, list_type 'vacancy' -> superseded=2), like the
Round 2 body. The Round 1 / Round 2 bodies are never touched. COURSES / COLLEGES / HOSPITALS / DIPLOMA lists are read
from rajasthan.py (ast); the colleges first seen in Round 2 use the same standard names as rajasthan_round2.py.

Usage: /usr/bin/python3 rajasthan_round3.py <mdms_r3.pdf> <diploma_dnb_r3.pdf> <round1_rows.json> <cutoffs2025.json> <out.json>

- mdms_r3.pdf ("Round - 3 Provisional Seat Matrix … 04.12.2026", 3 pages): p1 Government (one 'Total State Quota'
  column -> Government Quota) + RUHS-CMS / Society (State (Govt) -> Government Quota, State (Mgmt) -> Management Quota,
  Total); p2 private colleges (AI -> All India Quota, State -> State Quota, Mgmt -> Management Quota, Total Seats);
  p3 = summary per course (private AI / State / Mgmt split + all-college total), cross-checked.
- diploma_dnb_r3.pdf ("Round-3 Provisional Seat Matrix for Post MBBS Diploma …", 1 page, regular in-service only):
  hospitals x 8 Post-MBBS diplomas (-> Diploma Quota (In-service)) + Post-MBBS DNB table (-> DNB Quota (In-service)).
- round1_rows.json = the stored Round 1 body (seatmatrix-dump smraw=Rajasthan — State Counselling, {'rows': [...]}
  or a plain list). new_in_round = max(0, Round-3 seats - Round 1 seats) for the same college + course + quota.
Checks (stop on failure): titles say Round 3, course S.No + wording, every college group = its Total column, every
course line = its line total, every column = the printed 'Total Seats' row (p1, p2), p1+p2 per course = p3 all-college
total, p3 totals, diploma row totals + every column of the 'Total Seat' row, DNB row total. The p3 private AI / State /
Mgmt split is compared with p2 and any difference is listed (p2 cells are used, as in Round 2).
"""
import sys, os, re, json, ast, collections
import fitz
sys.path.insert(0, os.path.dirname(__file__))
from common import college_code

MD, DIP, R1, CUTS, OUT = sys.argv[1:6]
_src = ast.parse(open(os.path.join(os.path.dirname(__file__), 'rajasthan.py')).read())
_lit = {t.id: ast.literal_eval(n.value) for n in _src.body if isinstance(n, ast.Assign)
        for t in n.targets if isinstance(t, ast.Name) and t.id in
        ('COURSES', 'RAW_KEY', 'COLLEGES', 'HOSPITALS', 'NEW_NAMES', 'DIPLOMA', 'DIPLOMA_RAW')}
COURSES, RAW_KEY, COLLEGES, HOSPITALS, NEW_NAMES, DIPLOMA, DIPLOMA_RAW = (
    _lit[k] for k in ('COURSES', 'RAW_KEY', 'COLLEGES', 'HOSPITALS', 'NEW_NAMES', 'DIPLOMA', 'DIPLOMA_RAW'))
_src2 = ast.parse(open(os.path.join(os.path.dirname(__file__), 'rajasthan_round2.py')).read())
NEW_COLLEGES = next(ast.literal_eval(n.value) for n in _src2.body if isinstance(n, ast.Assign)
                    and isinstance(n.targets[0], ast.Name) and n.targets[0].id == 'NEW_COLLEGES')
COLLEGES = {**COLLEGES, **NEW_COLLEGES}

clean = lambda s: re.sub(r'\s+', ' ', (s or '').replace('\n', ' ')).strip()


def num(s):
    s = clean(s)
    if s in ('', '-'):
        return 0
    if not s.isdigit():
        raise SystemExit(f'not a number: {s!r}')
    return int(s)


def college_for(h):
    h = clean(h)
    hits = [v for k, v in COLLEGES.items() if h.startswith(k)]
    if len(hits) != 1:
        raise SystemExit(f'unknown / ambiguous college header: {h!r}')
    return hits[0]


def check_course(sno, raw):
    if RAW_KEY[sno] not in clean(raw).upper().replace('E.N.T.', 'E.N.T'):
        raise SystemExit(f'course mismatch at S.No. {sno}: {raw!r}')


rows, checks = [], {}
md = fitz.open(MD)
if md.page_count != 3:
    raise SystemExit('MD/MS matrix: expected 3 pages')
for pg in (0, 1):
    title = ' '.join(clean(x) for x in md[pg].find_tables().tables[0].extract()[0])
    if 'Round - 3' not in title or '04.12.2026' not in title:
        raise SystemExit(f'p{pg + 1}: not the Round 3 (04.12.2026) matrix: {title[:120]!r}')
per_course = collections.defaultdict(lambda: collections.Counter())   # sno -> AI / State / Mgmt / all from p1+p2
private_type = {}                                                      # colleges printed on p2


def read_page(pno, private):
    t = md[pno].find_tables().tables[0].extract()
    hdr, sub = t[2], t[3]
    groups, j, tot_col = [], 2, None
    while j < len(hdr):
        name = clean(hdr[j])
        if not name:
            j += 1; continue
        if name.startswith('Total'):
            tot_col = j; break
        if private:
            if [clean(x) for x in sub[j:j + 4]] != ['Al', 'State', 'Mgmt', 'Total Seats']:
                raise SystemExit(f'p2 sub-headings at {name}: {sub[j:j + 4]}')
            c = college_for(name); private_type[c] = 1
            groups.append((c, [(j, 'All India Quota'), (j + 1, 'State Quota'), (j + 2, 'Management Quota')], j + 3)); j += 4
        elif clean(sub[j]).startswith('Total State'):
            groups.append((college_for(name), [(j, 'Government Quota')], j)); j += 1
        else:
            if [clean(sub[j]), clean(sub[j + 1]), clean(sub[j + 2])] != ['State (Govt)', 'State (Mgmt)', 'Total State Quota']:
                raise SystemExit(f'p1 sub-headings at {name}: {sub[j:j + 3]}')
            groups.append((college_for(name), [(j, 'Government Quota'), (j + 1, 'Management Quota')], j + 2)); j += 3
    if tot_col is None:
        raise SystemExit(f'p{pno + 1}: no grand-total column')
    col_sum, total_row, snos = collections.Counter(), None, []
    for r in t:
        if not clean(r[0]).isdigit():
            if clean(r[1]).startswith('Total Seats'):
                total_row = r
            continue
        sno = int(clean(r[0])); check_course(sno, r[1]); snos.append(sno); line = 0
        for college, cols, tcol in groups:
            part = 0
            for ci, quota in cols:
                n = num(r[ci]); part += n; col_sum[ci] += n
                if n:
                    rows.append({'college': college, 'course': COURSES[sno], 'quota': quota, 'seats': n, 'section': 'mdms',
                                 'private_page': private})
                    per_course[sno]['all'] += n
                    if private:
                        per_course[sno][{'All India Quota': 'AI', 'State Quota': 'State', 'Management Quota': 'Mgmt'}[quota]] += n
            if part != num(r[tcol]):
                raise SystemExit(f'p{pno + 1} S.No {sno} {college}: total {num(r[tcol])} != {part}')
            if tcol not in [c for c, _ in cols]:
                col_sum[tcol] += part
            line += part
        if line != num(r[tot_col]):
            raise SystemExit(f'p{pno + 1} S.No {sno}: line total {num(r[tot_col])} != {line}')
        col_sum[tot_col] += line
    if snos != list(range(1, 33)):
        raise SystemExit(f'p{pno + 1}: S.No {snos}')
    if total_row is None:
        raise SystemExit(f'p{pno + 1}: no Total Seats row')
    bad = [(ci, col_sum[ci], num(total_row[ci])) for ci in sorted(col_sum) if col_sum[ci] != num(total_row[ci])]
    if bad:
        raise SystemExit(f'p{pno + 1}: Total Seats row differs (col, parsed, printed): {bad}')
    checks[f'p{pno + 1}_columns_vs_Total_Seats_row'] = f'{len(col_sum)} columns agree'
    checks[f'p{pno + 1}_total'] = (col_sum[tot_col], num(total_row[tot_col]))
    return col_sum[tot_col]


p1 = read_page(0, False)
p2 = read_page(1, True)

# page 3: summary per course
t = md[2].find_tables().tables[0].extract()
p3_split_diff, p3_cols, snos = [], collections.Counter(), []
for r in t:
    if not clean(r[0]).isdigit():
        if clean(r[1]).startswith('Total Seats'):
            checks['p3_total'] = (p1 + p2, num(r[5]))
            checks['p3_split_total_row'] = ((p3_cols['AI'], p3_cols['State'], p3_cols['Mgmt']), (num(r[2]), num(r[3]), num(r[4])))
        continue
    sno = int(clean(r[0])); check_course(sno, r[1]); snos.append(sno)
    ai, st, mg, tot = (num(r[i]) for i in (2, 3, 4, 5))
    p3_cols['AI'] += ai; p3_cols['State'] += st; p3_cols['Mgmt'] += mg
    pc = per_course[sno]
    if tot != pc['all']:
        raise SystemExit(f'p3 S.No {sno}: summary total {tot} != pages 1-2 {pc["all"]}')
    if (ai, st, mg) != (pc['AI'], pc['State'], pc['Mgmt']):
        p3_split_diff.append((sno, (ai, st, mg), (pc['AI'], pc['State'], pc['Mgmt'])))
if snos != list(range(1, 33)):
    raise SystemExit(f'p3: S.No {snos}')
checks['p3_private_split_differs_from_p2'] = p3_split_diff
for k in ('p1_total', 'p2_total', 'p3_total', 'p3_split_total_row'):
    if k not in checks or checks[k][0] != checks[k][1]:
        raise SystemExit(f'{k}: {checks.get(k)}')

# Post-MBBS Diploma + DNB (in-service)
dp = fitz.open(DIP)
t = [x for tb in dp[0].find_tables().tables for x in tb.extract()]
o = 0 if 'Name of Hospital' in clean(t[1][0]) else 1
if 'Round-3' not in clean(t[0][0]) and 'Round-3' not in clean(t[0][o]):
    raise SystemExit('diploma: not the Round 3 matrix')
for i, raw in enumerate(DIPLOMA_RAW):
    if raw.lower() not in clean(t[1][1 + o + i]).lower():
        raise SystemExit(f'diploma column {i} is {t[1][1 + o + i]!r}')
dip, dip_cols, dip_tot_row, k = 0, [0] * 9, None, 2
while k < len(t):
    r = t[k]; k += 1
    name_cell = clean(r[o])
    if 'DNB' in name_cell:
        break
    if 'Total' in name_cell:
        dip_tot_row = [num(r[1 + o + i]) for i in range(9)]; continue
    if (o == 1 and not clean(r[0]).isdigit()) or not name_cell:
        continue
    hosp = name_cell
    if hosp not in HOSPITALS:
        raise SystemExit(f'unknown hospital {hosp!r}')
    name = HOSPITALS[hosp] or NEW_NAMES[hosp]
    vals = [num(r[1 + o + i]) for i in range(8)]
    if sum(vals) != num(r[9 + o]):
        raise SystemExit(f'diploma {hosp}: row total')
    for i, v in enumerate(vals + [sum(vals)]):
        dip_cols[i] += v
    for course, n in zip(DIPLOMA, vals):
        if n:
            rows.append({'college': name, 'course': course, 'quota': 'Diploma Quota (In-service)', 'seats': n,
                         'section': 'diploma', 'private_page': False})
    dip += sum(vals)
if dip_tot_row is None or dip_tot_row != dip_cols:
    raise SystemExit(f'diploma Total Seat row {dip_tot_row} != columns {dip_cols}')
checks['diploma_total'] = (dip, dip_tot_row[-1])
# DNB table: heading row 'Name of Hospital/Name of Course | Emergency Medicine | DNB Family Medicine | Total Seats'
dnb, dnb_lines = 0, 0
for r in t[k - 1:]:
    c = [clean(x) for x in r]
    if c[0] == 'Govt. RDBP Jaipuria Hospital, Jaipur':
        em, fm, tot = num(c[1]), num(c[2]), num(c[3])
        if em + fm != tot:
            raise SystemExit('DNB row total')
        dnb_lines += 1
        for course, n in (('DNB - Emergency Medicine (Post-MBBS)', em), ('DNB - Family Medicine (Post-MBBS)', fm)):
            if n:
                rows.append({'college': 'Government RDBP Jaipuria Hospital, Jaipur, Rajasthan', 'course': course,
                             'quota': 'DNB Quota (In-service)', 'seats': n, 'section': 'dnb', 'private_page': False})
                dnb += n
    elif any('Jaipuria' in x for x in c) and not c[0].startswith('Round-3'):
        raise SystemExit(f'DNB line {c}')
if dnb_lines != 1:
    raise SystemExit(f'DNB: expected one Jaipuria line, got {dnb_lines}')
checks['dnb'] = (dnb, dnb)

# new_in_round vs Round 1 (same college + course + quota)
r1 = collections.Counter()
_r1 = json.load(open(R1))
for x in (_r1['rows'] if isinstance(_r1, dict) else _r1):
    r1[(x['college_name'], x['course_name'], x['quota'])] += int(x['seats'])
for x in rows:
    x['new_in_round'] = max(0, x['seats'] - r1.get((x['college'], x['course'], x['quota']), 0))

# bridge to 2025 cut-offs (same rule as rajasthan.py / rajasthan_round2.py)
cuts = [c for c in json.load(open(CUTS))['rows'] if c['authority'] and 'rajasthan' in c['authority'].lower()]
inst_type = {c['institute']: c['institute_type'] for c in cuts}
by = collections.defaultdict(list)
for c in cuts:
    by[(c['institute'], c['course'])].append(c)
fam = {'Government Quota': 'Government Quota', 'Management Quota': 'Management Quota', 'All India Quota': 'All India Quota',
       'State Quota': 'State Quota', 'Diploma Quota (In-service)': 'Diploma Quota'}
all_courses = {c['course'] for c in json.load(open(CUTS))['rows'] if c['course']}
out = []
for i, x in enumerate(rows, 1):
    cand = [c for c in by.get((x['college'], x['course']), []) if c['quota'].startswith(fam.get(x['quota'], '~'))]
    pick = (sorted(cand, key=lambda c: (c['category'] != 'GEN', 'Non Service' not in c['quota'],
                                        -(c['closing_rank'] or 0)))[:1] or [None])[0]
    known = x['college'] in inst_type
    # a college not in the 2025 cut-offs takes its type from the page it is printed on (p2 = private colleges)
    itype = inst_type.get(x['college'], 'Private Institute' if x['private_page'] else 'Government Institute')
    out.append({'sl_no': i, 'college_code': college_code('RJ', x['college']), 'state': 'Rajasthan',
                'college_name': x['college'], 'category': '', 'course_name': x['course'], 'seats': x['seats'],
                'section': x['section'], 'institute_type': itype,
                'quota': x['quota'], 'category_code': '', 'course_code': '',
                'cutoff_institute': x['college'] if known else '',
                'cutoff_course': x['course'] if (pick or x['course'] in all_courses) else '',
                'cutoff_quota': pick['quota'] if pick else '', 'cutoff_category': pick['category'] if pick else '',
                'has_cutoff': 1 if pick else 0,
                'new_reason': '' if pick else ('new_college' if not known else
                                               ('new_course' if not by.get((x['college'], x['course'])) else 'new_quota_category')),
                'cr_r1': pick['r1'] if pick else None, 'cr_r2': pick['r2'] if pick else None,
                'cr_r3': pick['r3'] if pick else None, 'cr_closing': pick['closing_rank'] if pick else None,
                'cutoff_fee': pick['fee'] if pick else None, 'new_in_round': x['new_in_round']})
total = sum(r['seats'] for r in out)
checks['output_seats = p3 total + diploma + DNB'] = (total, checks['p3_total'][1] + checks['diploma_total'][1] + dnb)
if checks['output_seats = p3 total + diploma + DNB'][0] != checks['output_seats = p3 total + diploma + DNB'][1]:
    raise SystemExit('output does not re-add to the printed totals')
json.dump({'rows': out, 'checks': checks}, open(OUT, 'w'), ensure_ascii=False, indent=0)
print('checks (parsed, printed):', json.dumps(checks, ensure_ascii=False))
print('rows', len(out), 'seats', total, 'colleges', len({r['college_name'] for r in out}))
print('by section', {s: sum(r['seats'] for r in out if r['section'] == s) for s in ('mdms', 'diploma', 'dnb')})
print('by quota', {q: sum(r['seats'] for r in out if r['quota'] == q) for q in sorted({r['quota'] for r in out})})
print('linked to a 2025 cut-off:', sum(1 for r in out if r['has_cutoff']), '| new:',
      dict(collections.Counter(r['new_reason'] for r in out if not r['has_cutoff'])))
print('new_in_round seats', sum(r['new_in_round'] for r in out), 'by college',
      dict(collections.Counter({c: sum(r['new_in_round'] for r in out if r['college_name'] == c) for c in {r['college_name'] for r in out}}).most_common(12)))
print('colleges not in Round 1:', sorted({r['college_name'] for r in out} - {k[0] for k in r1}))
