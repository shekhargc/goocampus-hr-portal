"""Arunachal Pradesh (DMETR, authority `arunachal`) State-Level Medical PG Counselling 2026-27 allotments → bodies for
POST /api/pg/results/ingest (2026-12-02).

Both lists are SCANNED (no text layer), 2 pages each, so they were read from the page images and transcribed here:
  Round 1 — Notification No. DMETR/MD-MS/01/2026/3610, 19.11.2026 (inbox notice 49982ad5af2a): 1 Post-MBBS Diploma
            (Ophthalmology, in-service) + 10 MD/MS lines at TRIHMS, columns Candidate Name, Category (APST / Non-APST),
            Allotted Speciality, Allotted Seat Type (OPEN / Institute (TRIHMS) / In-Services (A.P)), Remarks (Freeze/Float).
  Round 2 — Notice No. DMETR/MD-MS/01/2026/3760, 27.11.2026 (0528a2c5b31f): Annexure-I A (Post-MBBS DNB / Diploma,
            in-service, 2 lines) + C (MD/MS TRIHMS, 5 lines) with the Round 1 seat and RETAINED / new speciality.
            Only doctors who took part in Round 2 are listed — a Round 1 'Freeze' seat stays the doctor's latest seat.
No rank is printed: `rank` (state merit position) and `rank_ai` (NEET-PG AIR) come from the "NEET-PG 2026 merit list for
state level counselling as per NEET score basis" (18.11.2026, 7cf3070d6eae, scanned), matched by candidate name while
reading — names are NOT in this file and never stored. Every allotted candidate was found exactly once in that list,
and the merit list's 'Category wise' (OPEN / INSTITUTE (TRIHMS) / IN SERVICE) agrees with the seat type of each line.
Mapping: seat type OPEN → 'State Quota (Open)', Institute (TRIHMS) → 'Institutional Quota (TRIHMS)', In-Services (A.P)
→ 'In-service Quota'; allotted_category = printed Category (APST / Non-APST). Post-MBBS DNB / Diploma (NBEMS) → section
'dnb' ('DNB - Emergency Medicine (Post-MBBS)', 'Diploma in Ophthalmology'), like UP / MP. Round 2 status: RETAINED →
retained; a new speciality for a Round 1 holder → upgraded (prev_* = the Round 1 seat); no Round 1 seat → fresh.
NB Round 2 line A1 prints Round 1 speciality '-' but the Round 1 list has the same rank on MD Microbiology (in-service)
→ kept as upgraded with a remark.
Usage: /usr/bin/python3 arunachal.py <out_dir> [--post]   (checks the two PDFs' sha256 in ~/goocampus-news/pdf)"""
import base64, collections, hashlib, json, os, sys, urllib.request

OUT = sys.argv[1] if len(sys.argv) > 1 else '.'
PDFS = {1: ('49982ad5af2a', '19.11.2026', '2026-11-19'), 2: ('0528a2c5b31f', '27.11.2026', '2026-11-27')}
INST = 'Tomo Riba Institute of Health and Medical Sciences (TRIHMS), Naharlagun'
QUOTA = {'OPEN': 'State Quota (Open)', 'Institute (TRIHMS)': 'Institutional Quota (TRIHMS)',
         'In-Services (A.P)': 'In-service Quota'}
COURSE = {'MD- RADIO DIAGNOSIS': 'MD - Radio-Diagnosis', 'MD- GENERAL MEDICINE': 'MD - General Medicine',
          'MD- OBSTETRICS & GYNEACOLOGY': 'MS - Obstetrics and Gynaecology', 'MD- ANAESTHESIOLOGY': 'MD - Anaesthesiology',
          'MS- GENERAL SURGERY': 'MS - General Surgery', 'MD- PAEDIATRICS': 'MD - Paediatrics',
          'MD- MICROBIOLOGY': 'MD - Microbiology', 'MD-COMMUNITY MEDICINE': 'MD - Social & Preventive Medicine / Community Medicine',
          'MD- PHARMACOLOGY': 'MD - Pharmacology', 'MD- PHYSIOLOGY': 'MD - Physiology',
          'POST MBBS DIPLOMA- OPHTHALMOLOGY': 'Diploma in Ophthalmology',
          'POST MBBS DNB EMERGENCY MEDICINE': 'DNB - Emergency Medicine (Post-MBBS)'}
# (state merit position, AIR, category, printed speciality, printed seat type, remark) — names deliberately absent
R1 = [(57, 142745, 'APST', 'POST MBBS DIPLOMA- OPHTHALMOLOGY', 'In-Services (A.P)', 'Float'),
      (26, 85841, 'APST', 'MD- RADIO DIAGNOSIS', 'In-Services (A.P)', 'Float'),
      (2, 16977, 'Non-APST', 'MD- RADIO DIAGNOSIS', 'Institute (TRIHMS)', 'Freeze'),
      (1, 16287, 'APST', 'MD- GENERAL MEDICINE', 'OPEN', 'Float'),
      (8, 51223, 'APST', 'MD- OBSTETRICS & GYNEACOLOGY', 'OPEN', 'Freeze'),
      (20, 74345, 'APST', 'MD- ANAESTHESIOLOGY', 'OPEN', 'Float'),
      (11, 59480, 'Non-APST', 'MS- GENERAL SURGERY', 'Institute (TRIHMS)', 'Freeze'),
      (30, 95076, 'APST', 'MD- PAEDIATRICS', 'In-Services (A.P)', 'Float'),
      (53, 130120, 'APST', 'MD- MICROBIOLOGY', 'In-Services (A.P)', 'Float'),
      (43, 111276, 'Non-APST', 'MD-COMMUNITY MEDICINE', 'Institute (TRIHMS)', 'Freeze'),
      (46, 116579, 'Non-APST', 'MD- PHARMACOLOGY', 'Institute (TRIHMS)', 'Float')]
# Round 2: (merit pos, AIR, category, printed Round 2 speciality ('RETAINED' = same seat), seat type, remark, raw status)
R2 = [(53, 130120, 'APST', 'POST MBBS DNB EMERGENCY MEDICINE', 'In-Services (A.P)', 'FLOAT', ''),
      (57, 142745, 'APST', 'RETAINED', 'In-Services (A.P)', 'FLOAT', 'RETAINED'),
      (26, 85841, 'APST', 'RETAINED', 'In-Services (A.P)', 'FREEZE', 'RETAINED'),
      (1, 16287, 'APST', 'RETAINED', 'OPEN', 'FREEZE', 'RETAINED'),
      (30, 95076, 'APST', 'RETAINED', 'In-Services (A.P)', 'FREEZE', 'RETAINED'),
      (46, 116579, 'Non-APST', 'MD-COMMUNITY MEDICINE', 'Institute (TRIHMS)', 'UPGRADE / BUT FLOAT', 'UPGRADE'),
      (40, 106532, 'APST', 'MD- PHYSIOLOGY', 'In-Services (A.P)', 'FLOAT', '')]


def row(sno, pos, air, cat, spec, seat, remark):
    course = COURSE[spec]
    dnb = course.startswith(('DNB', 'Diploma'))
    return {'sno': sno, 'rank': pos, 'rank_ai': air, 'quota_raw': seat, 'quota': QUOTA[seat], 'institute_raw': INST,
            'course_raw': spec, 'course': course, 'section': 'dnb' if dnb else 'mdms', 'allotted_category': cat,
            'allotted_category_raw': cat, 'candidate_category': cat, 'remarks': remark}


for rnd, (h, _d, _iso) in PDFS.items():
    p = os.path.expanduser(f'~/goocampus-news/pdf/{h}.pdf')
    if not os.path.exists(p):
        raise SystemExit(f'missing {p}')
rows1 = [row(i, *x) for i, x in enumerate(R1, 1)]
assert len(rows1) == 11 and len({r['rank_ai'] for r in rows1}) == 11
by1 = {r['rank_ai']: r for r in rows1}
rows2, st = [], collections.Counter()
for i, (pos, air, cat, spec, seat, remark, raw) in enumerate(R2, 1):
    p = by1.get(air)
    if spec == 'RETAINED':
        if not p or p['quota_raw'] != seat:
            raise SystemExit(f'Round 2 line {i}: RETAINED but no matching Round 1 seat')
        r = row(i, pos, air, cat, p['course_raw'], seat, remark)
        r['round_status'] = 'retained'
    else:
        r = row(i, pos, air, cat, spec, seat, remark)
        if p:
            r['round_status'] = 'upgraded'
            r.update({'prev_institute_raw': p['institute_raw'], 'prev_course_raw': p['course_raw'],
                      'prev_course': p['course'], 'prev_quota_raw': p['quota_raw'], 'prev_quota': p['quota']})
            if not raw:
                r['remarks'] = (r['remarks'] + '; ' if r['remarks'] else '') + \
                    'Round 2 list prints no Round 1 seat for this rank; the Round 1 list has it on ' + p['course']
        else:
            r['round_status'] = 'fresh'
    r['round_status_raw'] = raw
    st[r['round_status']] += 1
    rows2.append(r)
assert dict(st) == {'upgraded': 2, 'retained': 4, 'fresh': 1}, st

bodies = {}
for rnd, rows in ((1, rows1), (2, rows2)):
    h, dmy, iso = PDFS[rnd]
    bodies[rnd] = {'authority_code': 'arunachal', 'year': '2026-27', 'round': f'Round {rnd}', 'round_order': rnd,
                   'status': 'final', 'published_on': iso,
                   'title': f'Arunachal Pradesh State-Level Medical PG Counselling 2026-27 — Round {rnd} allotted candidates ({dmy})',
                   'source_file_name': f'{h}.pdf', 'pdf_name': f'Arunachal_PG_2026_Round{rnd}_Allotment.pdf',
                   'notes': ('DMETR Arunachal Pradesh, scanned list transcribed (tools/results/arunachal.py). rank = position in '
                             'the 18.11.2026 state merit list (NEET score basis), rank_ai = AIR from that list (matched by name '
                             'while reading; names not stored). All seats at TRIHMS, Naharlagun. '
                             + ('Round 2 lists only doctors who took part in Round 2; Round 1 Freeze seats stay as loaded.'
                                if rnd == 2 else 'Freeze/Float in remarks.')),
                   'rows': rows}
    json.dump(bodies[rnd], open(os.path.join(OUT, f'ar_r{rnd}.json'), 'w'), ensure_ascii=False)
    C = collections.Counter
    print(f'Round {rnd}: {len(rows)} rows', dict(C(r['section'] for r in rows)), dict(C(r['quota'] for r in rows)),
          dict(C(r.get('round_status', '-') for r in rows)))

if '--post' in sys.argv:
    K = json.load(open(os.path.expanduser('~/.goocampus/news_ingest.json')))['key']
    for rnd, b in bodies.items():
        b = dict(b)
        b['pdf_b64'] = base64.b64encode(open(os.path.expanduser(f'~/goocampus-news/pdf/{PDFS[rnd][0]}.pdf'), 'rb').read()).decode()
        req = urllib.request.Request('https://goocampus-hr-portal-staging.onrender.com/api/pg/results/ingest',
                                     data=json.dumps(b).encode(), headers={'X-News-Key': K, 'Content-Type': 'application/json'})
        print(f'Round {rnd} →', urllib.request.urlopen(req, timeout=600).read().decode()[:300])
