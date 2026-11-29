"""Manipur (DME Manipur) State Level Medical PG Counselling 2026-27 — "Seat matrix for Round 2" (notification
No. DME-5/1/2026-HEALTH, Imphal 26.11.2026, inbox 2008, 5 pages, scanned — no text layer). Every line is hard-coded
from the page images and checked against the printed table totals; the PDF is pinned by SHA-256.

  p1  notification: Clear Vacancy = seats not occupied at the end of Round 1; Virtual Vacancy = seats held by 'Float'
      candidates that open only if that candidate is upgraded.
  p2  RIMS clear vacancy (40)        p3  RIMS virtual vacancy (35)
  p4  JNIMS clear (23) + virtual (17) p5  SAHS clear (6) + virtual (2)
One line = one seat (Specialty / Course, Quota, Seat Category).

Stored: the 69 CLEAR vacancies only (virtual vacancies are counted and checked, not stored as seats — as
maharashtra_round2.py / odisha_round2.py). Quota spellings = the loaded Round 1 results (tools/results/manipur.py):
RIMS Open, Non-RIMS Open, RIMS In-service, JNIMS Direct, JNIMS Institutional Preference, JNIMS In-service, SAHS Direct,
SAHS In-service, SAHS Management. Category as printed (UR, OBC, OBC-M, OBC-MP, SC, ST, EWS). College names = College
Database names. No 2025 Manipur state cut-offs exist, so nothing is bridged (has_cutoff 0).
Body "Manipur — Round 2 — State Counselling" (authority dhs_manipur, round_no 2, list_type vacancy).
    /usr/bin/python3 tools/seat_matrix/manipur_round2.py <matrix.pdf> <out.json>
"""
import collections, hashlib, json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
from common import build, report

if len(sys.argv) != 3:
    raise SystemExit(__doc__)
PDF, OUT = sys.argv[1:3]
got = hashlib.sha256(open(PDF, 'rb').read()).hexdigest()
if not got.startswith('4d08db050d0d71d1'):
    raise SystemExit(f'{PDF}: SHA-256 {got[:16]} is not the pinned file (inbox 2008)')

COLLEGES = {'RIMS': 'Regional Institute of Medical Sciences, Imphal',
            'JNIMS': 'Jawaharlal Nehru Institute of Medical Sciences, Porompet, Imphal',
            'SAHS': 'Shija Academy of Health Sciences, Imphal West'}
TYPE = {'RIMS': 'Central Government Institute', 'JNIMS': 'Government Institute', 'SAHS': 'Private Institute'}
QUOTA = {'RIMS Graduate Open': 'RIMS Open', 'Non-RIMS Open': 'Non-RIMS Open', 'RIMS In-Service': 'RIMS In-service',
         'JNIMS Direct': 'JNIMS Direct', 'JNIMS Institutional Preference': 'JNIMS Institutional Preference',
         'JNIMS In-Service': 'JNIMS In-service', 'SAHS Direct': 'SAHS Direct', 'SAHS In-Service': 'SAHS In-service',
         'SAHS Management': 'SAHS Management'}
COURSES = {'MD (Gen. Medicine)': 'MD - General Medicine', 'MS (Obst. & Gynaecology)': 'MS - Obstetrics and Gynaecology',
           'MS (Orthopaedics)': 'MS - Orthopaedics', 'MD (Paediatrics)': 'MD - Paediatrics',
           'MD (Radiodiagnosis)': 'MD - Radio-Diagnosis', 'MD (Respiratory Medicine)': 'MD - Respiratory Medicine',
           'MD (Anaesthesiology)': 'MD - Anaesthesiology',
           'MD (Community Medicine/PSM)': 'MD - Social & Preventive Medicine / Community Medicine',
           'MD (Physiology)': 'MD - Physiology', 'MS (Gen. Surgery)': 'MS - General Surgery', 'MD (Anatomy)': 'MD/MS - Anatomy',
           'MD (Biochemistry)': 'MD - Biochemistry', 'MD (Dermatology & VL)': 'MD - Dermatology',
           'MD (Forensic Med & Toxi)': 'MD - Forensic Medicine', 'MD (Microbiology)': 'MD - Microbiology',
           'MS (Otorhinolaryngology)': 'MS - ENT (Otorhinolaryngology)', 'MD (Pathology)': 'MD - Pathology',
           'MD (Pharmacology)': 'MD - Pharmacology', 'MD (PMR)': 'MD - Physical Medicine and Rehabilitation',
           'MD (Radiation Oncology)': 'MD - Radiotherapy / Radiation Oncology', 'MD (Sports Medicine)': 'MD - Sports Medicine',
           'MD (Transfusion Medicine)': 'MD - Transfusion Medicine / Immuno-Haematology and Blood Transfusion',
           'MS (Ophthalmology)': 'MS - Ophthalmology', 'MD (Psychiatry)': 'MD - Psychiatry'}
CATS = {'UR', 'OBC', 'OBC-M', 'OBC-MP', 'SC', 'ST', 'EWS'}

GM, OBG, ORTH, PAED, RD, RESP = 'MD (Gen. Medicine)', 'MS (Obst. & Gynaecology)', 'MS (Orthopaedics)', 'MD (Paediatrics)', \
    'MD (Radiodiagnosis)', 'MD (Respiratory Medicine)'
AN, CM, PHY, GS, ANAT, BIO = 'MD (Anaesthesiology)', 'MD (Community Medicine/PSM)', 'MD (Physiology)', 'MS (Gen. Surgery)', \
    'MD (Anatomy)', 'MD (Biochemistry)'
DVL, FMT, MIC, ENT, PATH, PHAR = 'MD (Dermatology & VL)', 'MD (Forensic Med & Toxi)', 'MD (Microbiology)', \
    'MS (Otorhinolaryngology)', 'MD (Pathology)', 'MD (Pharmacology)'
PMR, RONC, SPORT, TM, OPH, PSY = 'MD (PMR)', 'MD (Radiation Oncology)', 'MD (Sports Medicine)', 'MD (Transfusion Medicine)', \
    'MS (Ophthalmology)', 'MD (Psychiatry)'
RGO, NRO, RIS = 'RIMS Graduate Open', 'Non-RIMS Open', 'RIMS In-Service'
JD, JIP, JIS = 'JNIMS Direct', 'JNIMS Institutional Preference', 'JNIMS In-Service'
SM, SD, SIS = 'SAHS Management', 'SAHS Direct', 'SAHS In-Service'

TABLES = {   # (college, clear|virtual): (printed total, [(course, quota, category) per Sl. No.])
    ('RIMS', 'clear'): (40, [
        (GM, RGO, 'UR'), (GM, RGO, 'UR'), (OBG, RGO, 'UR'), (ORTH, RGO, 'UR'), (PAED, RGO, 'UR'), (RD, RGO, 'UR'),
        (RESP, RGO, 'UR'), (AN, NRO, 'UR'), (CM, NRO, 'UR'), (PHY, NRO, 'UR'), (GS, NRO, 'UR'),
        (AN, RIS, 'EWS'), (AN, RIS, 'OBC'), (AN, RIS, 'OBC'), (ANAT, RIS, 'UR'), (ANAT, RIS, 'UR'), (ANAT, RIS, 'OBC'),
        (BIO, RIS, 'UR'), (BIO, RIS, 'OBC'), (CM, RIS, 'UR'), (CM, RIS, 'UR'), (CM, RIS, 'OBC'), (DVL, RIS, 'UR'),
        (FMT, RIS, 'UR'), (MIC, RIS, 'UR'), (ENT, RIS, 'OBC'), (PATH, RIS, 'UR'), (PATH, RIS, 'OBC'), (PATH, RIS, 'SC'),
        (PHAR, RIS, 'UR'), (PHAR, RIS, 'OBC'), (PHY, RIS, 'UR'), (PHY, RIS, 'OBC'), (PHY, RIS, 'SC'), (PMR, RIS, 'OBC'),
        (RONC, RIS, 'OBC'), (SPORT, RIS, 'UR'), (GS, RIS, 'UR'), (GS, RIS, 'OBC'), (TM, RIS, 'UR')]),
    ('RIMS', 'virtual'): (35, [
        (AN, RGO, 'UR'), (AN, RGO, 'UR'), (AN, RGO, 'OBC'), (DVL, RGO, 'UR'), (GM, RGO, 'OBC'), (OBG, RGO, 'OBC'),
        (OPH, RGO, 'UR'), (ENT, RGO, 'UR'), (GS, RGO, 'UR'), (GS, RGO, 'OBC'), (GM, NRO, 'UR'),
        (AN, RIS, 'UR'), (AN, RIS, 'UR'), (AN, RIS, 'SC'), (BIO, RIS, 'UR'), (MIC, RIS, 'UR'), (OBG, RIS, 'UR'),
        (OBG, RIS, 'OBC'), (OBG, RIS, 'OBC'), (OBG, RIS, 'SC'), (OPH, RIS, 'UR'), (ORTH, RIS, 'UR'), (ORTH, RIS, 'UR'),
        (ORTH, RIS, 'OBC'), (ENT, RIS, 'UR'), (PAED, RIS, 'UR'), (PAED, RIS, 'OBC'), (PATH, RIS, 'UR'), (PMR, RIS, 'UR'),
        (PSY, RIS, 'UR'), (RD, RIS, 'UR'), (RESP, RIS, 'UR'), (RESP, RIS, 'OBC'), (GS, RIS, 'UR'), (GS, RIS, 'UR')]),
    ('JNIMS', 'clear'): (23, [
        (AN, JD, 'UR'), (AN, JD, 'UR'), (BIO, JD, 'OBC-MP'), (GS, JD, 'OBC-M'), (PHY, JD, 'OBC-M'), (PSY, JD, 'UR'),
        (FMT, JIP, 'ST'), (ENT, JIP, 'UR'), (RD, JIP, 'UR'), (AN, JIS, 'UR'), (AN, JIS, 'ST'), (ANAT, JIS, 'ST'),
        (GM, JIS, 'UR'), (MIC, JIS, 'UR'), (OBG, JIS, 'ST'), (OBG, JIS, 'OBC-M'), (PATH, JIS, 'UR'), (PATH, JIS, 'UR'),
        (PATH, JIS, 'ST'), (PATH, JIS, 'OBC-M'), (PHAR, JIS, 'UR'), (CM, JIS, 'UR'), (CM, JIS, 'ST')]),
    ('JNIMS', 'virtual'): (17, [
        (AN, JD, 'ST'), (GM, JD, 'UR'), (GM, JD, 'ST'), (GS, JD, 'UR'), (GS, JD, 'UR'), (GS, JD, 'UR'), (GS, JD, 'ST'),
        (OBG, JD, 'ST'), (OPH, JD, 'UR'), (ORTH, JD, 'UR'), (ORTH, JD, 'ST'), (AN, JIP, 'OBC-M'), (AN, JIS, 'UR'),
        (GM, JIS, 'UR'), (OBG, JIS, 'UR'), (OPH, JIS, 'UR'), (RESP, JIS, 'UR')]),
    ('SAHS', 'clear'): (6, [(BIO, SM, 'UR'), (RD, SM, 'UR'), (GS, SM, 'UR'), (RD, SD, 'UR'), (GM, SIS, 'OBC-M'),
                            (GS, SIS, 'ST')]),
    ('SAHS', 'virtual'): (2, [(GM, SM, 'UR'), (BIO, SD, 'UR')]),
}
NEWS = {'clear': 69, 'virtual': 54}      # DME notice headline: 69 clear and 54 virtual vacancies

checks, rows = {}, []
tot = collections.Counter()
virtual = collections.Counter()
for (col, kind), (printed, lines) in TABLES.items():
    checks[f'{col} {kind} total'] = (len(lines), printed)
    for course, quota, cat in lines:
        if course not in COURSES or quota not in QUOTA or cat not in CATS:
            raise SystemExit(f'{col} {kind}: unknown {course} / {quota} / {cat}')
        if not quota.startswith(col if col != 'RIMS' else ('RIMS', 'Non-RIMS')):
            raise SystemExit(f'{col} {kind}: quota {quota} is not this college\'s')
        tot[kind] += 1
        if kind == 'clear':
            rows.append({'college': COLLEGES[col], 'course': COURSES[course], 'quota': QUOTA[quota], 'seats': 1,
                         'section': 'mdms', 'category': cat, 'institute_type': TYPE[col]})
        else:
            virtual[(col, QUOTA[quota])] += 1
for k, n in NEWS.items():
    checks[f'all colleges {k} = notice'] = (tot[k], n)

merged = collections.Counter()                     # one row per college × course × quota × category
for r in rows:
    merged[(r['college'], r['course'], r['quota'], r['category'], r['institute_type'])] += 1
rows = [{'college': c, 'course': k, 'quota': q, 'seats': n, 'section': 'mdms', 'category': cat, 'institute_type': t}
        for (c, k, q, cat, t), n in merged.items()]
out = build(rows, [], 'Manipur', 'MN', lambda q: (q + '$',))
for r in out:
    r['new_reason'] = ''                            # no 2025 Manipur cut-offs exist — not "new", just unbridged
json.dump({'rows': out, 'checks': checks, 'virtual_vacancy_not_stored': {f'{a} | {b}': n for (a, b), n in virtual.items()}},
          open(OUT, 'w'), ensure_ascii=False, indent=0)
report(out, checks)
print('virtual vacancies (counted, not stored):', dict(virtual))
