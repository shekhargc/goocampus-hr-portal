"""Bihar (BCECEB, authority `bceceb`) PGMAC-2026 REVISED seat matrix, Round 1 (pdf_Seat/REV_PGMAC26_SM_R1.pdf, 21 pages,
text layer, kept in ~/goocampus-news/pdf/bihar_pgmac26_1202/) → body "Bihar — State Counselling" (the full Round 1 matrix;
the Round 2 vacant list is its own body, bihar_round2.py).

Five statements, one table per page (page ranges checked by their column headings):
  p1-7   Govt colleges, Degree: College | Course | Seats | UR F_UR SC F_SC ST F_ST EBC F_EBC BC F_BC RCG EWS F_EWS | Total | DQ
         → Government Quota, '<CAT>-OPEN' / '<CAT>-FEMALE' (F_ columns), section mdms. Grand Total row checked.
  p8-9   Govt colleges, Diploma (Open list p8 / Remote list p9): + 'State Quota Seats Total' + '50% … Open Seats'; the
         category cells (= 50%) are the seats of that list → Government Quota, section diploma (open + remote seats of the
         same college/course/category add up — 2025 cut-offs carry one Government Quota). 'P.M.C. + D.M.C. … Total' checked.
  p10-11 Post-MBBS DNB for in-service doctors: TOTAL | AIQ | State Quota | Converted from Post Diploma | Total State | UR SC ST
         EBC BC RCG EWS | Total | DQ → DNB Quota, '<CAT>-OPEN', section dnb, hospital EXACTLY as printed. TOTAL row checked.
  p12-13 Post-MBBS Diploma (NBEMS): State Quota | UR SC ST EBC BC RCG EWS | Total | DQ → DNB Quota, 'Diploma in X', dnb.
  p14-21 Private colleges: UNRESERVED | <minority column> | NRI 15% | Total → Private Quota-General / UR-OPEN, Private
         Quota-Muslim Minority / MM ("MUSLIM MINORITY 50%"), Private Quota-Sikh Minority / SM ("SIKH MINORITY 30 %"),
         NRI Quota / NRI; a plain "MINORITY" column must be 0. 'SUB TOTAL' row (438 / 122 / 88 / 648) checked.
DQ (disabled quota) is a sub-count of the same seats ("Total Seats are inclusive of Disabled Quota Seats") — not separate
lines. Two rows print college + course in ONE cell (SADAR HOSPITAL BHAGALPUR GEN. MEDICINE, RAJENDRA NAGAR EYE HOSPITAL
D.O. (NBEMS)) — split on the known course name. Every line: category cells add up to its Total. Unknown name → stop.
    /usr/bin/python3 bihar.py <REV_PGMAC26_SM_R1.pdf> <cutoffs2025.json> <out.json>"""
import collections, hashlib, json, os, re, sys
import fitz
sys.path.insert(0, os.path.dirname(__file__))
from common import load_cuts, build, report

PDF, CUTS, OUT = sys.argv[1:4]
SHA = '9f2b60d50a58b09cb7464e6718555a4db5b5d66d7828d5d43bf4ba3609e79ba4'
data = open(PDF, 'rb').read()
if hashlib.sha256(data).hexdigest() != SHA:
    raise SystemExit('not the REV_PGMAC26_SM_R1.pdf this reader was written for')
cl = lambda c: re.sub(r'\s+', ' ', c or '').strip()

GOVT = {'A.N.M.M.C. GAYA': 'Anugrah Narayan Magadh Medical College, Gaya',
        'BMIMS, PAWAPURI,NALANDA': 'Bhagwan Mahavir Institute of Medical Sciences, Pawapuri, Nalanda, Bihar',
        'D.M.C.DARBHANGA': 'Darbhanga Medical College, Laheriasarai', 'G.M.C. BETTIAH': 'Goverment Medical College, Bettiah',
        'I.G.I.M.S. PATNA': 'Indira Gandhi Institute of Medical Sciences, Patna',
        'J.L.N.M.C. BHAGALPUR': 'Jawaharlal Nehru Medical College, Bhagalpur', 'N.M.C. PATNA': 'Nalanda Medical College, Patna',
        'P.M.C.PATNA': 'Patna Medical College, Patna', 'S.K.M.C. MUZAFFARPUR': 'Sri Krishna Medical College and Hospital, Muzaffarpur'}
PRIVATE = {'K.M.C. KATIHAR': 'Katihar Medical College, Katihar',
           'LORD BUDHA KOSHI MEDICAL COLLEGE & HOSPITAL, SAHARSA': 'Lord Buddha Koshi Medical College and Hospital, Saharsa',
           'MADHUBANI MEDICAL COLLEGE, MADHUBANI': 'Madhubani Medical College, Madhubani',
           'MGMMC & LSK HOS, KISHANGANJ': 'Mata Gujri Memorial Medical College, Kishanganj',
           'N.M.C &.H, SASARAM': 'Narayan Medical College & Hospital, Sasaram',
           'NETAJI SUBHAS MEDICAL COLLEGE & HOSPITAL, BIHTA': 'Netaji Subhas Medical College & Hospital, Amhara, Bihta, Patna',
           'RDJM MEDICAL COLLEGE & HOSPITAL, MUZAFFARPUR': 'Radha Devi Jageshwari Memorial Medical College and Hospital, Muzaffarpur',
           'SHRI NARAYAN MEDICAL INSTITUTE AND HOSPITAL': 'Shri Narayan Medical Institute & Hospital, Saharsa'}
DEG = {'ANAESTHESIOLOGY': 'MD - Anaesthesiology', 'ANATOMY': 'MD/MS - Anatomy', 'BIOCHEMISTRY': 'MD - Biochemistry',
       'COMMUNITY MEDICINE': 'MD - Social & Preventive Medicine / Community Medicine', 'DERMATOLOGY': 'MD - Dermatology',
       'E.N.T.': 'MS - ENT (Otorhinolaryngology)', 'EMERGENCY MEDICINE': 'MD - Emergency Medicine', 'F.M.T.': 'MD - Forensic Medicine',
       'GEN. MEDICINE': 'MD - General Medicine', 'GEN. SURGERY': 'MS - General Surgery', 'MICROBIOLOGY': 'MD - Microbiology',
       'OBST. & GYNAE.': 'MS - Obstetrics and Gynaecology', 'OPHTHALMOLOGY': 'MS - Ophthalmology', 'ORTHOPAEDICS': 'MS - Orthopaedics',
       'PAEDIATRICS': 'MD - Paediatrics', 'PATHOLOGY': 'MD - Pathology', 'PHARMACOLOGY': 'MD - Pharmacology',
       'PHY.MED.& REHAB.': 'MD - Physical Medicine and Rehabilitation', 'PHYSIOLOGY': 'MD - Physiology', 'PSYCHIATRY': 'MD - Psychiatry',
       'RADIATION ONCOLOGY': 'MD - Radiotherapy / Radiation Oncology', 'RADIO DIAGNOSIS': 'MD - Radio-Diagnosis',
       'RESPIRATORY MEDICINE': 'MD - Respiratory Medicine'}
DNB = {k: 'DNB - ' + v.split(' - ', 1)[1].replace('Radio-Diagnosis', 'Radio Diagnosis') + ' (Post-MBBS)' for k, v in DEG.items()}
DNB.update({'COMMUNITY MEDICINE': 'DNB - Community Medicine (Post-MBBS)', 'RADIATION ONCOLOGY': 'DNB - Radiation Oncology (Post-MBBS)',
            'OBST. & GYNAE.': 'DNB - Obstetrics and Gynaecology (Post-MBBS)'})     # same names as the Bihar results / Round 2
DIP = {'D.A.': 'Diploma in Anaesthesiology', 'D.M.R.D.': 'Diploma in Radio Diagnosis', 'DIP (MICROBIOLOGY )': 'Diploma in Microbiology',
       'DIP(PMR)': 'Diploma in Physical Medicine and Rehabilitation',
       'Diploma in Tuborculosis and Chest Disease': 'Diploma in Respiratory Medicine'}
NBDIP = {'D.A.(NBEMS)': 'Diploma in Anaesthesiology', 'D.C.H.(NBEMS)': 'Diploma in Child Health / Paediatrics',
         'D.G.O.(NBEMS)': 'Diploma in Obstetrics and Gynaecology', 'DLO(NBEMS)': 'Diploma in ENT', 'DMRD(NBEMS)': 'Diploma in Radio Diagnosis',
         'D.O. (NBEMS)': 'Diploma in Ophthalmology'}
MERGED = {'SADAR HOSPITAL BHAGALPUR GEN. MEDICINE': ('SADAR HOSPITAL BHAGALPUR', 'GEN. MEDICINE'),
          'RAJENDRA NAGAR EYE HOSPITAL D.O. (NBEMS)': ('RAJENDRA NAGAR EYE HOSPITAL', 'D.O. (NBEMS)')}
G_CATS = ['UR', 'F_UR', 'SC', 'F_SC', 'ST', 'F_ST', 'EBC', 'F_EBC', 'BC', 'F_BC', 'RCG', 'EWS', 'F_EWS']
D_CATS = ['UR', 'SC', 'ST', 'EBC', 'BC', 'RCG', 'EWS']
SECTION = lambda p: 'govt' if p <= 7 else 'dip' if p <= 9 else 'dnb' if p <= 11 else 'nbdip' if p <= 13 else 'pvt'
WIDTH = {'govt': 18, 'dip': 19, 'dnb': 16, 'nbdip': 12, 'pvt': 6}

doc = fitz.open(stream=data, filetype='pdf')
if len(doc) != 21:
    raise SystemExit(f'{len(doc)} pages')
lines, unknown, checks, dq = [], collections.Counter(), {}, collections.Counter()
sec_sum = collections.defaultdict(collections.Counter)
num = lambda s, w: int(s) if s.isdigit() else (0 if s == '' and w in ('dq', 'g', 'd', 'n', 'p') else (_ for _ in ()).throw(SystemExit(f'not a number {s!r} ({w})')))   # a blank category cell = 0 (SADAR HOSPITAL BANKA UR, Netaji minority); the line must still add up
for pno, page in enumerate(doc, 1):
    s = SECTION(pno)
    tabs = page.find_tables().tables
    if len(tabs) != 1:
        raise SystemExit(f'p{pno}: {len(tabs)} tables')
    pvt_minor = None
    for r in tabs[0].extract():
        r = [cl(x) for x in r]
        if len(r) != WIDTH[s]:
            raise SystemExit(f'p{pno} ({s}): row with {len(r)} cells')
        a, b = r[0], r[1]
        if s == 'pvt' and r[2] == 'UNRESERVED':
            pvt_minor = r[3]; continue
        if a in MERGED and not b:
            a, b = MERGED[a]
        if a == 'College' or not any(r[2:]) or a in ('POST MBBS DNB COURSE', 'POST MBBS DIPLOMA COURSE'):
            continue
        if s == 'govt' and a == 'Grand Total':
            checks['govt Grand Total'] = (None, [int(x) for x in r[2:18]]); continue      # Seats, 13 categories, Total, DQ
        if s == 'dip' and a.startswith('P.M.C. + D.M.C. Diploma'):
            checks[f'diploma {a}'] = (None, int(r[17])); continue
        if s in ('dnb', 'nbdip') and a == 'TOTAL':
            checks[f'{s} TOTAL'] = (None, int(r[-2])); continue
        if s == 'pvt' and r[-1] == 'SUB TOTAL' or (s == 'pvt' and a == 'SUB TOTAL'):
            checks['private SUB TOTAL'] = (None, [int(x) for x in r[2:6] if x.isdigit()]); continue
        if not b or 'Total' in a or 'TOTAL' in a:
            continue                                                   # per-college sub-total rows
        if s == 'govt':
            college, course = GOVT.get(a), DEG.get(b)
            vals = [num(x, 'g') for x in r[3:16]]
            tot, seats = num(r[16], 't'), num(r[2], 's')
            if sum(vals) != tot or tot != seats:
                raise SystemExit(f'p{pno}: govt line does not add up {r}')
            dq['govt'] += num(r[17], 'dq')
            for c, n in zip(G_CATS, vals):
                if n:
                    lines.append((s, college, course, 'Government Quota', (c[2:] + '-FEMALE') if c.startswith('F_') else c + '-OPEN', n, 'mdms', a, b))
        elif s == 'dip':
            college, course = GOVT.get(a), DIP.get(b)
            vals = [num(x, 'd') for x in r[4:17]]
            tot = num(r[17], 't')
            if sum(vals) != tot or tot != num(r[3], 'h'):
                raise SystemExit(f'p{pno}: diploma line does not add up {r}')
            dq['dip'] += num(r[18], 'dq')
            for c, n in zip(G_CATS, vals):
                if n:
                    lines.append((s, college, course, 'Government Quota', (c[2:] + '-FEMALE') if c.startswith('F_') else c + '-OPEN', n, 'diploma', a, b))
        elif s in ('dnb', 'nbdip'):
            course = (DNB if s == 'dnb' else NBDIP).get(b)
            college = a if a else None
            off = 7 if s == 'dnb' else 3
            vals = [num(x, 'n') for x in r[off:off + 7]]
            tot = num(r[off + 7], 't')
            if sum(vals) != tot or tot != num(r[off - 1], 'st'):
                raise SystemExit(f'p{pno}: {s} line does not add up {r}')
            dq[s] += num(r[off + 8], 'dq')
            for c, n in zip(D_CATS, vals):
                if n:
                    lines.append((s, college, course, 'DNB Quota', c + '-OPEN', n, 'dnb', a, b))
        else:
            college, course = PRIVATE.get(a), DEG.get(b)
            ur, mi, nri, tot = (num(x, 'p') for x in r[2:6])
            if ur + mi + nri != tot:
                raise SystemExit(f'p{pno}: private line does not add up {r}')
            mq = {'MUSLIM MINORITY 50%': ('Private Quota-Muslim Minority', 'MM'), 'SIKH MINORITY 30 %': ('Private Quota-Sikh Minority', 'SM')}.get(pvt_minor)
            if mi and not mq:
                unknown[f'minority seats under column {pvt_minor!r} at {a}'] += 1
            for (q, c), n in ((('Private Quota-General', 'UR-OPEN'), ur), (mq or (None, None), mi), (('NRI Quota', 'NRI'), nri)):
                if n:
                    lines.append((s, college, course, q, c, n, 'mdms', a, b))
        for ok, what in ((college, f'{s} college {a}'), (course, f'{s} course {b}')):
            if not ok:
                unknown[what] += 1
if unknown:
    raise SystemExit('NOT IN THE MAPS:\n  ' + '\n  '.join(f'{k} x{v}' for k, v in sorted(unknown.items())))
for s, _c, _co, _q, _cat, n, *_ in lines:
    sec_sum[s]['seats'] += n
g = collections.Counter()
for s, _c, _co, _q, cat, n, *_ in lines:
    if s == 'govt':
        g[cat] += n
gt = checks['govt Grand Total'][1]
checks['govt Grand Total'] = (sec_sum['govt']['seats'], gt[0])
for i, c in enumerate(G_CATS):
    checks[f'govt {c}'] = (g[(c[2:] + '-FEMALE') if c.startswith('F_') else c + '-OPEN'], gt[1 + i])
checks['govt DQ (inside)'] = (dq['govt'], gt[15])
ko = [k for k in checks if k.startswith('diploma ')]
dip_total = sum(v[1] for k, v in checks.items() if k.startswith('diploma '))
for k in ko:
    del checks[k]
checks['diploma open + remote'] = (sec_sum['dip']['seats'], dip_total)
checks['dnb TOTAL'] = (sec_sum['dnb']['seats'], checks['dnb TOTAL'][1])
checks['nbdip TOTAL'] = (sec_sum['nbdip']['seats'], checks['nbdip TOTAL'][1])
pv = collections.Counter()
for s, _c, _co, q, _cat, n, *_ in lines:
    if s == 'pvt':
        pv['UR' if q == 'Private Quota-General' else 'NRI' if q == 'NRI Quota' else 'MIN'] += n
st = checks['private SUB TOTAL'][1]
checks['private SUB TOTAL'] = (sec_sum['pvt']['seats'], st[3])
checks['private UNRESERVED'] = (pv['UR'], st[0]); checks['private MINORITY'] = (pv['MIN'], st[1]); checks['private NRI'] = (pv['NRI'], st[2])

agg = collections.OrderedDict()
for s, college, course, q, cat, n, sec, a, b in lines:
    k = (college, course, q, cat)
    if k in agg:
        agg[k]['seats'] += n
    else:
        agg[k] = {'college': college, 'course': course, 'quota': q, 'category': cat, 'seats': n, 'section': sec,
                  'institute_type': 'Private Institute' if s == 'pvt' else 'Government Institute'}
rows = list(agg.values())
cuts = load_cuts(CUTS, 'Bihar')
FAM = {'Government Quota': ('Government Quota$',), 'Private Quota-General': ('Private Quota-General',),
       'Private Quota-Muslim Minority': ('Private Quota-Muslim Minority',), 'Private Quota-Sikh Minority': ('Private Quota-Sikh Minority',),
       'NRI Quota': ('NRI Quota',), 'DNB Quota': ('DNB',)}
out = build(rows, cuts, 'Bihar', 'BR', lambda q: FAM[q], lambda x: (x['category'],))
for o in out:
    if o['section'] == 'dnb':
        o['cutoff_institute'] = ''
json.dump({'rows': out, 'checks': checks, 'dq': dict(dq)}, open(OUT, 'w'), ensure_ascii=False, indent=0)
print('sections', {k: v['seats'] for k, v in sec_sum.items()}, 'DQ inside', dict(dq))
report(out, checks)
