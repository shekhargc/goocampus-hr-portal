"""Bihar (BCECEB, authority `bceceb`) PGMAC-2026 seat allotment result → rows for POST /api/pg/results/ingest.

Sources (public PDFs on bceceboard.bihar.gov.in, kept in ~/goocampus-news/pdf/bihar_pgmac26_1202/ with SHA256SUMS.txt):
  Round 1  pdf_Result/PGMAC26_ALT_R1.pdf      "SEAT ALLOTMENT RESULT OF PGMAC-2026 ROUND-1", 06-11-2026, 10 pages
  Round 2  pdf_Result/REV_PGMAC26_ALT_R2.pdf  "REVISED SEAT ALLOTMENT RESULT OF PGMAC-2026 (ROUND-2)", 30-11-2026, 11 pages
           (the 28-11-2026 Round 2 result was WITHDRAWN by BCECEB for an error — Advt. BCECEB(PGMAC)-2026/06 — so only
           the revised list is read; this reader refuses any other Round 2 file.)
One table per page, 26 columns (Round 2: + STATUS): COURSE TYPE, PGMAC ID, NEET ROLL, NEET APL, NEET AIR, NEET SCORE,
NAME, GENDER, CATEGORY, NEET CAT, DEGREE RANK ×4 (UR/CAT/RCG/DQ), DIPLOMA-OPEN RANK ×4, DIPLOMA-REMOTE RANK ×4,
INSTITUTE, BRANCH, ALLOTTED CAT, REMARK [, STATUS].
PERSONAL DATA: PGMAC ID, NEET roll, NEET application no., name and gender are never read into the output.

Ranks: rank = the BCECEB state merit rank — the UR rank of the list the seat was allotted from (DEGREE / DNB DEGREE →
degree list; DIPLOMA OPEN / DNB DIPLOMA → diploma-open list; DIPLOMA REMOTE → remote list); rank_ai = NEET AIR.
Quota / category (2025 Bihar cut-off spellings):
  govt college DEGREE / DIPLOMA → Government Quota, category <ALLOTTED CAT>-OPEN, or -FEMALE when the remark ends
      "- Female" (2025: UR/BC/EBC/SC/ST/EWS/RCG/DQ-OPEN|FEMALE)
  private college → UR: Private Quota-General / UR-OPEN (2025 has no private female split; the remark is kept);
      MM: Private Quota-Muslim Minority / MM; SM: Private Quota-Sikh Minority / SM; NRI: NRI Quota / NRI
  DNB DEGREE → section dnb, 'DNB - <specialty> (Post-MBBS)'; DNB DIPLOMA → section dnb, 'Diploma in <specialty>'
      (as UP / Odisha / MP post-MBBS NBEMS seats); quota 'DNB Quota'; hospital EXACTLY as printed (never matched).
Round 2 STATUS: Fresh Allotment → fresh, Seat Upgrade → upgraded, Seat Retained → retained (the list prints no earlier
seat, so prev_* stay empty).
Checks (stop on failure): file sha256, title + date on page 1, one table per page, the same header row on every page,
'Page No:- n / N' on every page, every institute / branch / category / remark pattern in the maps, the list rank column
present, AIR numeric, Round 2 every row has a known STATUS.
Run with /usr/bin/python3 (PyMuPDF):
    bihar.py <allotment.pdf> <out.json> --round "Round 1"|"Round 2" [--status provisional|final] [--post]
--post sends the body to STAGING /api/pg/results/ingest (X-News-Key from ~/.goocampus/news_ingest.json)."""
import base64, collections, hashlib, json, os, re, sys, urllib.request
import fitz

args = sys.argv[1:]
opt = {'--round': None, '--status': 'provisional'}
POST = '--post' in args
args = [a for a in args if a != '--post']
for f in ('--round', '--status'):
    if f in args:
        i = args.index(f); opt[f] = args[i + 1]; del args[i:i + 2]
if len(args) != 2 or opt['--round'] not in ('Round 1', 'Round 2'):
    raise SystemExit(__doc__)
PDF, OUT = args
RND = opt['--round']
FILES = {'Round 1': ('8147f37dfdb73f53731495a26bdb20314ef6b45a5c759d84b4016ca38d9812f8',
                     'SEAT ALLOTMENT RESULT OF PGMAC-2026 ROUND-1', '06-11-2026', '2026-11-06'),
         'Round 2': ('0dbee72034eaa0d41baaf30d7f77fe388472553789f9e251b7a595212a5dc0be',
                     'REVISED SEAT ALLOTMENT RESULT OF PGMAC-2026 (ROUND-2)', '30-11-2026', '2026-11-30')}
SHA, TITLE, DATE, PUB = FILES[RND]
data = open(PDF, 'rb').read()
if hashlib.sha256(data).hexdigest() != SHA:
    raise SystemExit(f'{PDF}: not the {RND} file this reader was written for ({TITLE}, {DATE})')

HEAD = ['COURSE TYPE', 'PGMAC ID', 'NEET ROLL', 'NEET APL', 'NEET AIR', 'NEET SCORE', 'NAME', 'GENDER', 'CATEGORY',
        'NEET CAT', 'DEGREE RANK', '', '', '', 'DIPLOMA{s}OPEN RANK', '', '', '', 'DIPLOMA{s}REMOTE RANK', '', '', '',
        'INSTITUTE', 'BRANCH', 'ALLOTTED CAT', 'REMARK']
HEAD = [h.format(s='-' if RND == 'Round 1' else ' ') for h in HEAD] + (['STATUS'] if RND == 'Round 2' else [])

GOVT = {  # printed → 2025 Bihar cut-off institute
    'A.N.M.M.C. GAYA': 'Anugrah Narayan Magadh Medical College, Gaya',
    'B.M.I.M.S,PAWAPURI, NALANDA': 'Bhagwan Mahavir Institute of Medical Sciences, Pawapuri, Nalanda, Bihar',
    'D.M.C.LAHERIASARAI': 'Darbhanga Medical College, Laheriasarai',
    'G.M.C., BETTIAH': 'Goverment Medical College, Bettiah',
    'I.G.I.M.S. PATNA': 'Indira Gandhi Institute of Medical Sciences, Patna',
    'J.L.N.M.C. BHAGALPUR': 'Jawaharlal Nehru Medical College, Bhagalpur',
    'N.M.C. PATNA': 'Nalanda Medical College, Patna',
    'P.M.C.PATNA': 'Patna Medical College, Patna',
    'S.K.M.C. MUZAFFARPUR': 'Sri Krishna Medical College and Hospital, Muzaffarpur'}
PRIVATE = {
    'K.M.C. KATIHAR': 'Katihar Medical College, Katihar',
    'LORD BUDHA KOSHI MEDICAL COLLEGE & HOSPITAL, SAHARSA': 'Lord Buddha Koshi Medical College and Hospital, Saharsa',
    'MADHUBANI MEDICAL COLLEGE , MADHUBANI': 'Madhubani Medical College, Madhubani',
    'MGMMC & LSK HOS, KISHANGANJ': 'Mata Gujri Memorial Medical College, Kishanganj',
    'N.M.C &.H, SASARAM': 'Narayan Medical College & Hospital, Sasaram',
    'NETAJI SUBHAS MEDICAL COLLEGE & HOSPITAL': 'Netaji Subhas Medical College & Hospital, Amhara, Bihta, Patna',
    'RDJM MEDICAL COLLEGE & HOSPITAL, MUZAFFARPUR': 'Radha Devi Jageshwari Memorial Medical College and Hospital, Muzaffarpur',
    'SHREE NARAYAN MEDICAL INSTITUTE AND HOSPITAL SAHARSA': 'Shri Narayan Medical Institute & Hospital, Saharsa'}
DEGREE = {
    'Anaesthesiology': 'MD - Anaesthesiology', 'Anatomy': 'MD/MS - Anatomy', 'Biochemistry': 'MD - Biochemistry',
    'COMMUNITY MEDICINE': 'MD - Social & Preventive Medicine / Community Medicine', 'DERMATOLOGY': 'MD - Dermatology',
    'E.N.T.': 'MS - ENT (Otorhinolaryngology)', 'EMERGENCY MEDICINE': 'MD - Emergency Medicine',
    'F.M.T.': 'MD - Forensic Medicine', 'General Medicine': 'MD - General Medicine', 'General Surgery': 'MS - General Surgery',
    'Microbiology': 'MD - Microbiology', 'OBS & GYNAE': 'MS - Obstetrics and Gynaecology', 'OPHTHALMOLOGY': 'MS - Ophthalmology',
    'Orthopaedics': 'MS - Orthopaedics', 'PHY.MED.& REHAB.': 'MD - Physical Medicine and Rehabilitation',
    'Paediatrics': 'MD - Paediatrics', 'Pathology': 'MD - Pathology', 'Pharmacology': 'MD - Pharmacology',
    'Physiology': 'MD - Physiology', 'Psychiatry': 'MD - Psychiatry', 'RADIATION ONCOLOGY': 'MD - Radiotherapy / Radiation Oncology',
    'RESPIRATORY MEDICINE': 'MD - Respiratory Medicine', 'Radiodiagnosis': 'MD - Radio-Diagnosis'}
DIPLOMA = {'D.A.': 'Diploma in Anaesthesiology', 'D.M.R.D.': 'Diploma in Radio Diagnosis',
           'DIP. P.M.R.': 'Diploma in Physical Medicine and Rehabilitation',
           'Diploma in Tuborculosis and Chest Disease': 'Diploma in Respiratory Medicine',   # 2025 Bihar spelling
           'D.C.H.': 'Diploma in Child Health / Paediatrics', 'D.G.O.': 'Diploma in Obstetrics and Gynaecology',
           'D.O./D.O.M.S.': 'Diploma in Ophthalmology'}
DNB_DEG = {k: 'DNB - ' + v.split(' - ', 1)[1].replace('Radio-Diagnosis', 'Radio Diagnosis') + ' (Post-MBBS)'
           for k, v in DEGREE.items()}
DNB_DEG['COMMUNITY MEDICINE'] = 'DNB - Community Medicine (Post-MBBS)'
DNB_DEG['RADIATION ONCOLOGY'] = 'DNB - Radiation Oncology (Post-MBBS)'
DNB_DEG['OBS & GYNAE'] = 'DNB - Obstetrics and Gynaecology (Post-MBBS)'
LIST_COL = {'DEGREE': 0, 'DNB DEGREE': 0, 'DIPLOMA OPEN': 1, 'DNB DIPLOMA': 1, 'DIPLOMA REMOTE': 2}
LIST_TAG = {0: 'DEGREE', 1: 'DIPLOMA', 2: 'REMOTE'}
CATS = {'UR', 'BC', 'EBC', 'SC', 'ST', 'EWS', 'RCG', 'DQ', 'MM', 'SM', 'NRI'}
CAND = {'GN': 'UR', 'UR': 'UR', 'BC': 'BC', 'EB': 'EBC', 'SC': 'SC', 'ST': 'ST', 'EW': 'EWS'}
STATUS = {'Fresh Allotment': 'fresh', 'Seat Upgrade': 'upgraded', 'Seat Retained': 'retained'}
REMARK = re.compile(r'(?:Against (\w+) Category Seat|JUMP OVER (?:ON )?(\w+) (?:Category )?[sS]eat|Compensation Seat (\w+) Against UR) '
                    r'\((Degree|DNB- ?Degree|DNB- ?Diploma|Diploma Open|Diploma Remote|EB|UR)\)( - Female)?$')
# '(EB)' / '(UR)' only follow 'Against DQ Category Seat' (DQ seat: the candidate's own category in brackets)
cl = lambda c: re.sub(r'\s+', ' ', c or '').strip()

doc = fitz.open(stream=data, filetype='pdf')
p1 = doc[0].get_text()
if TITLE not in cl(p1) or DATE not in p1:
    raise SystemExit('page 1 title / date changed')
rows, unknown = [], collections.Counter()
for pno, page in enumerate(doc, 1):
    if f'Page No:- {pno} / {len(doc)}' not in cl(page.get_text()):
        raise SystemExit(f'p{pno}: page number line missing')
    tabs = page.find_tables().tables
    if len(tabs) != 1:
        raise SystemExit(f'p{pno}: {len(tabs)} tables')
    seen = False
    for r in tabs[0].extract():
        r = [cl(x) for x in r]
        if r[0] == 'COURSE TYPE':
            if r != HEAD:
                raise SystemExit(f'p{pno}: header changed')
            seen = True; continue
        if not r[1]:
            continue                                              # UR/CAT/RCG/DQ sub-header
        if len(r) != len(HEAD):
            raise SystemExit(f'p{pno}: row with {len(r)} cells')
        ctype, air, cat, inst, branch, acat, remark = r[0], r[4], r[8], r[22], r[23], r[24], r[25]
        st = r[26] if RND == 'Round 2' else ''
        lc = LIST_COL.get(ctype)
        ranks = [r[10:14], r[14:18], r[18:22]][lc] if lc is not None else ['']
        m = re.fullmatch(r'UR\((\w+)\)-\s*(\d+)', ranks[0])
        mr = REMARK.fullmatch(remark)
        dnb = ctype.startswith('DNB')
        if dnb:
            course = (DNB_DEG if ctype == 'DNB DEGREE' else DIPLOMA).get(branch)
        else:
            course = (DEGREE if ctype == 'DEGREE' else DIPLOMA).get(branch)
        std = GOVT.get(inst) or PRIVATE.get(inst)
        for ok, what in ((lc is not None, f'course type {ctype}'), (m and m.group(1) == LIST_TAG.get(lc), f'rank cell {ranks[:1]} for {ctype}'),
                         (air.isdigit(), 'AIR not numeric'), (acat in CATS, f'allotted cat {acat}'),
                         (mr, f'remark {remark}'), (course, f'branch {ctype} / {branch}'),
                         (dnb or std, f'institute {inst}'), (cat in CAND, f'category {cat}'),
                         (RND == 'Round 1' or st in STATUS, f'status {st}')):
            if not ok:
                unknown[what] += 1
        if unknown:
            continue
        female = bool(mr.group(5))
        if dnb:
            quota, category = 'DNB Quota', f'{acat}-{"FEMALE" if female else "OPEN"}'
            section = 'dnb'
        elif inst in PRIVATE:
            quota, category = {'UR': ('Private Quota-General', 'UR-OPEN'), 'MM': ('Private Quota-Muslim Minority', 'MM'),
                               'SM': ('Private Quota-Sikh Minority', 'SM'), 'NRI': ('NRI Quota', 'NRI')}.get(acat, (None, None))
            if not quota:
                unknown[f'private college category {acat}'] += 1; continue
            section = 'mdms'
        else:
            if acat in ('MM', 'SM', 'NRI'):
                unknown[f'govt college category {acat}'] += 1; continue
            quota, category = 'Government Quota', f'{acat}-{"FEMALE" if female else "OPEN"}'
            section = 'mdms' if ctype == 'DEGREE' else 'diploma'
        row = {'rank': int(m.group(2)), 'rank_ai': int(air), 'quota_raw': ctype + (' (remote merit list)' if lc == 2 else ''),
               'quota': quota, 'institute_raw': inst, 'course_raw': branch, 'section': section,
               'allotted_category': category, 'allotted_category_raw': acat, 'candidate_category': CAND[cat],
               'remarks': remark}
        if std and not dnb:
            row['institute'] = std
            row['course'] = course
        if dnb:
            row['course'] = course
        if RND == 'Round 2':
            row['round_status'], row['round_status_raw'] = STATUS[st], st
        rows.append(row)
    if not seen:
        raise SystemExit(f'p{pno}: header row missing')
if unknown:
    raise SystemExit('NOT IN THE MAPS (add them only after checking):\n  ' +
                     '\n  '.join(f'{k}  ×{v}' for k, v in sorted(unknown.items())))
for n, r in enumerate(rows, 1):
    r['sno'] = n
sec = collections.Counter(r['section'] for r in rows)
print(RND, 'rows', len(rows), dict(sec), 'status', dict(collections.Counter(r.get('round_status', '') for r in rows)))
print('quota', dict(collections.Counter(r['quota'] for r in rows)))
print('private female remarks kept as UR-OPEN:', sum(1 for r in rows if r['quota'] == 'Private Quota-General' and r['remarks'].endswith('Female')))
body = {'authority_code': 'bceceb', 'year': '2026-27', 'round': RND, 'round_order': int(RND[-1]), 'status': opt['--status'],
        'title': f'Bihar PGMAC 2026 — {"Revised " if RND == "Round 2" else ""}Seat Allotment Result, {RND}',
        'published_on': PUB, 'source_file_name': os.path.basename(PDF),
        'pdf_name': f'Bihar_PGMAC2026_{"Revised_" if RND == "Round 2" else ""}Allotment_{RND.replace(" ", "")}.pdf',
        'notes': (f'BCECEB {TITLE} ({DATE}). rank = BCECEB state merit UR rank of the list the seat came from; rank_ai = '
                  'NEET AIR. Names / IDs / rolls not read.' + (' Replaces nothing: the 28-11-2026 Round 2 result was '
                  'withdrawn by BCECEB and never loaded.' if RND == 'Round 2' else '')),
        'rows': rows}
json.dump(body, open(OUT, 'w'), ensure_ascii=False)
if POST:
    body['pdf_b64'] = base64.b64encode(data).decode()
    KEY = json.load(open(os.path.expanduser('~/.goocampus/news_ingest.json')))['key']
    req = urllib.request.Request('https://goocampus-hr-portal-staging.onrender.com/api/pg/results/ingest',
                                 data=json.dumps(body).encode(), headers={'X-News-Key': KEY, 'Content-Type': 'application/json'})
    print(urllib.request.urlopen(req, timeout=600).read().decode()[:600])
