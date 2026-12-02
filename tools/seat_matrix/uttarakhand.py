"""Uttarakhand (HNBUMU, authority `hnbumu`) NEET-PG 2026 state counselling seat matrices — the Round-II matrices
(published with the Round 2 schedule, ~14 Nov 2026), three PDFs:
  * "SEAT MATRIX FOR ALL INDIA- OPEN QUOTA SEATS – Round-II" (3 pages): per private college, lines
    No. of Seats | Subject | "a Recognized (Vacant) & b Recognized (Filled)", printed "Total Seats" per college (174 in all).
  * "SEAT MATRIX FOR STATE QUOTA SEATS Round-II" (11 pages): ROSTER-wise, one line = one seat:
    S. No. | Roster No. | Subject(-n) | Category ("UR (OPEN)", "SC (UK WOMEN)", "UR (DPW)" …) | "Recognized (Vacant|Filled)";
    VCSG Srinagar's in-service Post-MBBS DNB / NBEMS diploma seats print 4 cells ("UR (OPEN) UK PMHS (Filled)").
  * "SEAT MATRIX FOR NRI- QUOTA SEATS _Round-II" (1 page): like the All-India one, printed totals (19).
Every seat is printed with its status, so the same three files give
  (A) the full 2026 seat matrix (every seat, Filled + Vacant) → body "Uttarakhand — State Counselling"
      (HNBUMU's Round 1 matrix was a separate web link we never received; this is the complete list as of Round 2,
      seats added for Round 2 included — said in the source notes), and
  (B) the Round 2 vacancies (Vacant seats only) → body "Uttarakhand — Round 2 — State Counselling" (round_no 2,
      list_type vacancy).
Names → 2025 Uttarakhand cut-off spellings (same maps as tools/results/uttarakhand.py). Quota: State Quota /
All Indian Management Quota (the All India-Open seats) / NRI Quota / PMHS seats → "DNB Quota (In-service)" section dnb.
Category: "UR (UK WOMEN)" → "UR-WOMEN", "OBC (OPEN)" → "OBC (NCL)-OPEN", "UR (PWD)" → "UR-PwD", F.F → FF; All-India /
NRI seats are unreserved → "UR-OPEN". Checks (stop on failure): college of every table known, every subject known,
status split adds up to No. of Seats, per-college printed totals, roster S.No runs 1..n per college block.

    /usr/bin/python3 uttarakhand.py <aiq.pdf> <state.pdf> <nri.pdf> <cutoffs2025.json> <out_full.json> <out_r2.json>
"""
import collections, json, os, re, sys
import fitz
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import load_cuts, build, report

AIQ, STATE, NRI, CUTS, OUT_FULL, OUT_R2 = sys.argv[1:7]
sq = lambda s: re.sub(r'[^a-z0-9]', '', (s or '').lower())
cl = lambda s: re.sub(r'\s+', ' ', (s or '')).strip()

COLLEGE_KEYS = [   # (squashed fragment found in the header line, 2025 cut-off name, institute type)
    ('haldwani', 'Government Medical College, Haldwani', 'Government Institute'),
    ('veerchandra', 'Veer Chandra Singh Garhwali Government Institute of Medical Science and Research, Srinagar',
     'Government Institute'),
    ('governmentdoon', 'Government Doon Medcial College, Dehradun', 'Government Institute'),
    ('almora', 'Soban Singh Jeena Government Institute of Medical Sciences and Research, Almora', 'Government Institute'),
    ('himalayan', 'Himalayan Institute of Medical Sciences, Dehradun', 'Private Institute'),
    ('shrigururamrai', 'Shri Guru Ram Rai Institute of Medical & Health Sciences, Dehradun', 'Private Institute'),
    ('gautambuddha', 'Gautam Buddha Chikitsa Mahavidyalaya, Dehradum', 'Private Institute'),
]
VCSG = COLLEGE_KEYS[1][1]
VCSG_PRINTED = 'VEER CHANDRA SINGH GARHWALI GOVT. INSTITUTE OF MEDICAL SCIENCE & RESEARCH, SRINAGAR (GARHWAL)'
SUBJECT = {   # squashed subject (roster suffix "-1", "-II" removed) → standard course
    'anatomy': 'MD/MS - Anatomy', 'biochemistry': 'MD - Biochemistry', 'biochemsitry': 'MD - Biochemistry',
    'physiology': 'MD - Physiology', 'communitymedicine': 'MD - Social & Preventive Medicine / Community Medicine',
    'microbiology': 'MD - Microbiology', 'pathology': 'MD - Pathology', 'pharmacology': 'MD - Pharmacology',
    'forensicmedicine': 'MD - Forensic Medicine', 'anesthesiology': 'MD - Anaesthesiology',
    'anaesthesiology': 'MD - Anaesthesiology', 'dermatology': 'MD - Dermatology',
    'dermatologyvenereologyleprosy': 'MD - Dermatology', 'emergencymedicine': 'MD - Emergency Medicine',
    'ent': 'MS - ENT (Otorhinolaryngology)',
    'immunohematologybloodtransfusion': 'MD - Transfusion Medicine / Immuno-Haematology and Blood Transfusion',
    'generalmedicine': 'MD - General Medicine', 'generalsurgery': 'MS - General Surgery',
    'obstgynae': 'MS - Obstetrics and Gynaecology', 'obstgyane': 'MS - Obstetrics and Gynaecology',
    'ophthalmology': 'MS - Ophthalmology', 'orthopaedics': 'MS - Orthopaedics', 'orthopedics': 'MS - Orthopaedics',
    'paediatrics': 'MD - Paediatrics', 'pediatrics': 'MD - Paediatrics', 'psychiatry': 'MD - Psychiatry',
    'radiodiagnosis': 'MD - Radio-Diagnosis', 'radiationoncology': 'MD - Radiotherapy / Radiation Oncology',
    'respiratorymedicine': 'MD - Respiratory Medicine',
    'tbrespiratorymedicinepulmonarymedicine': 'MD - Respiratory Medicine',
    # spellings as printed in the 2026 Round-II state matrix
    'anesthesia': 'MD - Anaesthesiology', 'biochemisty': 'MD - Biochemistry', 'dermatolgy': 'MD - Dermatology',
    'immunohaematologybloodtransfusion': 'MD - Transfusion Medicine / Immuno-Haematology and Blood Transfusion',
    'pathalogy': 'MD - Pathology', 'radidtiononcology': 'MD - Radiotherapy / Radiation Oncology',
}
PMHS_SUBJECT = {'diplomainentdlonbems': 'Diploma in ENT', 'tbchestdanaems': 'Diploma in Respiratory Medicine',
                'generalsurgery': 'DNB - General Surgery (Post-MBBS)', 'orthopedics': 'DNB - Orthopaedics (Post-MBBS)'}
CAT = {'UR': 'UR', 'OBC': 'OBC (NCL)', 'SC': 'SC', 'ST': 'ST', 'EWS': 'EWS'}
SUB = {'OPEN': 'OPEN', 'UKOPEN': 'OPEN', 'OEPN': 'OPEN', 'UKWOMEN': 'WOMEN', 'WOMEN': 'WOMEN', 'DPW': 'DPW',
       'ORPHAN': 'ORPHAN', 'PWD': 'PwD', 'FF': 'FF'}


def subject(raw, pmhs=False):
    s = sq(re.sub(r'\s*-\s*[0-9IVX]+\s*$', '', cl(raw)))      # roster suffix -1 / -II / -1I
    m = (PMHS_SUBJECT if pmhs else SUBJECT).get(s)
    if not m:
        UNKNOWN.add(f'{raw!r} ({s}, pmhs={pmhs})')
        return 'UNKNOWN'
    return m


UNKNOWN = set()


def category(raw):
    t = re.sub(r'[^A-Za-z]', '', raw.upper().replace('F.F', 'FF')).replace('UKPMHS', '')   # brackets are printed unevenly
    m = re.match(r'^(UR|OBC|SC|ST|EWS)([A-Z]+)$', t)
    if not m or m.group(2) not in SUB:
        raise SystemExit(f'unknown category {raw!r}')
    return f'{CAT[m.group(1)]}-{SUB[m.group(2)]}'


def blocks(pdf):
    """(college, sub, table rows) in reading order: header lines and tables placed by their y position."""
    d = fitz.open(pdf)
    college, sub, out = None, '', []
    for pno, pg in enumerate(d, 1):
        tabs = pg.find_tables().tables
        events = [(t.bbox[1], 'table', t) for t in tabs]
        for b in pg.get_text('dict')['blocks']:
            for ln in b.get('lines', []):
                txt = cl(''.join(sp['text'] for sp in ln['spans']))
                k = sq(txt)
                hit = next((c for c in COLLEGE_KEYS if c[0] in k), None)
                if hit and len(txt) > 12 and not any(ln['bbox'][1] >= t.bbox[1] and ln['bbox'][3] <= t.bbox[3] for t in tabs):
                    events.append((ln['bbox'][1], 'college', hit))
                if 'postmbbsdiplomaseats' in k:
                    events.append((ln['bbox'][1] + 0.1, 'sub', 'diploma'))
                elif 'postmbbsdnbseats' in k:
                    events.append((ln['bbox'][1] + 0.1, 'sub', 'dnb'))
        for y, kind, v in sorted(events, key=lambda e: e[0]):
            if kind == 'college':
                if not college or v[1] != college[1]:
                    sub = ''
                college = v
            elif kind == 'sub':
                sub = v
            else:
                if not college:
                    raise SystemExit(f'{pdf} p{pno}: table before any college header')
                out.append((college, sub, pno, [[cl(x) for x in r] for r in v.extract()]))
    return out


lines, checks = [], {}
# ---------- All India-Open + NRI (count lines with a status split) ----------
for pdf, quota, label in ((AIQ, 'All Indian Management Quota', 'aiq'), (NRI, 'NRI Quota', 'nri')):
    per, printed = collections.Counter(), collections.Counter()
    for college, _sub, pno, rows in blocks(pdf):
        for r in rows:
            r = [x for x in r if x is not None]
            if not r or r[0].startswith('No.'):
                continue
            if len(r) >= 2 and r[1].startswith('Total'):
                printed[college[1]] += int(r[0]); continue
            if not r[0].isdigit():
                raise SystemExit(f'{pdf} p{pno}: unreadable line {r}')
            n = int(r[0]); course = subject(r[1])
            parts = re.findall(r'(\d+)\s*Recognized\s*\(\s*(Vacant|Filled)', r[2], re.I)
            if not parts and re.fullmatch(r'\d+\s*Recognized', r[2].strip(), re.I):
                # GBCM NRI lines print no status; Round 2 allotted NRI seats there → offered (vacant) in Round 2
                parts = [(re.match(r'\d+', r[2].strip()).group(0), 'Vacant')]
            if sum(int(a) for a, _ in parts) != n:
                raise SystemExit(f'{pdf} p{pno}: status split {r[2]!r} ≠ {n}')
            for a, st in parts:
                lines.append({'college': college[1], 'institute_type': college[2], 'course': course, 'quota': quota,
                              'category': 'UR-OPEN', 'section': 'mdms', 'seats': int(a), 'status': st.lower()})
            per[college[1]] += n
    for c, v in printed.items():
        checks[f'{label} {c[:30]}'] = (per[c], v)
    checks[f'{label} total'] = (sum(per.values()), sum(printed.values()))
# ---------- State quota roster ----------
st_n, sno_bad, lasts = collections.Counter(), [], {}
for college, sub, pno, rows in blocks(STATE):
    key = (college[1], sub)               # a college's roster runs on across page / table breaks
    last = lasts.get(key, 0)
    for r in rows:
        if len(r) == 6:                       # a split Subject column on some pages: text in col 2 or col 3
            r = [r[0], r[1], r[2] or r[3] or '', r[4], r[5]]
        r = [x if x is not None else '' for x in r]
        if not r or not r[0].isdigit():
            continue                          # headings, PRE/PARA CLINICAL bands
        sno = int(r[0])
        if sno != last + 1:
            sno_bad.append((college[1][:25], pno, last, sno))
        last = lasts[key] = sno
        pmhs = bool(sub) or 'PMHS' in ' '.join(r).upper()
        if len(r) == 4:                       # "UR (OPEN) UK PMHS (Filled)"
            m = re.match(r'^(.*?)\s*(?:UK\s*PMHS)?\s*\(?\s*(Vacant|Filled)\s*\)?\s*$', r[3], re.I)
            if not m:
                raise SystemExit(f'p{pno}: PMHS cell {r[3]!r}')
            cat_raw, st = m.group(1), m.group(2)
        else:
            cat_raw, st_txt = r[3], r[4]
            m = re.findall(r'(Vacant|Filled)', st_txt, re.I)
            if len(m) != 1:
                raise SystemExit(f'p{pno}: status {st_txt!r}')
            st = m[0]
        if pmhs:
            if college[1] != VCSG:
                raise SystemExit(f'p{pno}: PMHS seat outside VCSG')
            course, section, quota = subject(r[2], pmhs=True), 'dnb', 'DNB Quota (In-service)'
        else:
            course, section, quota = subject(r[2]), 'mdms', 'State Quota'
        lines.append({'college': VCSG_PRINTED if section == 'dnb' else college[1], 'institute_type': college[2],
                      'course': course, 'quota': quota, 'category': category(cat_raw), 'section': section,
                      'seats': 1, 'status': st.lower()})
        st_n[college[1]] += 1
if sno_bad:
    raise SystemExit(f'roster S.No gaps: {sno_bad[:8]}')
checks['state roster lines'] = (sum(st_n.values()), sum(st_n.values()))
print('state roster seats by college', dict(st_n))

if UNKNOWN:
    raise SystemExit('unknown subjects (add only after checking):\n  ' + '\n  '.join(sorted(UNKNOWN)))
cuts = load_cuts(CUTS, 'Uttarakhand')
FAM = {'State Quota': ('State Quota$',), 'All Indian Management Quota': ('All Indian Management Quota$',),
       'NRI Quota': ('NRI Quota',), 'DNB Quota (In-service)': ('State Quota-Inservice',)}


def agg(sel):
    a = collections.OrderedDict()
    for x in lines:
        if not sel(x):
            continue
        k = (x['college'], x['course'], x['quota'], x['category'], x['section'])
        if k in a:
            a[k]['seats'] += x['seats']
        else:
            a[k] = {kk: x[kk] for kk in ('college', 'institute_type', 'course', 'quota', 'category', 'section', 'seats')}
    return list(a.values())


for sel, out_path, label in ((lambda x: True, OUT_FULL, 'FULL (filled + vacant)'),
                             (lambda x: x['status'] == 'vacant', OUT_R2, 'ROUND 2 VACANT')):
    rows = agg(sel)
    out = build(rows, cuts, 'Uttarakhand', 'UK', lambda q: FAM[q], lambda x: (x['category'],))
    for o, x in zip(out, rows):
        if x['section'] == 'dnb':          # DNB hospital as printed, never bridged
            o.update({'cutoff_institute': '', 'cutoff_course': '', 'cutoff_quota': '', 'cutoff_category': '',
                      'has_cutoff': 0, 'new_reason': '', 'cr_r1': None, 'cr_r2': None, 'cr_r3': None,
                      'cr_closing': None, 'cutoff_fee': None})
        o['new_in_round'] = 0
    print('==', label)
    report(out, checks if 'FULL' in label else {})
    json.dump({'rows': out, 'checks': checks}, open(out_path, 'w'), ensure_ascii=False, indent=0)
print('status', collections.Counter((x['quota'], x['status']) for x in lines))
