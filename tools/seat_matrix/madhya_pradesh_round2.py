"""Madhya Pradesh NEET PG 2026 Round 2 VACANCIES (DME MP, "VACANCIES IN GOVT / PRIVATE (MD/MS/DNB/POST MBBS PG DIP.
Courses) FOR SECOND ROUND OF MP STATE NEET PG-2026 COUNSELLING (Date- 05-12-2026) - Final", two 4-page PDFs, text layer)
→ Round 2 VACANCY rows, bridged to MP's 2025 cut-offs exactly like the Round 1 reader (madhya_pradesh.py — its
COLLEGES-style names, SUBJECTS / DIPLOMA / HOSPITALS dicts are read from that file so both stay in step).
(The earlier combined "VACANCIES IN GOVT/PRIVATE …" list of 04-12-2026 was PROVISIONAL and is superseded by these two.)

Both PDFs are one database export: one line per institute × subject with TOTAL_SEATS (the Round 2 matrix line),
REMAINING_SEATS (vacant for Round 2) and 31 category columns <QUOTA>_<CAT>_<X|HC>_OP_SEATS + NRI_SEATS:
  NON_INST → State Quota (Non-Institutional)   (private only; must be 0 in the govt file)
  INST     → govt: State Quota                 | private: State Quota (Institutional)
  IN       → govt: In-service Quota            | private: In-service Quota (Institutional)
             govt district hospitals (POSTDIP / POSTDNB): Diploma Quota / DNB Quota (as Round 1 — every DH seat sits
             in the IN columns, any other column there stops the script)
  NRI      → NRI Quota (category '')            (private only)
  X → category as printed (UR / SC / ST / OBC / EWS), HC → "<cat>-PwD" (Round 1 spelling).
Rows stored = the REMAINING (vacant) seats per category.

new_in_round: seats that did not exist in Round 1 = max(0, TOTAL_SEATS − Round 1 seats of the same college + course,
all quotas; round1_rows.json = the stored Round 1 body from seatmatrix-dump smraw=). They must fit in the line's vacancy,
and per college they must equal the PDF's footnote "*NN New Seats Added in <college>" (checked).

Checks: title (Date 05-12-2026, Final) + the 40 column headings on every page, every line's categories = REMAINING,
REMAINING ≤ TOTAL, every column (TOTAL, REMAINING, 31 categories) = the printed Total row, footnotes = new seats.
Store as its own body "Madhya Pradesh — Round 2 — State Counselling" (round_no 2, list_type vacancy → superseded=2);
the Round 1 body is never touched. Run with /usr/bin/python3 (PyMuPDF):
  madhya_pradesh_round2.py <govt.pdf> <private.pdf> <round1_rows.json> <cutoffs2025.json> <out.json>"""
import re, sys, os, json, ast, collections
import fitz
sys.path.insert(0, os.path.dirname(__file__))
from common import clean, grids, load_cuts, build, report

GOVT, PRIV, R1, CUTS, OUT = sys.argv[1:6]
_src = ast.parse(open(os.path.join(os.path.dirname(__file__), 'madhya_pradesh.py')).read())
_lit = {t.id: ast.literal_eval(n.value) for n in _src.body if isinstance(n, ast.Assign)
        for t in n.targets if isinstance(t, ast.Name) and t.id in ('SUBJECTS', 'DIPLOMA', 'HOSPITALS')}
SUBJECTS, DIPLOMA, HOSPITALS = _lit['SUBJECTS'], _lit['DIPLOMA'], _lit['HOSPITALS']
SUBJECTS.update({'immunohaematologyandbloodtransfusion': 'MD - Transfusion Medicine / Immuno-Haematology and Blood Transfusion',
                 'otorhinolaryngologyent': 'MS - ENT (Otorhinolaryngology)',
                 'nuclearmedicine': 'MD - Nuclear Medicine', 'palliativemedicine': 'MD - Palliative Medicine'})
DNB = {'generalmedicine': 'DNB - General Medicine (Post-MBBS)', 'paediatrics': 'DNB - Paediatrics (Post-MBBS)'}
COLLEGES = {  # PDF INST_NAME → standard name (= the Round 1 body / 2025 cut-offs)
    'ATAL BIHARI VAJPAYEE GOVERNMENT MEDICAL COLLEGE VIDISHA': 'Atal Bihari Vajpayee Government Medical College, Vidisha',
    'BIRSA MUNDA GOVERNMENT MEDICAL COLLEGE SHAHDOL': 'Government Medical College, Shahdol',
    'BUNDELKHAND MEDICAL COLLEGE SAGAR': 'Bundelkhand Medical College, Sagar',
    'CHHINDWARA INSTITUTE OF MEDICAL SCIENCES CHHINDWARA': 'Chhindwara Institute of Medical Sciences, Chhindwara',
    'Dr. Laxminarayan Pandey Government Medical College, Ratlam': 'Government Medical College, Ratlam',
    'GAJRA RAJA MEDICAL COLLEGE GWALIOR': 'Gajra Raja Medical College, Gwalior',
    'GANDHI MEDICAL COLLEGE BHOPAL': 'Gandhi Medical College, Bhopal',
    'GOVERMENT MEDICAL COLLEGE SATNA': 'Government Medical College, Satna',
    'GOVERNMENT MEDICAL COLLEGE DATIA': 'Government Medical College, Datia',
    'GWALIOR MANSIK AROGYSHALA GWALIOR': 'Gwalior Mansik Arogyashala, Gwalior',
    'MAHATMA GANDHI MEMORIAL MEDICAL COLLEGE INDORE': 'Mahatma Gandhi Memorial Medical College, Indore',
    'NANDKUMAR SINGH CHOUHAN GOVERNMENT MEDICAL COLLEGE KHANDWA': 'Nandkumar Singh Chauhan, Government Medical College, Khandwa',
    'NETAJI SUBHASH CHANDRA BOSE MEDICAL COLLEGE JABALPUR': 'Netaji Subhash Chandra Bose Medical College, Jabalpur',
    'SHRIMANT RAJMATA VIJAYARAJE SCINDIA MEDICAL COLLEGE SHIVPURI': 'Government Medical College, Shivpuri',
    'SHYAM SHAH MEDICAL COLLEGE REWA': 'Shyam Shah Medical College, Rewa',
    'District Hospital Bhopal': 'District Hospital, Bhopal, Madhya Pradesh',
    'AMALTAS INSTITUTE OF MEDICAL SCIENCES DEWAS': 'Amaltas Institute of Medical Sciences, Dewas',
    'CHIRAYU MEDICAL COLLEGE AND HOSPITAL BHOPAL': 'Chirayu Medical College and Hospital, Bairagarh, Bhopal',
    'INDEX MEDICAL COLLEGE HOSPITAL AND RESEARCH CENTER INDORE': 'Index Medical College Hospital and Research Centre, Indore',
    'LN MEDICAL COLLEGE BHOPAL': 'L.N. Medical College and Research Centre, Bhopal',
    'LNCT MEDICAL COLLEGE & SEWAKUNJ HOSPITAL, INDORE': 'LNCT Medical College and Sewakunj Hospital, Indore',
    'MAHAVEER INSTITUTE OF MEDICAL SCIENCE AND RESEARCH BHOPAL': 'Mahaveer Institute of Medical Sciences and Research, Bhopal',
    'PEOPLES COLLEGE OF MEDICAL SCIENCE BHOPAL': 'Peoples College of Medical Sciences and Research Centre, Bhanpur, Bhopal',
    'RAM KRISHNA MEDICAL COLLEGE HOSPITAL AND RESEARCH CENTRE, BHOPAL': 'Ram Krishna College Hospital and Research Centre, Bhopal',
    'RD GARDI MEDICAL COLLEGE UJJAIN': 'Ruxmaniben Deepchand Gardi Medical College, Ujjain',
    'RKDF MEDICAL COLLEGE HOSPITAL AND RESEARCH CENTRE BHOPAL': 'RKDF Medical College and Research Centre, Bhopal',
    'SRI AUROBINDO INSTITUTE OF MEDICAL SCIENCE INDORE': 'Sri Aurobindo Medical College and Post Graduate Institute, Indore',
    'SUKH SAGAR MEDICAL COLLEGE AND HOSPITAL JABALPUR': 'Sukh Sagar Medical College and Hospital, Jabalpur'}
COLLEGES.update(HOSPITALS)            # 'DH Bhopal', 'Civil Hospital Jabalpur', … (Round 1 spellings)
CATS = ['UR', 'SC', 'ST', 'OBC', 'EWS']
HEAD = (['INST_CODE', 'INST_NAME', 'INST_TYPE', 'COURSE', 'SUBJECT_CODE', 'SUBJECT', 'SUBJECTTYPE', 'TOTAL_SEATS',
         'REMAINING_SEATS'] + [f'{q}_{c}_{h}_OP_SEATS' for q in ('NON_INST', 'INST', 'IN') for c in CATS for h in ('X', 'HC')]
        + ['NRI_SEATS'])
key = lambda s: re.sub(r'[^a-z]', '', (s or '').lower())


def val(s):
    s = clean(s)
    if not s.isdigit():
        raise SystemExit(f'not a number: {s!r}')
    return int(s)


r1 = collections.Counter()
for x in json.load(open(R1)):
    if x.get('counselling_body', 'Madhya Pradesh — State Counselling') != 'Madhya Pradesh — State Counselling':
        raise SystemExit('round1_rows.json is not the MP Round 1 body')
    r1[(x['college_name'], x['course_name'])] += int(x['seats'])

rows, checks, lines = [], {}, []
for f, kind in ((GOVT, 'Govt'), (PRIV, 'Private')):
    doc = fitz.open(f)
    title = 'GOVT' if kind == 'Govt' else 'PRIVATE'
    total, foot, n = None, '', 0
    sums = [0] * (len(HEAD) - 7)
    for pi, page in enumerate(doc):
        g = grids(page)
        if len(g) != 1:
            raise SystemExit(f'{kind} p{pi + 1}: {len(g)} tables')
        g = [[clean(x) for x in r] for r in g[0]]
        if not re.fullmatch(rf'VACANCIES IN {title} \(MD/MS/DNB/POST MBBS PG DIP\. Courses\) FOR SECOND ROUND OF MP STATE '
                            r'NEET PG-2026 COUNSELLING \(Date- 05-12-2026\) -? ?Final', g[0][0]):
            raise SystemExit(f'{kind} p{pi + 1}: title changed: {g[0][0]!r}')
        if g[1] != HEAD:
            raise SystemExit(f'{kind} p{pi + 1}: column headings changed: {g[1]}')
        for r in g[2:]:
            if r[0] == 'Total':
                total = [val(x) for x in r[7:]]
                continue
            if r[0].startswith('*'):
                foot += ' ' + r[0]
                continue
            if not r[0].isdigit():
                raise SystemExit(f'{kind}: unexpected line {r[:8]}')
            if r[2] != kind:
                raise SystemExit(f'{kind}: INST_TYPE {r[2]!r} on {r[:6]}')
            n += 1
            v = [val(x) for x in r[7:]]
            sums = [a + b for a, b in zip(sums, v)]
            tot, rem, cells = v[0], v[1], dict(zip(HEAD[9:], v[2:]))
            if sum(v[2:]) != rem:
                raise SystemExit(f'{kind}: categories {sum(v[2:])} ≠ remaining {rem} on {r[:6]}')
            if rem > tot:
                raise SystemExit(f'{kind}: remaining above total on {r[:6]}')
            if r[1] not in COLLEGES:
                raise SystemExit(f'unknown institute {r[1]!r}')
            college, course_kind = COLLEGES[r[1]], r[3]
            if course_kind in ('MD', 'MS'):
                if key(r[5]) not in SUBJECTS:
                    raise SystemExit(f'unknown subject {r[5]!r}')
                course, section = SUBJECTS[key(r[5])], 'mdms'
                if not (course.startswith(course_kind + ' - ') or course.startswith('MD/MS')):
                    raise SystemExit(f'{course_kind} {r[5]!r} mapped to {course}')
            elif course_kind in ('POSTDIP', 'POSTDNB') and kind == 'Govt':
                table = DIPLOMA if course_kind == 'POSTDIP' else DNB
                if key(r[5]) not in table:
                    raise SystemExit(f'unknown {course_kind} subject {r[5]!r}')
                course, section = table[key(r[5])], ('diploma' if course_kind == 'POSTDIP' else 'dnb')
            else:
                raise SystemExit(f'unknown COURSE {course_kind!r} in the {kind} file')
            if kind == 'Govt':
                if any(cells[k] for k in cells if k.startswith('NON_INST') or k == 'NRI_SEATS'):
                    raise SystemExit(f'Govt line with non-institutional / NRI seats: {r[:6]}')
                if section != 'mdms' and any(cells[k] for k in cells if not k.startswith('IN_')):
                    raise SystemExit(f'district hospital seat outside the IN columns: {r[:6]}')
                qmap = ({'INST': 'State Quota', 'IN': 'In-service Quota'} if section == 'mdms' else
                        {'IN': 'Diploma Quota' if section == 'diploma' else 'DNB Quota'})
            else:
                qmap = {'NON_INST': 'State Quota (Non-Institutional)', 'INST': 'State Quota (Institutional)',
                        'IN': 'In-service Quota (Institutional)'}
            new = max(0, tot - r1.get((college, course), 0))
            if new > rem:
                raise SystemExit(f'{new} new seat(s) but only {rem} vacant on {r[:6]}')
            lines.append((kind, college, course, tot, r1.get((college, course), 0), new, rem))
            itype = 'Government Institute' if kind == 'Govt' else 'Private Institute'
            for col, k in cells.items():
                if not k:
                    continue
                if col == 'NRI_SEATS':
                    quota, cat = 'NRI Quota', ''
                else:
                    m = re.fullmatch(r'(NON_INST|INST|IN)_(UR|SC|ST|OBC|EWS)_(X|HC)_OP_SEATS', col)
                    quota, cat = qmap[m.group(1)], m.group(2) + ('-PwD' if m.group(3) == 'HC' else '')
                nn = min(new, k)
                new -= nn
                rows.append({'college': college, 'course': course, 'quota': quota, 'seats': k, 'section': section,
                             'category': cat, 'institute_type': itype, 'new_in_round': nn, 'file': kind})
    if total is None:
        raise SystemExit(f'{kind}: no Total row')
    for h, a, b in zip(HEAD[7:], sums, total):
        checks[f'{kind} | {h}'] = (a, b)
    checks[f'{kind} | lines'] = (n, {'Govt': 228, 'Private': 223}[kind])   # line counts as printed (S.No.-less export)
    # footnotes: "*15 New Seats Added in BUNDELKHAND MEDICAL COLLEGE SAGAR …" = new seats per college
    notes = re.findall(r'\*\s*(\d+) New Seats Added in (.+?)(?=\s*\*|$)', foot.strip())
    if not notes:
        raise SystemExit(f'{kind}: no "New Seats Added" footnotes')
    got = collections.Counter()
    for k_, c, co, t, a, nw, rm in lines:
        if k_ == kind:
            got[c] += nw
    for num, name in notes:
        if clean(name) not in COLLEGES:
            raise SystemExit(f'footnote college {name!r} unknown')
        checks[f'{kind} | new seats {COLLEGES[clean(name)]}'] = (got[COLLEGES[clean(name)]], int(num))
    named = {COLLEGES[clean(nm)] for _, nm in notes}
    for c, k in got.items():
        if k and c not in named:
            checks[f'{kind} | new seats {c} (no footnote)'] = (k, 0)

# merge rows that repeat (same college × course × quota × category, e.g. two INST_CODEs for one subject)
agg = collections.OrderedDict()
for x in rows:
    k = (x['college'], x['course'], x['quota'], x['category'])
    if k in agg:
        agg[k]['seats'] += x['seats']; agg[k]['new_in_round'] += x['new_in_round']
    else:
        agg[k] = dict(x)
rows = list(agg.values())

FAMILY = {'State Quota': ('Institutional Quota', 'Government Quota'), 'In-service Quota': ('Government Quota-Inservice',),
          'NRI Quota': ('NRI Quota',), 'In-service Quota (Institutional)': ('Private Quota-Inservice',),
          'State Quota (Institutional)': ('Institutional Quota',), 'State Quota (Non-Institutional)': ('Private Quota',),
          'Diploma Quota': ('Diploma',), 'DNB Quota': ('DNB',)}


def cat_match(x):          # as madhya_pradesh.py
    base, pwd = x['category'].split('-')[0], x['category'].endswith('PwD')
    pre = 'IN_' if x['quota'].startswith('In-service') else ''
    if not base:
        return ('UR/NRI/OP',)
    return ((f'{pre}{base}/PH/OP',) if pwd else ()) + (f'{pre}{base}/X/OP',)


cuts = load_cuts(CUTS, 'Madhya Pradesh')
out = build(rows, cuts, 'Madhya Pradesh', 'MP', lambda q: FAMILY[q], cat_match)
for o, x in zip(out, rows):
    o['new_in_round'] = x['new_in_round']
json.dump({'rows': out, 'checks': checks}, open(OUT, 'w'), ensure_ascii=False, indent=0)
report(out, checks)
for kind in ('Govt', 'Private'):
    ls = [x for x in lines if x[0] == kind]
    print(f'{kind}: lines {len(ls)} | TOTAL_SEATS {sum(x[3] for x in ls)} | Round 1 seats on these lines {sum(x[4] for x in ls)}'
          f' | vacant {sum(x[6] for x in ls)} | new seats {sum(x[5] for x in ls)}')
print('vacancies by section', {s: sum(r['seats'] for r in out if r['section'] == s) for s in ('mdms', 'diploma', 'dnb')},
      '| new_in_round', sum(r['new_in_round'] for r in out))
down = [(c, co, t, a) for _, c, co, t, a, nw, rm in lines if t < a]
if down:
    print('lines with FEWER seats than Round 1:', down)
gone = sorted(k for k in r1 if k not in {(c, co) for _, c, co, *_ in lines})
if gone:
    print('Round 1 lines not printed in Round 2:', len(gone), 'seats', sum(r1[k] for k in gone), gone)
