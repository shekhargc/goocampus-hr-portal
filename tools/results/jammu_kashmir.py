"""Jammu & Kashmir (J&K BOPEE, authority `jk_bopee`) NEET-PG 2026 "Provisional Selection List" (Annexure-A)
→ rows for POST /api/pg/results/ingest. Three lists, same table family (text layer, pages 1-4 = the notification):
  --list r1   MD/MS/PGD Round 1   (Notification 250-BOPEE, 03-11-2026)
      SNO | ROLL NO | NAME | GENDER | CAT | SCAT | NEET RANK | UT RANK | DISCIPLINE | INSTITUTION | CAT-SLI | R-17
  --list r2   MD/MS/PGD Round 2   (Notification 275-BOPEE, 23-11-2026)
      ... | UT RANK (REVISED) | DISCIPLINE | INSTITUTION | CAT-SLI | U/A DISCIPLINE | U/A INSTITUTION | CAT-SLI
      U/A = the seat held after Round 2 (every line). The first DISCIPLINE/INSTITUTION/CAT-SLI is filled only for
      candidates who moved from a JOINED Round 1 seat (checked: it equals our Round 1 seat of the same NEET rank on
      every such line) → round_status 'upgraded' + prev_*. Blank → 'fresh' (if the NEET rank held a Round 1 seat
      that is not printed as an upgrade, remarks say so — not joined / lapsed). Candidates who simply kept their Round 1
      seat are NOT printed (as Manipur) — they stay on their Round 1 row.
  --list dnb  Post-MBBS DNB / DNB-diploma Round 1, in-service only (Notification 282-BOPEE, 30-11-2026) → loaded as
      its own list 'Round 1 (DNB)' (round_order 1), section 'dnb', hospital = the printed institution code as
      published (founder rule: DNB hospitals as printed, never matched).
  --list dnb2 Post-MBBS DNB / DNB-diploma Round 2 (Notification 291-BOPEE, 11-12-2026) → 'Round 2 (DNB)' (round_order 2),
      same columns as dnb + U/A DISCIPLINE | U/A INSTITUTION | CAT-SLI, read like --list r2 (printed earlier seat =
      the joined Round 1 (DNB) seat → upgraded; --prev = the loaded Round 1 (DNB) rows). Cells can wrap after the
      hyphen of a hospital code ('GMC&AH- ANANTNAG') → the space is dropped.
Roll numbers and names are read only to find the table width and are never kept: the output holds the UT rank, the
NEET rank, the seat and the categories.
rank = UT RANK (J&K state merit rank; Round 2 = the revised merit list of 14-11-2026), rank_ai = NEET RANK.
Seat → quota/category in the 2025 J&K cut-off spellings (as the seat matrix bridge uses them):
  government colleges: Government Quota, CAT-SLI OM/EWS/SC/OBC/RBA/STK/STL, ST1→ST-I, ST2→ST-II, ALC→ALC-IB,
  OM-SP (sports sub-category seat) kept as 'OM-SP'; ASCOMS Jammu (private): OM-PVT → Government Quota/OM,
  OM-MGT → Management Quota/OM, HM → Hindu Minority Quota/HM, NRI → NRI Quota/NRI.
  candidate_category = CAT (+ '/' + SCAT); R-17 (the rule-17 category the seat was counted under) → remarks.
Checks (stop on failure): table headings, SNO 1..N, UT rank strictly ascending, every value in the maps, ranks
numeric; r1 also against the stored Round 1 seat matrix (college × course × quota never above its seats).
Run with /usr/bin/python3 (PyMuPDF):
    jammu_kashmir.py --list r1|r2|dnb|dnb2 <selection_list.pdf> <out.json> [--prev <round1 out.json>] [--seat-matrix <smraw.json>]"""
import json, os, re, sys, collections
import fitz

args = sys.argv[1:]
opt = {}
for k in ('--list', '--prev', '--seat-matrix'):
    if k in args:
        i = args.index(k); opt[k] = args[i + 1]; del args[i:i + 2]
if len(args) != 2 or opt.get('--list') not in ('r1', 'r2', 'dnb', 'dnb2'):
    raise SystemExit(__doc__)
PDF, OUT = args
LIST = opt['--list']
cl = lambda s: ' '.join((s or '').split())

GOV = {'GMC-JAMMU': 'Government Medical College, Jammu', 'GMC-KATHUA': 'Government Medical College, Kathua',
       'GMC-RAJOURI': 'Government Medical College, Rajouri', 'GMC-SRINAGAR': 'Government Medical College, Srinagar',
       'SKIMS-SRINAGAR': 'Sher-I-Kashmir Institute of Medical Sciences, Srinagar',
       'GMC-ANANTNAG': 'Government Medical College, Anantnag', 'GMC-BARAMULLA': 'Government Medical College, Baramulla'}
ASCOMS_CODE, ASCOMS = 'ASCOMS-JAMMU', 'Acharya Shri Chander College of Medical Sciences, Jammu'
COURSES = {  # printed discipline → approved course name (as the J&K seat-matrix reader)
    'MD/MS Anatomy': 'MD/MS - Anatomy', 'MD Anaesthesiology': 'MD - Anaesthesiology',
    'MD Dermatology, Venereology & Leprosy': 'MD - Dermatology', 'MS ENT': 'MS - ENT (Otorhinolaryngology)',
    'MD Hospital Administration': 'MD - Hospital Administration', 'MD General Medicine': 'MD - General Medicine',
    'MD Microbiology': 'MD - Microbiology', 'MD/MS Obstetrtics & Gynaecology': 'MS - Obstetrics and Gynaecology',
    'MD/MS Ophthalmology': 'MS - Ophthalmology', 'MS Orthopaedics': 'MS - Orthopaedics',
    'MD Social & Preventive Medicine/Community Medicine': 'MD - Social & Preventive Medicine / Community Medicine',
    'MD Pathology': 'MD - Pathology', 'MD Pediatrics': 'MD - Paediatrics', 'MD Pharmacology': 'MD - Pharmacology',
    'MD Physiology': 'MD - Physiology', 'MD Psychiatry': 'MD - Psychiatry',
    'MD Radio Diagnosis/Radiology': 'MD - Radio-Diagnosis', 'MD Radiation Oncology': 'MD - Radiotherapy / Radiation Oncology',
    'MS General Surgery': 'MS - General Surgery',
    'MD Immuno Haematology & Blood Transfusion': 'MD - Transfusion Medicine / Immuno-Haematology and Blood Transfusion',
    'MD Respiratory Medicine/Pulmonary Medicine': 'MD - Respiratory Medicine', 'MD Biochemistry': 'MD - Biochemistry',
    'MD Physical Medicine & Rehabilitation': 'MD - Physical Medicine and Rehabilitation',
    'MD Nuclear medicine': 'MD - Nuclear Medicine', 'MD Palliative medicine': 'MD - Palliative Medicine',
    'MD Geriatrics': 'MD - Geriatrics',
    'PGD Dermatology, Venereology & Leprosy': 'Diploma in Dermatology',
    'PGD Immuno Haematology & Blood Transfusion': 'Diploma in Immuno-Haematology and Blood Transfusion'}
# 'Post MBBS DNB X' → 'DNB - X (Post-MBBS)' and 'Post MBBS Diploma X' → the standard 'Diploma in …' name — the same
# spellings UP / Odisha / West Bengal / Rajasthan DNB rows use
DNB_COURSE = {'Anaesthesiology': 'Anaesthesiology', 'Dermatology, Venereology and Leprosy': 'Dermatology',
              'Emergency Medicine': 'Emergency Medicine', 'Family Medicine': 'Family Medicine',
              'Forensic Medicine': 'Forensic Medicine', 'General Medicine': 'General Medicine',
              'Obstetrics and Gynaecology': 'Obstetrics and Gynaecology', 'Ophthalmology': 'Ophthalmology',
              'Orthopaedics': 'Orthopaedics', 'Paediatrics': 'Paediatrics', 'Psychiatry': 'Psychiatry'}
DNB_DIPLOMA = {'Paediatrics': 'Diploma in Child Health / Paediatrics',
               'Obstetrics and Gynaecology': 'Diploma in Obstetrics and Gynaecology',
               'Radio Diagnosis': 'Diploma in Radio Diagnosis',
               'Ophthalmology': 'Diploma in Ophthalmology'}  # as the J&K DNB seat-matrix bodies
DNB_HOSP = {'GMC&AH-ANANTNAG', 'AHGMC-BARAMULLA', 'JLNMH-SRINAGAR', 'GMC-HANDWARA', 'SKIMS-SRINAGAR', 'GMC-UDHAMPUR',
            'SKIMSMC-SRINAGAR', 'GH-JAMMU', 'DH-PULWAMA', 'GMC&AH-RAJOURI', 'GMC-SRINAGAR', 'GH-GANDHINAGAR'}
GOV_CAT = {'OM': 'OM', 'EWS': 'EWS', 'SC': 'SC', 'OBC': 'OBC', 'RBA': 'RBA', 'STK': 'STK', 'STL': 'STL',
           'ST1': 'ST-I', 'ST2': 'ST-II', 'ALC': 'ALC-IB', 'OM-SP': 'OM-SP'}
ASC_SEAT = {'OM-PVT': ('Government Quota', 'OM'), 'OM-MGT': ('Management Quota', 'OM'),
            'HM': ('Hindu Minority Quota', 'HM'), 'NRI': ('NRI Quota', 'NRI')}
CANDIDATE_CATS = {'OM', 'RBA', 'OBC', 'ST1', 'ST2', 'SC', 'ALC', 'EWS', 'STL', 'STK'}
SCATS = {'', 'JKPM', 'CDP', 'SP'}
HEAD_R1 = ['SNO', 'ROLL NO', 'NAME', 'GENDER', 'CAT', 'SCAT', 'NEET RANK', 'UT RANK', 'DISCIPLINE', 'INSTITUTION', 'CAT-SLI', 'R-17']
HEAD_R2 = ['S NO', 'ROLL NO', 'NAME', 'GENDER', 'CAT', 'SCAT', 'NEET RANK', 'UT RANK (REVISED)', 'DISCIPLINE', 'INSTITUTION',
           'CAT-SLI', 'U/A DISCIPLINE', 'U/A INSTITUTION', 'CAT-SLI']
HEAD_DNB = ['SNO', 'ROLL NO ID', 'NAME', 'GENDER', 'CAT', 'SCAT', 'NEET RANK', 'UT RANK', 'DISCIPLINE', 'INSTITUTION', 'CAT-SLI', 'R-17']
HEAD_DNB2 = HEAD_DNB[:11] + ['U/A DISCIPLINE', 'U/A INSTITUTION', 'CAT-SLI']
META = {'r1': ('Round 1', 1, '2026-11-03', 'MD/MS/PGD Round 1 Provisional Selection List (Notification 250-BOPEE)', HEAD_R1),
        'r2': ('Round 2', 2, '2026-11-23', 'MD/MS/PGD Round 2 Provisional Selection List (Notification 275-BOPEE)', HEAD_R2),
        'dnb': ('Round 1 (DNB)', 1, '2026-11-30', 'Post-MBBS DNB / DNB Diploma Round 1 Provisional Selection List '
                '(Notification 282-BOPEE)', HEAD_DNB),
        'dnb2': ('Round 2 (DNB)', 2, '2026-12-11', 'Post-MBBS DNB / DNB Diploma Round 2 Provisional Selection List '
                 '(Notification 291-BOPEE)', HEAD_DNB2)}
TWO = LIST in ('r2', 'dnb2')   # printed earlier seat + U/A seat
DNBL = LIST in ('dnb', 'dnb2')
ROUND, RORDER, PUB, TITLE, HEAD = META[LIST]

doc = fitz.open(PDF)
lines, unknown = [], collections.Counter()
for pno, page in enumerate(doc, 1):
    for t in page.find_tables().tables:
        for r in t.extract():
            r = [cl(x) for x in r]
            if r and r[0] in ('SNO', 'S NO'):
                if r != HEAD:
                    raise SystemExit(f'p{pno}: table headings changed')
                continue
            if r and r[0].isdigit():
                if len(r) != len(HEAD):
                    raise SystemExit(f'p{pno}: a line with {len(r)} cells')
                lines.append(r)
if [int(x[0]) for x in lines] != list(range(1, len(lines) + 1)):
    raise SystemExit('SNO is not 1..N')
ut = [int(x[7]) for x in lines]
if ut != sorted(ut) or len(set(ut)) != len(ut):
    raise SystemExit('UT rank not strictly ascending')


def seat(disc, inst, cat):
    """printed seat → (institute_raw, institute, course_raw, course, section, quota, category, category_raw)."""
    if DNBL:
        inst = re.sub(r'-\s+', '-', inst)
        kind = 'DNB' if disc.startswith('Post MBBS DNB ') else ('Diploma' if disc.startswith('Post MBBS Diploma ') else None)
        sub = disc.split(' ', 3)[-1] if kind else ''
        if not kind or sub not in (DNB_COURSE if kind == 'DNB' else DNB_DIPLOMA):
            unknown['DNB discipline: ' + disc] += 1; return None
        if inst not in DNB_HOSP:
            unknown['DNB hospital: ' + inst] += 1; return None
        if cat not in GOV_CAT:
            unknown['CAT-SLI: ' + cat] += 1; return None
        course = f'DNB - {DNB_COURSE[sub]} (Post-MBBS)' if kind == 'DNB' else DNB_DIPLOMA[sub]
        return inst, '', disc, course, 'dnb', 'DNB Quota (In-service)', GOV_CAT[cat], cat
    course = COURSES.get(disc)
    if not course:
        unknown['discipline: ' + disc] += 1; return None
    section = 'diploma' if course.startswith('Diploma') else 'mdms'
    if inst == ASCOMS_CODE:
        if cat not in ASC_SEAT:
            unknown['ASCOMS CAT-SLI: ' + cat] += 1; return None
        q, c = ASC_SEAT[cat]
        return inst, ASCOMS, disc, course, section, q, c, cat
    if inst not in GOV:
        unknown['institution: ' + inst] += 1; return None
    if cat not in GOV_CAT:
        unknown['CAT-SLI: ' + cat] += 1; return None
    return inst, GOV[inst], disc, course, section, 'Government Quota', GOV_CAT[cat], cat


prev = {}
if opt.get('--prev'):
    p = json.load(open(opt['--prev']))
    prev = {x['rank_ai']: x for x in (p['rows'] if isinstance(p, dict) else p)}
rows, status = [], collections.Counter()
for x in lines:
    sno, cat, scat, air, rank = int(x[0]), x[4], x[5], x[6], int(x[7])
    if cat not in CANDIDATE_CATS:
        unknown['CAT: ' + cat] += 1
    if scat not in SCATS:
        unknown['SCAT: ' + scat] += 1
    if not air.isdigit():
        raise SystemExit(f'SNO {sno}: NEET rank not numeric')
    air = int(air)
    if TWO:
        new = seat(x[11], x[12], x[13])
        old = seat(x[8], x[9], x[10]) if x[8] else None
    else:
        new, old = seat(x[8], x[9], x[10]), None
    if not new:
        continue
    inst_raw, inst, craw, course, section, quota, acat, acat_raw = new
    row = {'sno': sno, 'rank': rank, 'rank_ai': air, 'institute_raw': inst_raw, 'course_raw': craw, 'course': course,
           'section': section, 'quota_raw': acat_raw, 'quota': quota, 'allotted_category': acat,
           'allotted_category_raw': acat_raw, 'candidate_category': cat + (f'/{scat}' if scat else ''), 'remarks': ''}
    if inst:
        row['institute'] = inst
    if not TWO and x[11]:
        row['remarks'] = f'R-17: {x[11]}'
    if TWO:
        p = prev.get(air)
        if old:
            if not p or (p['institute_raw'], p['course_raw']) != (old[0], old[2]):
                raise SystemExit(f'SNO {sno}: printed earlier seat is not our Round 1 seat of NEET rank {air}')
            if LIST == 'dnb2' and p.get('rank') not in (None, rank):   # dnb2: same UT rank list as Round 1 (DNB)
                raise SystemExit(f'SNO {sno}: UT rank differs from the Round 1 row of NEET rank {air}')
            row.update(round_status='upgraded', prev_quota_raw=old[7], prev_quota=old[5], prev_institute_raw=old[0],
                       prev_course_raw=old[2], prev_course=old[3])
            if old[1]:
                row['prev_institute'] = old[1]
        else:
            row['round_status'] = 'fresh'
            if p:
                row['remarks'] = ('held a Round 1 seat (' + p['course'] + ', ' + p['institute_raw'] +
                                  ') not printed as an upgrade — not joined / lapsed')
        status[row['round_status']] += 1
    rows.append(row)
if unknown:
    raise SystemExit('NOT IN THE MAPS (add them only after checking):\n  ' +
                     '\n  '.join(f'{k} ×{v}' for k, v in sorted(unknown.items())))

sm = None
if opt.get('--seat-matrix'):
    m = json.load(open(opt['--seat-matrix']))
    m = m['rows'] if isinstance(m, dict) else m
    seats = collections.Counter()
    for s in m:
        seats[(s['college_name'], s['course_name'], s['quota'])] += int(s['seats'])
    got = collections.Counter((r.get('institute'), r['course'], r['quota']) for r in rows)
    over = {' | '.join(k): (n, seats.get(k, 0)) for k, n in got.items() if n > seats.get(k, 0)}
    sm = {'matrix_seats': sum(seats.values()), 'allotted': len(rows), 'over_matrix': over}
    if over and LIST == 'r1':
        raise SystemExit(f'Round 1 allotments above the seat matrix: {over}')

C = lambda f: dict(collections.Counter(r[f] for r in rows).most_common())
checks = {'lines': len(lines), 'rows': len(rows), 'by_section': C('section'), 'by_quota': C('quota'),
          'by_allotted_category': C('allotted_category'), 'by_institute_raw': C('institute_raw'),
          'round_status': dict(status), 'seat_matrix': sm,
          'ut_rank': [min(ut), max(ut)], 'neet_rank': [min(r['rank_ai'] for r in rows), max(r['rank_ai'] for r in rows)]}
out = {'authority_code': 'jk_bopee', 'year': '2026-27', 'round': ROUND, 'round_order': RORDER, 'status': 'provisional',
       'title': 'J&K BOPEE NEET-PG 2026 — ' + TITLE, 'published_on': PUB, 'source_file_name': os.path.basename(PDF),
       'notes': ('J&K BOPEE Provisional Selection List (Annexure-A). rank = UT rank (J&K merit), rank_ai = NEET rank. '
                 'Seat category = CAT-SLI in 2025 J&K cut-off spellings; ASCOMS OM-PVT/OM-MGT/HM/NRI → Government/'
                 'Management/Hindu Minority/NRI quota. '
                 + ('Round 2 prints new and upgraded seats only (U/A columns); an upgrade prints the joined Round 1 '
                    'seat. Candidates who kept their Round 1 seat are not printed and stay on their Round 1 row. '
                    if TWO else '')
                 + ('In-service Post-MBBS DNB / DNB-diploma seats; hospitals as printed. ' if DNBL else '')
                 + 'Reader: tools/results/jammu_kashmir.py.'),
       'rows': rows, 'checks': checks}
json.dump(out, open(OUT, 'w'), ensure_ascii=False)
print(json.dumps(checks, ensure_ascii=False, indent=1))
