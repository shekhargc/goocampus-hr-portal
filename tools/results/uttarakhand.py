"""Uttarakhand (HNBUMU, authority `hnbumu`) NEET-PG 2026 state counselling — "PROVISIONAL COMPLETE BROAD SHEET OF NEET
PG MD/MS/PG Diploma/DNB 2026" (+ the separate NRI broad sheet) → rows for POST /api/pg/results/ingest.

A broad sheet lists EVERY merit-list candidate (22 columns Round 1, 25 Round 2 — Round 2 adds "Previous Round
Allotment" = category | seat | quota). Only rows with an "Alloted College/Seat" are allotments; the rest say
"Seat not available as per Merit/Choices." / "No Choices filled by the candidate.". Name and NEET roll number are
dropped while the table is read (never stored or printed); the opted-preference list is not read.

  rank     = "State Rank" (Round 2: "State Rank (2nd Round)") — the Uttarakhand state merit rank of THAT round's list.
             NRI rows: the NRI merit list rank is NOT a state merit rank → rank empty, kept in remarks; rank_ai only.
  rank_ai  = "Neet Rank" (All-India rank).
  seat     = "<Course>-<COLLEGE> - ( Recognized|PMHS - <quota> )"; the college is found by its squashed name (PDF
             line-wraps split words: "GOVERNME NT", "Anaesthesiolog y").
  quota    = 2025 Uttarakhand cut-off spellings: State Quota → State Quota; All India quota → All Indian Management Quota
             (the private colleges' seats open to all-India candidates); NRI Quota → NRI Quota;
             "PMHS - State Quota" Post-MBBS DNB / NBEMS diploma seats (in-service PMHS doctors, VCSG Srinagar) →
             section dnb, quota "DNB Quota (In-service)", hospital exactly as printed (DNB rule).
  category = "UR(OPEN)" → "UR-OPEN", "OBC(NCL)(WOMEN)" → "OBC (NCL)-WOMEN", AIQ "UR(Open)"/"UR" → "UR-OPEN" (2025 style).
  Round 2: remarks "Previous admitted seat retained." → retained; "Previous admitted College/Seat Upgraded." → upgraded
           (prev seat from the Previous Round Allotment columns); blank remark → fresh.
Checks (stop on failure): title line, column headings, every allotted seat parsed to a known college + course,
allotted category known, state ranks strictly ascending within a sheet, Round 2 status counts add up.

Run with /usr/bin/python3 (PyMuPDF):
    uttarakhand.py <broad_sheet.pdf> <nri_broad_sheet.pdf> <out.json> --round "Round 1"|"Round 2" --published-on YYYY-MM-DD
"""
import json, re, sys, collections
import fitz

args = sys.argv[1:]
opt = {}
for f in ('--round', '--published-on'):
    if f in args:
        i = args.index(f); opt[f] = args[i + 1]; del args[i:i + 2]
if len(args) != 3 or '--round' not in opt:
    raise SystemExit(__doc__)
MAIN, NRI, OUT = args
RND = opt['--round']
R2 = RND == 'Round 2'

sq = lambda s: re.sub(r'[^a-z0-9]', '', (s or '').lower())
cl = lambda s: re.sub(r'\s+', ' ', (s or '')).strip()

COLLEGES = {   # squashed printed name → 2025 Uttarakhand cut-off name (the standard name)
    sq('GOVERNMENT DOON MEDICAL COLLEGE, DEHRADUN'): 'Government Doon Medcial College, Dehradun',
    sq('GOVERNMENT MEDICAL COLLEGE, HALDWANI'): 'Government Medical College, Haldwani',
    sq('Gautam Buddha Chikitsa Mahavidyalaya'): 'Gautam Buddha Chikitsa Mahavidyalaya, Dehradum',
    sq('HIMALAYAN INSTITUTE OF MEDICAL SCIENCE, DEHRADUN'): 'Himalayan Institute of Medical Sciences, Dehradun',
    sq('SHRI GURU RAM RAI INSTITUE OF MEDICAL & HEALTH SCIENCES, DEHRADUN'):
        'Shri Guru Ram Rai Institute of Medical & Health Sciences, Dehradun',
    sq('SOBHAN SINGH JEENA GOVT, INSTITUTE OF MEDICAL SCIENNCE & RESEARCH ALMORA'):
        'Soban Singh Jeena Government Institute of Medical Sciences and Research, Almora',
    sq('VEER CHANDRA SINGH GARHWALI GOVT. INSTITUTE OF MEDICAL SCIENCE & RESEARCH, SRINAGAR (GARHWAL)'):
        'Veer Chandra Singh Garhwali Government Institute of Medical Science and Research, Srinagar',
}
VCSG_PRINTED = 'VEER CHANDRA SINGH GARHWALI GOVT. INSTITUTE OF MEDICAL SCIENCE & RESEARCH, SRINAGAR (GARHWAL)'
COURSES = {    # squashed printed course → (standard course, section)
    'anaesthesiology': ('MD - Anaesthesiology', 'mdms'), 'anatomy': ('MD/MS - Anatomy', 'mdms'),
    'biochemistry': ('MD - Biochemistry', 'mdms'),
    'communitymedicine': ('MD - Social & Preventive Medicine / Community Medicine', 'mdms'),
    'dermatology': ('MD - Dermatology', 'mdms'), 'dermatologyvenereologyleprosy': ('MD - Dermatology', 'mdms'),
    'ent': ('MS - ENT (Otorhinolaryngology)', 'mdms'), 'emergencymedicine': ('MD - Emergency Medicine', 'mdms'),
    'forensicmedicine': ('MD - Forensic Medicine', 'mdms'), 'generalmedicine': ('MD - General Medicine', 'mdms'),
    'generalsurgery': ('MS - General Surgery', 'mdms'),
    'immunohematologybloodtransfusion': ('MD - Transfusion Medicine / Immuno-Haematology and Blood Transfusion', 'mdms'),
    'microbiology': ('MD - Microbiology', 'mdms'), 'obstgyane': ('MS - Obstetrics and Gynaecology', 'mdms'),
    'ophthalmology': ('MS - Ophthalmology', 'mdms'), 'orthopaedics': ('MS - Orthopaedics', 'mdms'),
    'paediatrics': ('MD - Paediatrics', 'mdms'), 'pathology': ('MD - Pathology', 'mdms'),
    'pharmacology': ('MD - Pharmacology', 'mdms'), 'physiology': ('MD - Physiology', 'mdms'),
    'psychiatry': ('MD - Psychiatry', 'mdms'), 'radiationoncology': ('MD - Radiotherapy / Radiation Oncology', 'mdms'),
    'radiodiagnosis': ('MD - Radio-Diagnosis', 'mdms'), 'respiratorymedicine': ('MD - Respiratory Medicine', 'mdms'),
    'tbrespiratorymedicinepulmonarymedicine': ('MD - Respiratory Medicine', 'mdms'),
    # in-service PMHS seats (NBEMS) at VCSG Srinagar
    'generalsurgerypostmbbsdnbseats': ('DNB - General Surgery (Post-MBBS)', 'dnb'),
    'orthopaedicspostmbbsdnbseats': ('DNB - Orthopaedics (Post-MBBS)', 'dnb'),
    'diplomainentpostmbbsdiplomaseats': ('Diploma in ENT', 'dnb'),
    'tbchestdanaemspostmbbsdiplomaseats': ('Diploma in Respiratory Medicine', 'dnb'),
}
QUOTA = {'State Quota': 'State Quota', 'All India quota': 'All Indian Management Quota', 'NRI Quota': 'NRI Quota'}
CATS = {'UR': 'UR', 'OBC(NCL)': 'OBC (NCL)', 'SC': 'SC', 'ST': 'ST', 'EWS': 'EWS'}
SUBS = {'OPEN': 'OPEN', 'WOMEN': 'WOMEN', 'DPW': 'DPW', 'FF': 'FF', 'ORPHAN': 'ORPHAN'}
SEAT = re.compile(r'^(.*?)\(\s*(Recognized|PMHS)\s*-\s*(State Quota|All India quota|NRI Quota)\s*\)\s*$', re.I)


def category(raw, quota):
    m = re.match(r'^(UR|OBC\(NCL\)|SC|ST|EWS)(?:\((\w+)\))?$', raw.replace(' ', ''), re.I)
    if not m:
        raise SystemExit(f'unknown allotted category {raw!r}')
    c, s = CATS[m.group(1).upper()], (m.group(2) or 'OPEN').upper()
    if s not in SUBS:
        raise SystemExit(f'unknown category sub {raw!r}')
    return f'{c}-{SUBS[s]}'


def seat(text, quota_col):
    t = cl(text)
    m = SEAT.match(t)
    if not m:
        raise SystemExit(f'seat not parsed: {t[:90]!r}')
    body, status, q = m.group(1), m.group(2), m.group(3)
    s = sq(body)
    hit = [(k, v) for k, v in COLLEGES.items() if s.endswith(k)]
    if len(hit) != 1:
        raise SystemExit(f'college not known: {body[:90]!r}')
    ck, college = hit[0]
    ckey = s[:-len(ck)]
    if ckey not in COURSES:
        raise SystemExit(f'course not known: {body[:60]!r} ({ckey})')
    course, section = COURSES[ckey]
    if q.lower() != quota_col.lower():
        raise SystemExit(f'quota mismatch {q!r} vs column {quota_col!r}')
    return {'college': college, 'course': course, 'section': section, 'pmhs': status.upper() == 'PMHS',
            'course_raw': cl(re.split(r'\s*-\s*', body, maxsplit=1)[0]),
            'college_raw': cl(re.split(r'\s*-\s*', body, maxsplit=1)[1]).strip(' -'), 'quota_raw': q}


def read(pdf, nri):
    d = fitz.open(pdf)
    p1 = cl(d[0].get_text())
    want = ('2nd Round' if R2 else 'First Round')
    if 'BROAD SHEET' not in p1 or want not in p1:
        raise SystemExit(f'{pdf}: title / round line changed')
    if nri and 'NRI' not in p1:
        raise SystemExit(f'{pdf}: not the NRI sheet')
    head, out = None, []
    for pno, pg in enumerate(d, 1):
        for t in pg.find_tables().tables:
            for r in t.extract():
                r = [cl(x) for x in r]
                if r[0].startswith('State'):
                    head = r; continue
                if head is None:
                    raise SystemExit(f'{pdf} p{pno}: rows before the heading')
                if not any(r):
                    continue
                if len(r) != len(head):
                    raise SystemExit(f'{pdf} p{pno}: {len(r)} cells vs {len(head)}')
                rec = dict(zip([h or f'c{i}' for i, h in enumerate(head)], r))
                for k in ('Name', 'NEET Rollno'):          # personal — dropped here
                    rec.pop(k, None)
                rec = {k: v for k, v in rec.items() if not k.startswith('Opted College')}
                out.append(rec)
    return out


rows_out, checks = [], {}
for pdf, nri in ((MAIN, False), (NRI, True)):
    recs = read(pdf, nri)
    rk = 'State Rank (2nd Round)' if R2 else 'State Rank'
    ranks = [int(r[rk]) for r in recs if r.get(rk, '').isdigit()]
    if ranks != sorted(ranks) or len(set(ranks)) != len(ranks):
        raise SystemExit(f'{pdf}: state ranks not strictly ascending')
    st = collections.Counter()
    for r in recs:
        s_txt = r.get('Alloted College/Seat') or ''
        if not s_txt:
            continue
        q_col = r['Alloted Quota']
        if q_col not in QUOTA:
            raise SystemExit(f'quota {q_col!r}')
        s = seat(s_txt, q_col)
        cat = category(r['Alloted Category'], q_col)
        rank, rank_ai = int(r[rk]), int(r['Neet Rank'])
        row = {'rank': None if nri else rank, 'rank_ai': rank_ai,
               'quota_raw': ('NRI list · ' if nri else '') + q_col + (' (PMHS)' if s['pmhs'] else ''),
               'quota': 'DNB Quota (In-service)' if s['section'] == 'dnb' else QUOTA[q_col],
               'institute_raw': VCSG_PRINTED if s['section'] == 'dnb' else s['college_raw'],
               'course_raw': s['course_raw'], 'course': s['course'], 'section': s['section'],
               'allotted_category': cat, 'allotted_category_raw': r['Alloted Category'],
               'candidate_category': r.get('Catgeory') or r.get('Claimed Category') or '',
               'remarks': (f'NRI merit list rank {rank}' if nri else '')}
        if s['section'] != 'dnb':
            row['institute'] = s['college']
        if R2:
            rem = r.get('Remarks') or ''
            if rem.startswith('Previous admitted seat retained'):
                row['round_status'], row['round_status_raw'] = 'retained', rem
            elif rem.startswith('Previous admitted College/Seat Upgraded'):
                row['round_status'], row['round_status_raw'] = 'upgraded', rem
                prev = cl(r.get('c16') or '')
                if prev:
                    try:
                        ps = seat(prev, r.get('c17') or '')
                        row.update({'prev_institute_raw': VCSG_PRINTED if ps['section'] == 'dnb' else ps['college_raw'],
                                    'prev_course_raw': ps['course_raw'], 'prev_course': ps['course'],
                                    'prev_quota_raw': ps['quota_raw'],
                                    'prev_quota': 'DNB Quota (In-service)' if ps['section'] == 'dnb' else QUOTA[ps['quota_raw']]})
                        if ps['section'] != 'dnb':
                            row['prev_institute'] = ps['college']
                    except SystemExit:
                        row['prev_institute_raw'] = prev.split(' - (')[0][:150]     # printed cut short in the PDF
                    row['prev_remarks'] = 'Round 1 seat (left)'
            elif rem == '':
                row['round_status'], row['round_status_raw'] = 'fresh', 'Fresh allotment'
            else:
                raise SystemExit(f'unknown Round 2 remark {rem!r}')
            st[row['round_status']] += 1
        rows_out.append(row)
    checks[('nri' if nri else 'main') + '_allotted'] = sum(1 for r in recs if r.get('Alloted College/Seat'))
    checks[('nri' if nri else 'main') + '_listed'] = len(ranks)          # candidates (continuation lines excluded)
    if R2:
        checks[('nri' if nri else 'main') + '_status'] = dict(st)
for i, r in enumerate(rows_out, 1):
    r['sno'] = i
body = {'authority_code': 'hnbumu', 'year': '2026-27', 'round': RND, 'round_order': 2 if R2 else 1, 'status': 'provisional',
        'title': f"Uttarakhand NEET-PG 2026 — Provisional Complete Broad Sheet, {RND}" + (' (revised)' if R2 else ''),
        'published_on': opt.get('--published-on'),
        'source_file_name': ('REVISED PROVISIONAL COMPLETE BROAD SHEET NEET MD/MS/PG Diploma/DNB ROUND-2' if R2 else
                             'PROVISIONAL COMPLETE BROAD SHEET NEET MD/MS/PG Diploma/DNB ROUND-1') + ' + NRI broad sheet (HNBUMU)',
        'notes': ('HNBUMU broad sheets (main + NRI). Only allotted rows loaded; names / rolls dropped at read time. rank = '
                  'Uttarakhand state merit rank of this round\'s list (NRI rows: NRI list rank in remarks, rank empty); '
                  'rank_ai = NEET rank. Post-MBBS DNB / NBEMS diploma (PMHS) seats at VCSG Srinagar = section dnb.'),
        'rows': rows_out, 'checks': checks}
json.dump(body, open(OUT, 'w'), ensure_ascii=False)
c = collections.Counter((r['section'], r['quota']) for r in rows_out)
print(RND, 'rows', len(rows_out), dict(c), checks)
