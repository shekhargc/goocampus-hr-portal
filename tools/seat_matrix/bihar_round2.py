"""Bihar (BCECEB, authority `bceceb`) PGMAC-2026 "Vacant Seat Position for Round-2 Counselling" (pdf_Seat/PGMAC26_SM_R2.pdf,
7 pages, text layer, kept in ~/goocampus-news/pdf/bihar_pgmac26_1202/) → rows for a separate body
"Bihar — Round 2 — State Counselling" (round_no 2, list_type 'vacancy'). Bihar has no Round 1 body yet (the revised Round 1
matrix is a 21-page multi-table print — not loaded here).

One table per page: COURSE TYPE | INSTITUTE | BRANCH | SEAT TYPE (Open Seats / Female Seats) | UR EWS BC EBC SC ST RCG MM SM
NRI | TOTAL | DQ. TOTAL includes the disabled-quota (DQ) seats ("Total Seats are inclusive of Disabled Quota (DQ) Seats") —
DQ is a sub-count of the same seats, so it is NOT added as its own line (13 seats; noted on the body).
Names / quota / category follow the Bihar results reader (tools/results/bihar.py) and the 2025 Bihar cut-offs:
  govt college Degree → Government Quota, '<CAT>-OPEN' / '-FEMALE' (Female Seats), section mdms
  govt college Diploma Open / Diploma Remote → Government Quota, section diploma (remote merit list noted only)
  private college → UR: Private Quota-General / UR-OPEN; MM / SM / NRI: their own quotas (as the results)
  DNB Degree / DNB Diploma → DNB Quota, section dnb, hospital EXACTLY as printed, 'DNB - X (Post-MBBS)' / 'Diploma in X'
Checks (stop on failure): sha256, header row on every page, 'Page no. n/7', every line's category cells add up to its TOTAL,
the printed TOTAL row per column, every institute / branch in the maps.
    /usr/bin/python3 bihar_round2.py <PGMAC26_SM_R2.pdf> <cutoffs2025.json> <out.json>"""
import ast, collections, hashlib, json, os, re, sys
import fitz
sys.path.insert(0, os.path.dirname(__file__))
from common import load_cuts, build, report

PDF, CUTS, OUT = sys.argv[1:4]
SHA = '92b9954595d60e539ea714d82bd14da18f4080a27a9a99c1fe1391e4185c21c8'
data = open(PDF, 'rb').read()
if hashlib.sha256(data).hexdigest() != SHA:
    raise SystemExit('not the PGMAC26_SM_R2.pdf this reader was written for')

src = ast.parse(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'results', 'bihar.py')).read())
M = {t.id: ast.literal_eval(n.value) for n in src.body if isinstance(n, ast.Assign) for t in n.targets
     if isinstance(t, ast.Name) and t.id in ('GOVT', 'PRIVATE', 'DEGREE', 'DIPLOMA')}
GOVT, PRIVATE, DEGREE = M['GOVT'], M['PRIVATE'], M['DEGREE']
DIPLOMA = dict(M['DIPLOMA'], **{'D.L.O.': 'Diploma in ENT', 'DIP MICROBIOLOGY': 'Diploma in Microbiology'})
DNB_DEG = {k: 'DNB - ' + v.split(' - ', 1)[1].replace('Radio-Diagnosis', 'Radio Diagnosis') + ' (Post-MBBS)' for k, v in DEGREE.items()}
DNB_DEG.update({'COMMUNITY MEDICINE': 'DNB - Community Medicine (Post-MBBS)', 'OBS & GYNAE': 'DNB - Obstetrics and Gynaecology (Post-MBBS)'})
DNB_DEG['F.M.T.'] = 'DNB - Forensic Medicine (Post-MBBS)'
HEAD = ['COURSE TYPE', 'INSTITUTE', 'BRANCH', 'SEAT TYPE', 'UR', 'EWS', 'BC', 'EBC', 'SC', 'ST', 'RCG', 'MM', 'SM', 'NRI', 'TOTAL', 'DQ']
CATS = HEAD[4:14]
SEAT = {'Open Seats': 'OPEN', 'Female Seats': 'FEMALE'}
cl = lambda c: re.sub(r'\s+', ' ', c or '').strip()

doc = fitz.open(stream=data, filetype='pdf')
if 'Vacant Seat Position for Round-2 Counselling' not in cl(doc[0].get_text()):
    raise SystemExit('title changed')
lines, printed, unknown, dq = [], None, collections.Counter(), 0
for pno, page in enumerate(doc, 1):
    if f'Page no. {pno}/{len(doc)}' not in cl(page.get_text()):
        raise SystemExit(f'p{pno}: page number line missing')
    tabs = page.find_tables().tables
    if len(tabs) != 1:
        raise SystemExit(f'p{pno}: {len(tabs)} tables')
    seen = False
    for r in tabs[0].extract():
        r = [cl(x) for x in r]
        if len(r) != len(HEAD):
            raise SystemExit(f'p{pno}: row with {len(r)} cells')
        if r[0] == 'COURSE TYPE':
            if r != HEAD:
                raise SystemExit(f'p{pno}: header changed {r}')
            seen = True; continue
        if r[0] == 'TOTAL' or (not r[0] and r[-2].isdigit() and not r[1]):
            printed = [int(x) for x in r[4:]]; continue
        nums = r[4:]
        if not all(x.isdigit() for x in nums):
            raise SystemExit(f'p{pno}: non-numeric cells {r}')
        nums = [int(x) for x in nums]
        if sum(nums[:10]) != nums[10]:
            raise SystemExit(f'p{pno}: categories do not add up to TOTAL: {r}')
        ctype, inst, branch, st = r[0], r[1], r[2], r[3]
        dnb = ctype.startswith('DNB')
        course = ((DNB_DEG if ctype == 'DNB Degree' else DIPLOMA) if dnb else
                  (DEGREE if ctype == 'Degree' else DIPLOMA if ctype in ('Diploma Open', 'Diploma Remote') else {})).get(branch)
        std = None if dnb else (GOVT.get(inst) or PRIVATE.get(inst))
        for ok, what in ((ctype in ('Degree', 'DNB Degree', 'DNB Diploma', 'Diploma Open', 'Diploma Remote'), f'course type {ctype}'),
                         (course, f'branch {ctype} / {branch}'), (dnb or std, f'institute {inst}'), (st in SEAT, f'seat type {st}')):
            if not ok:
                unknown[what] += 1
        if unknown:
            continue
        dq += nums[11]
        for cat, n in zip(CATS, nums[:10]):
            if not n:
                continue
            if dnb:
                q, c, sec, college = 'DNB Quota', f'{cat}-{SEAT[st]}', 'dnb', inst
            elif inst in PRIVATE:
                q, c = {'UR': ('Private Quota-General', 'UR-OPEN'), 'MM': ('Private Quota-Muslim Minority', 'MM'),
                        'SM': ('Private Quota-Sikh Minority', 'SM'), 'NRI': ('NRI Quota', 'NRI')}.get(cat, (None, None))
                if not q:
                    unknown[f'private college category {cat}'] += 1; continue
                sec, college = 'mdms' if ctype == 'Degree' else 'diploma', std
            else:
                if cat in ('MM', 'SM', 'NRI'):
                    unknown[f'govt college category {cat}'] += 1; continue
                q, c, sec, college = 'Government Quota', f'{cat}-{SEAT[st]}', 'mdms' if ctype == 'Degree' else 'diploma', std
            lines.append({'college': college, 'course': course, 'quota': q, 'category': c, 'seats': n, 'section': sec,
                          'institute_type': 'Private Institute' if inst in PRIVATE else 'Government Institute'})
    if not seen:
        raise SystemExit(f'p{pno}: header row missing')
if unknown:
    raise SystemExit('NOT IN THE MAPS:\n  ' + '\n  '.join(f'{k} x{v}' for k, v in sorted(unknown.items())))
col = collections.Counter()
for x in lines:
    col['TOTAL'] += x['seats']
checks = {'seats = printed TOTAL': (col['TOTAL'], printed[10] if printed else None), 'DQ (inside the total)': (dq, printed[11] if printed else None)}
by_cat = collections.Counter()
for x in lines:
    raw = x['category'].split('-')[0] if x['quota'] in ('Government Quota', 'DNB Quota') else \
        {'UR-OPEN': 'UR', 'MM': 'MM', 'SM': 'SM', 'NRI': 'NRI'}[x['category']]
    by_cat[raw] += x['seats']
for i, c in enumerate(CATS):
    checks[f'{c} column'] = (by_cat[c], printed[i])
agg = collections.OrderedDict()
for x in lines:
    k = (x['college'], x['course'], x['quota'], x['category'])
    if k in agg:
        agg[k]['seats'] += x['seats']
    else:
        agg[k] = dict(x)
rows = list(agg.values())
cuts = load_cuts(CUTS, 'Bihar')
FAM = {'Government Quota': ('Government Quota$',), 'Private Quota-General': ('Private Quota-General',),
       'Private Quota-Muslim Minority': ('Private Quota-Muslim Minority',), 'Private Quota-Sikh Minority': ('Private Quota-Sikh Minority',),
       'NRI Quota': ('NRI Quota',), 'DNB Quota': ('DNB',)}
out = build(rows, cuts, 'Bihar', 'BR', lambda q: FAM[q], lambda x: (x['category'],))
for o in out:
    o['new_in_round'] = 0
    if o['section'] == 'dnb':
        o['cutoff_institute'] = ''
json.dump({'rows': out, 'checks': checks}, open(OUT, 'w'), ensure_ascii=False, indent=0)
report(out, checks)
