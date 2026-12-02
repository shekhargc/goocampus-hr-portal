"""Haryana (DMER Haryana / UHSR, authority `dmer_hr`) NEET-PG 2026 provisional allotment → rows for POST /api/pg/results/ingest.

Source: the counselling portal hry.online-counselling.co.in (notice feed, archived in our News Inbox, source dmer_hr_pg):
  Round 1 — "Provisional Allocation Round 1 (After Greviences)" 12-11-2026, ADMINMD12-ALLOCATION_MERIT_REPORT_PGR1FinalPublish.pdf
  Round 2 — "Provisional Allotment Round 2 (After Greviences)"  25-11-2026 (the earlier same-day lists are superseded)
Page title "<dd-mm-yyyy> Provisional Allotment PG-Round <n> (2026-27)"; one table per page:
  Round 1 (10 cols): S.No | Application Id | NEET Roll No | Candidate Name | Father's Name | NEET Rank | NRI Category |
                     Round 1 Allocated College | Round 1 Allocated Course | Round 1 Allocated Category
  Round 2 (13 cols): S.No | Application Id | NEET Roll No | Candidate Name | Father's Name | NEET Rank | Remarks |
                     Round 2 Allocated College/Course/Category | Round 1 Allocated College/Course/Category
Columns 1-4 (application id, roll, names) are NEVER read into the output (not even into memory structures kept).
Rank = NEET All-India rank (rank = rank_ai). Round 2 prints only seats taken IN Round 2: Remarks "Allocated In Round 2"
→ fresh, "Upgraded in Round 2" → upgraded (the Round 1 seat goes to prev_*). Doctors who kept their Round 1 seat are not
printed → no retained rows (they keep their Round 1 row as the latest seat).

Mapping (2025 Haryana cut-off spellings, authority 'Haryana'):
  college  → COLLEGES (standard = 2025 cut-off institute; 3 civil hospitals new in 2026 keep their printed name)
  course   → COURSES (approved speciality names); "Post MBBS DNB - X" → section dnb, 'DNB - X (Post-MBBS)';
             "Post MBBS Diploma - X" → 'Diploma in X' (the ingest files NBEMS post-MBBS diplomas under DNB)
  category → quota + category: Mgmt → Management Quota / MNG; Minority → Minority Quota / Minority; NRI (…) → NRI Quota /
             NRI; else tokens UR BCA BCB SC SCD EWS IP IS ESM FF PWD joined by '-' (PWD → PH, as 2025), quota State Quota
             (govt) / Private Quota (private) + '-Inservice' when IS; DNB → DNB Quota.
Known print defect (Round 1 PDF): two wrapped college cells lost their first line at a page top and print only "College"
(S.No 118 rank 22988 MD Anaesthesiology BCA; S.No 121 rank 24326 MS Ophthalmology BCB). Resolved from evidence, not
guessed: 22988's own Round 2 line prints its Round 1 seat as Maharaja Agrasen Medical College; 24326's seat is the only
MS Ophthalmology BCB seat of a "…College" in the Round 1 seat matrix left after the other two BCB allotments (KCGMC
Karnal, World College Jhajjar) → Maharaja Agrasen Medical College. Any other truncated cell stops the script.
Checks (stop on failure): page title + round + date, S.No 1..N, rank numeric, every college/course/category known,
Round 2 remarks in the two known values and an upgraded line carries a Round 1 seat.
Run with /usr/bin/python3 (PyMuPDF):  haryana.py <allotment.pdf> <out.json> --round 1|2 [--status provisional]"""
import collections, json, re, sys
import fitz

args = sys.argv[1:]
opt = {'--round': '1', '--status': 'provisional'}
for f in ('--round', '--status'):
    if f in args:
        i = args.index(f); opt[f] = args[i + 1]; del args[i:i + 2]
if len(args) != 2:
    raise SystemExit(__doc__)
PDF, OUT = args
RND = int(opt['--round'])

COLLEGES = {   # printed → (standard name, institute type)
    'AL-FALAH UNIVERSITY FARIDABAD': ('Al-Falah School of Medical Science and Research Centre, Faridabad', 'State Private University'),
    'Adesh Medical College, Kurukshetra': ('Adesh Medical College and Hospital, Shahbad, Kurukshetra', 'Private Institute'),
    'Bhagat Phool Singh GMC': ('BPS Government Medical College for Women, Sonepat', 'Government Institute'),
    'ESIC, Faridabad': ('Employees State Insurance Corporation Medical College, Faridabad', 'Government Institute'),
    'KCGMC, Karnal': ('Kalpana Chawla Government Medical College, Karnal', 'Government Institute'),
    'MAHARISHI MARKANDESHWAR COLLEGE OF MEDICAL SCIENCES & RESEARCH, SADOPUR, AMBALA UNDER MAHARISHI MARKANDESHWAR '
    'UNIVERSITY SADOPUR, AMBALA (PRIVATE UNIVERSITY)': ('Maharishi Markendeshwar College of Medical Sciences and Research, Sadhopur', 'State Private University'),
    'Maharaja Agrasen Medical College': ('Maharaja Agrasen Medical College, Agroha', 'Private Institute'),
    'N.C. Medical College, Israna Panipat': ('NC Medical College & Hospital, Israna, Panipat', 'Private Institute'),
    'Pandit Bhagwat Dayal Sharma PGIMS': ('Pt. Pandit Bhagwat Dayal Sharma PGIMS, Rohtak', 'Government Institute'),
    'SGT Medical College & Research Institute Budhera, Gurugram': ('Faculty of Medicine and Health Sciences, SGT University, Gurugram', 'State Private University'),
    'SHKM, GMC, NALHAR, NUH': ('Shaheed Hasan Khan Mewati Government Medical College, Nalhar', 'Government Institute'),
    'World College of Med Sci.& Res, Jhajjar': ('World College of Medical Sciences and Research, Jhajjar', 'Private Institute'),
    'Al-Aafia Civil Hospital, Mandikhera Distrt Nuh(Mewat) Haryana': ('Al-Aafia Civil Hospital, Nuh, Haryana', 'Government Institute'),
    'Civil Hospital Ambala Cantt, Ambala, Haryana': ('Civil Hospital, Ambala Cantt, Haryana', 'Government Institute'),
    'Civil Hospital Faridabad Haryana': ('Civil Hospital, Faridabad, Haryana', 'Government Institute'),
    'Civil Hospital, Bahadurgarh, Jhajjar, Haryana': ('Civil Hospital, Bahadurgarh, Jhajjar, Haryana', 'Government Institute'),
    'Civil Hospital, Gurugram, Haryana': ('Civil Hospital, Sector-10, Gurugram, Haryana', 'Government Institute'),
    'Civil Hospital, Palwal, Haryana': ('Civil Hospital, Palwal, Haryana', 'Government Institute'),
    'Civil Hospital, Rohtak, Haryana': ('Civil Hospital, Rohtak, Haryana', 'Government Institute'),
    'District Civil Hospital Maharaja Agarsen Hisar, Haryana': ('District Civil Hospital Maharaja Agrasen, Hisar, Haryana', 'Government Institute'),
    'General Hospital, Panchkula, Haryana': ('General Hospital, Panchkula, Haryana', 'Government Institute'),
    # not in the 2025 cut-offs (new 2026 seats) — printed name kept
    'District Civil Hospital Ambala City, Ambala': ('District Civil Hospital, Ambala City, Haryana', 'Government Institute'),
    'District Civil Hospital Rewari, Haryana': ('District Civil Hospital, Rewari, Haryana', 'Government Institute'),
    'General Hospital, Panipat, Haryana': ('General Hospital, Panipat, Haryana', 'Government Institute'),
}
COURSES = {
    'MD - Anaesthesiology': 'MD - Anaesthesiology', 'MD - Anatomy': 'MD/MS - Anatomy', 'MD - Biochemistry': 'MD - Biochemistry',
    'MD - Community Medicine': 'MD - Social & Preventive Medicine / Community Medicine',
    'MD - Dermatology, Venereology & Leprosy': 'MD - Dermatology', 'MD - Emergency Medicine': 'MD - Emergency Medicine',
    'MD - Forensic Medicine': 'MD - Forensic Medicine', 'MD - General Medicine': 'MD - General Medicine',
    'MD - Hospital Administration': 'MD - Hospital Administration',
    'MD - Immuno Haematology & Blood Transfusion': 'MD - Transfusion Medicine / Immuno-Haematology and Blood Transfusion',
    'MD - Microbiology': 'MD - Microbiology', 'MD - Paediatric Medicine': 'MD - Paediatrics', 'MD - Pathology': 'MD - Pathology',
    'MD - Pharmacology': 'MD - Pharmacology', 'MD - Physical Medicine Rehabilitation': 'MD - Physical Medicine and Rehabilitation',
    'MD - Physiology': 'MD - Physiology', 'MD - Psychiatry': 'MD - Psychiatry',
    'MD - Radiation Oncology': 'MD - Radiotherapy / Radiation Oncology', 'MD - Radio Diagnosis': 'MD - Radio-Diagnosis',
    'MD - Respiratory Medicine': 'MD - Respiratory Medicine', 'MD - Sports Medicine': 'MD - Sports Medicine',
    'MS - General Surgery': 'MS - General Surgery', 'MS - Obstetrics & Gynecology': 'MS - Obstetrics and Gynaecology',
    'MS - Ophthalmology': 'MS - Ophthalmology', 'MS - Orthopaedics': 'MS - Orthopaedics',
    'MS - Otorhinolaryngology': 'MS - ENT (Otorhinolaryngology)',
    'Post MBBS DNB - Anaesthesiology': 'DNB - Anaesthesiology (Post-MBBS)',
    'Post MBBS DNB - General Medicine': 'DNB - General Medicine (Post-MBBS)',
    'Post MBBS DNB - General Surgery': 'DNB - General Surgery (Post-MBBS)',
    'Post MBBS DNB - Obstetrics & Gynecology': 'DNB - Obstetrics and Gynaecology (Post-MBBS)',
    'Post MBBS DNB - Ophthalmology': 'DNB - Ophthalmology (Post-MBBS)',
    'Post MBBS DNB - Orthopaedics': 'DNB - Orthopaedics (Post-MBBS)',
    'Post MBBS DNB - Otorhinolarynglogy (ENT)': 'DNB - ENT (Post-MBBS)',
    'Post MBBS DNB - Paediatric': 'DNB - Paediatrics (Post-MBBS)',
    'Post MBBS DNB - Pathology': 'DNB - Pathology (Post-MBBS)',
    'Post MBBS DNB - Radio-diagnosis': 'DNB - Radio-Diagnosis (Post-MBBS)',
    'Post MBBS DNB - Respiratory Medicine': 'DNB - Respiratory Medicine (Post-MBBS)',
    'Post MBBS DNB- Dermatology, Venereology & Leprosy': 'DNB - Dermatology (Post-MBBS)',
    'Post MBBS DNB- Hospital Administration': 'DNB - Hospital Administration (Post-MBBS)',
    'Post MBBS Diploma - Anaesthesiology': 'Diploma in Anaesthesiology',
    'Post MBBS Diploma - Family Medicine': 'Diploma in Family Medicine',
    'Post MBBS Diploma - Obstetrics and Gynaecology': 'Diploma in Obstetrics and Gynaecology',
    'Post MBBS Diploma - Ophthalmology': 'Diploma in Ophthalmology',
    'Post MBBS Diploma - Otorhinolaryngology': 'Diploma in ENT',
    'Post MBBS Diploma - Paediatrics': 'Diploma in Child Health / Paediatrics',
    'Post MBBS Diploma - Radiodiagnosis': 'Diploma in Radio Diagnosis',
    'Post MBBS Diploma - Tuberculosis & Chest Disease': 'Diploma in Respiratory Medicine',
}
CAT_TOKENS = {'UR', 'BCA', 'BCB', 'SC', 'SCD', 'EWS', 'IP', 'IS', 'ESM', 'FF', 'PWD'}


def section_of(printed_course):
    return 'dnb' if printed_course.startswith('Post MBBS DNB') else (
        'diploma' if printed_course.startswith('Post MBBS Diploma') else 'mdms')


def quota_cat(printed_college, printed_course, cat):
    """→ (quota, category) in the 2025 Haryana spellings, or None if unknown."""
    c = re.sub(r'\s+', ' ', cat).strip()
    if section_of(printed_course) == 'dnb':
        q = 'DNB Quota'
    elif c == 'Mgmt':
        return 'Management Quota', 'MNG'
    elif c == 'Minority':
        return 'Minority Quota', 'Minority'
    elif c.startswith('NRI'):
        return 'NRI Quota', 'NRI'
    else:
        q = None
    toks = c.split()
    if not toks or any(t not in CAT_TOKENS for t in toks):
        return None
    if q is None:
        govt = COLLEGES[printed_college][1] == 'Government Institute'
        q = ('State Quota' if govt else 'Private Quota') + ('-Inservice' if 'IS' in toks else '')
    return q, '-'.join('PH' if t == 'PWD' else t for t in toks)


# the two Round 1 cells printed as just "College" (see docstring) — keyed by (S.No, rank, course, category)
R1_TRUNCATED = {('118', '22988', 'Anaesthesiology', 'BCA'): ('Maharaja Agrasen Medical College', 'MD - Anaesthesiology'),
                ('121', '24326', 'MS - Ophthalmology', 'BCB'): ('Maharaja Agrasen Medical College', 'MS - Ophthalmology')}
cl = lambda s: re.sub(r'\s+', ' ', (s or '').replace('\n', ' ')).strip()


def read(pdf, rnd):
    doc = fitz.open(pdf)
    ncols = 10 if rnd == 1 else 13
    lines, date = [], None
    for pno, page in enumerate(doc, 1):
        m = re.search(r'(\d{2}-\d{2}-2026) Provisional Allotment PG-Round (\d) \(2026-27\)', cl(page.get_text()))
        if pno == 1:
            if not m or int(m.group(2)) != rnd:
                raise SystemExit(f'p1: title is not Round {rnd}')
            date = m.group(1)
        tabs = page.find_tables().tables
        if len(tabs) != 1:
            raise SystemExit(f'p{pno}: {len(tabs)} tables')
        for r in tabs[0].extract():
            if len(r) != ncols:
                raise SystemExit(f'p{pno}: row with {len(r)} cells')
            if not cl(r[0]).isdigit():
                continue
            # columns 1-4 = application id, roll, candidate + father's name: never kept
            lines.append([cl(r[0])] + [cl(x) for x in r[5:]])
    return lines, date


def build_rows(lines, rnd):
    sn = [int(x[0]) for x in lines]
    if sn != list(range(1, len(sn) + 1)):
        raise SystemExit('S.No is not 1..N')
    rows, unknown = [], collections.Counter()
    for x in lines:
        sno, rank, col6 = x[0], x[1], x[2]
        if not rank.isdigit():
            raise SystemExit(f'S.No {sno}: rank not numeric')
        college, course, cat = x[3], x[4], x[5]
        if rnd == 1 and college == 'College':
            fix = R1_TRUNCATED.get((sno, rank, course, cat))
            if not fix:
                raise SystemExit(f'S.No {sno}: truncated college cell not in the resolved list')
            college, course = fix
        for v, d, what in ((college, COLLEGES, 'college'), (course, COURSES, 'course')):
            if v not in d:
                unknown[f'{what}: {v}'] += 1
        if college not in COLLEGES or course not in COURSES:
            continue
        qc = quota_cat(college, course, cat)
        if not qc:
            unknown[f'category: {cat}'] += 1
            continue
        sec = section_of(course)
        row = {'sno': int(sno), 'rank': int(rank), 'rank_ai': int(rank), 'quota_raw': cat, 'quota': qc[0],
               'institute_raw': college, 'course_raw': course, 'section': sec,
               'allotted_category': qc[1], 'allotted_category_raw': cat, 'candidate_category': '',
               'remarks': (col6 if col6 not in ('-', '') else '')}
        if sec == 'dnb':
            row['course'] = COURSES[course]
        else:
            row['institute'], row['course'] = COLLEGES[college][0], COURSES[course]
        if rnd == 2:
            if col6 == 'Allocated In Round 2':
                row['round_status'], row['round_status_raw'] = 'fresh', col6
                if any(x[6:9]):
                    raise SystemExit(f'S.No {sno}: fresh line carries a Round 1 seat')
            elif col6 == 'Upgraded in Round 2':
                row['round_status'], row['round_status_raw'] = 'upgraded', col6
                pc, pcr, pcat = x[6], x[7], x[8]
                if not (pc and pcr and pcat) or pc not in COLLEGES or pcr not in COURSES:
                    raise SystemExit(f'S.No {sno}: upgraded line without a known Round 1 seat')
                pq = quota_cat(pc, pcr, pcat)
                if not pq:
                    raise SystemExit(f'S.No {sno}: unknown Round 1 category {pcat}')
                row.update({'prev_institute_raw': pc, 'prev_course_raw': pcr, 'prev_quota_raw': pcat, 'prev_quota': pq[0]})
                if section_of(pcr) == 'dnb':
                    row['prev_course'] = COURSES[pcr]
            else:
                raise SystemExit(f'S.No {sno}: unknown Round 2 remark {col6!r}')
            row['remarks'] = ''
        elif col6 not in ('-', ''):
            row['remarks'] = 'NRI ' + col6
        rows.append(row)
    if unknown:
        raise SystemExit('NOT IN THE MAPS:\n  ' + '\n  '.join(f'{k} x{v}' for k, v in sorted(unknown.items())))
    return rows


if __name__ == '__main__':
    lines, date = read(PDF, RND)
    rows = build_rows(lines, RND)
    d, m, y = date.split('-')
    rnd = f'Round {RND}'
    body = {'authority_code': 'dmer_hr', 'year': '2026-27', 'round': rnd, 'round_order': RND, 'status': opt['--status'],
            'title': f'Haryana PG Medical 2026 — Provisional Allotment, {rnd} (after grievances)',
            'published_on': f'{y}-{m}-{d}',
            'source_file_name': (f'DMER Haryana — Provisional Allotment PG-Round {RND} (2026-27), after grievances, {date}'),
            'notes': ('Haryana (DMER / UHSR counselling portal) provisional allotment after grievances; rank = NEET AIR. '
                      + ('Round 2 lists only seats taken in Round 2 (fresh / upgraded); doctors who kept their Round 1 seat '
                         'are not printed. ' if RND == 2 else '')
                      + 'Post-MBBS DNB and Post-MBBS diploma lines are filed under DNB (hospital names as printed).'),
            'rows': rows}
    sec = collections.Counter(r['section'] for r in rows)
    print(rnd, date, 'rows', len(rows), dict(sec), 'status', dict(collections.Counter(r.get('round_status', '') for r in rows)))
    print('quota', dict(collections.Counter(r['quota'] for r in rows)))
    print('category', dict(collections.Counter(r['allotted_category'] for r in rows)))
    json.dump(body, open(OUT, 'w'), ensure_ascii=False)
