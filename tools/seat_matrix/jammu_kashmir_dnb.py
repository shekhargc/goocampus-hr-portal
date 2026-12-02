"""Jammu & Kashmir NEET PG DNB 2026 seat matrix (J&K BOPEE "SEAT MATRIX OF NEET PG DNB COURSES … FIRST ROUND OF
PHYSICAL COUNSELLING", V 1.0, 26-11-2026; 4 pages, text layer) → body "Jammu & Kashmir — DNB — State Counselling"
(authority jk_bopee, its own body like "All India MCC — DNB"; the MD/MS body is never touched).
  p1-2  Post MBBS DNB (Broad Speciality): S NO | PART | INSTITUTION CODE | HOSPITAL/INSTITUTION | DISCIPLINE | INTAKE |
        OM | CAT+UT OF LADAKH  — TOTAL 46 = OM 18 + CAT 28
  p3    Post MBBS Diploma (Broad Speciality): same columns (UT for INTAKE) — TOTAL 24 = OM 9 + CAT 15
  p4    category table (OM/EWS/SC/ST-I/ST-II/RBA/ALC-IB/OBC/STK-STL; 46 and 24) + notes.
In-service seats at government hospitals. Hospital = the printed full name (founder rule: DNB hospitals as printed);
the institution code stays in college_code. Course: 'DNB - <discipline> (Post-MBBS)' / the standard 'Diploma in …'
name (J&K's DNB allotment list reader tools/results/jammu_kashmir.py uses the same names). quota 'DNB Quota (In-service)'
(as Karnataka / West Bengal); category OM / 'Reserved (CAT & UT Ladakh)' as the J&K MD/MS reader (the PDF does not split
reserved seats per hospital). Checks: INTAKE = OM + CAT on every line, columns vs the printed TOTAL rows, and the p4
category totals.
Usage: /usr/bin/python3 jammu_kashmir_dnb.py <bopee_dnb_matrix.pdf> <out.json>   (POST=1 to upload to staging)"""
import base64, collections, hashlib, json, os, re, sys, urllib.request
import fitz

PDF, OUT = sys.argv[1], sys.argv[2]
cl = lambda s: ' '.join((s or '').split())
DNB = {'General Medicine': 'General Medicine', 'General Surgery': 'General Surgery', 'Otorhinolaryngology (ENT)': 'ENT',
       'Paediatrics': 'Paediatrics', 'Pharmacology': 'Pharmacology', 'Anaesthesiology': 'Anaesthesiology',
       'Obstetrics and Gynaecology': 'Obstetrics and Gynaecology', 'Orthopaedics': 'Orthopaedics', 'Pathology': 'Pathology',
       'Community Medicine': 'Community Medicine', 'Dermatology, Venereology and Leprosy': 'Dermatology',
       'Microbiology': 'Microbiology', 'Psychiatry': 'Psychiatry', 'Family Medicine': 'Family Medicine',
       'Emergency Medicine': 'Emergency Medicine', 'Forensic Medicine': 'Forensic Medicine', 'Opthalmology': 'Ophthalmology',
       'Anatomy': 'Anatomy', 'Physiology': 'Physiology', 'Hospital Administration': 'Hospital Administration'}
DIP = {'Obstetrics and Gynaecology': 'Diploma in Obstetrics and Gynaecology',
       'Obstetrics & Gynaecology': 'Diploma in Obstetrics and Gynaecology', 'Anaesthesiology': 'Diploma in Anaesthesiology',
       'Opthalmology': 'Diploma in Ophthalmology', 'ENT': 'Diploma in ENT', 'Paediatrics': 'Diploma in Child Health / Paediatrics',
       'Radio Diagnosis': 'Diploma in Radio Diagnosis', 'Tuberculosis & Chest Disease': 'Diploma in Respiratory Medicine',
       'Family Medicine': 'Diploma in Family Medicine'}
RES = 'Reserved (CAT & UT Ladakh)'
num = lambda s: int(cl(s)) if cl(s) else 0

doc = fitz.open(PDF)
if len(doc) != 4:
    raise SystemExit(f'expected 4 pages, got {len(doc)}')
lines, totals, unknown = [], {}, collections.Counter()
for pno, kind in ((0, 'dnb'), (1, 'dnb'), (2, 'dip')):
    t = doc[pno].find_tables().tables[0].extract()
    code = name = ''
    for r in t:
        r8 = [x or '' for x in r]
        if cl(r8[4]).startswith('TOTAL'):
            totals[kind] = (num(r8[5]), num(r8[6]), num(r8[7])); continue
        if cl(r8[1]) not in 'ABCDEFGH' or not cl(r8[1]) or not cl(r8[4]):
            continue
        # the code / name cell sits on ONE row of a hospital's block (often not the first) → read the block's code
        # from the page text order instead: carry the last non-empty code forward and back-fill the block start
        lines.append({'kind': kind, 'page': pno + 1, 'sno': cl(r8[0]), 'part': cl(r8[1]), 'code': cl(r8[2]),
                      'name': re.sub(r'\s+', ' ', (r8[3] or '').replace('\n', ' ')).strip(),
                      'disc': cl(r8[4]), 'intake': num(r8[5]), 'om': num(r8[6]), 'cat': num(r8[7])})
# a hospital block = consecutive lines from a PART 'A' to before the next 'A' (same page section); its code/name are on
# whichever row of the block carries them
blocks, cur = [], []
for x in lines:
    has_code = any(y['code'] for y in cur)
    if cur and (x['part'] == 'A' or (x['code'] and has_code) or (x['kind'] != cur[-1]['kind'])):
        blocks.append(cur); cur = []
    cur.append(x)
if cur:
    blocks.append(cur)
rows = []
for b in blocks:
    codes = {x['code'] for x in b if x['code']}
    names = [x['name'] for x in b if x['name']]
    if len(codes) != 1:
        raise SystemExit(f'block without exactly one institution code: {[x["disc"] for x in b]} {codes}')
    code = codes.pop()
    for x in b:
        if x['intake'] != x['om'] + x['cat']:
            raise SystemExit(f'{code} {x["disc"]}: intake {x["intake"]} != OM {x["om"]} + CAT {x["cat"]}')
        m = DNB if x['kind'] == 'dnb' else DIP
        if x['disc'] not in m:
            unknown[f'{x["kind"]}: {x["disc"]}'] += 1; continue
        course = f'DNB - {m[x["disc"]]} (Post-MBBS)' if x['kind'] == 'dnb' else m[x['disc']]
        for cat, n in (('OM', x['om']), (RES, x['cat'])):
            if n:
                rows.append({'college_code': 'JK-' + re.sub(r'[^A-Z0-9]+', '-', code.upper()).strip('-')[:40],
                             'state': 'Jammu and Kashmir', 'college_name': names[0] if names else code, 'course_name': course,
                             'course_code': '', 'section': 'dnb', 'institute_type': 'Government Institute',
                             'quota': 'DNB Quota (In-service)', 'category': cat, 'seats': n, 'category_code': '',
                             'cutoff_institute': '', 'cutoff_course': '', 'cutoff_quota': '', 'cutoff_category': '',
                             'has_cutoff': 0, 'new_reason': 'new_college', 'remarks': f'BOPEE code {code}'})
if unknown:
    raise SystemExit(f'NOT IN THE MAPS: {dict(unknown)}')
p4 = doc[3].get_text()
cat_tot = [int(x) for x in re.findall(r'TOTAL J&K & LADAKH\s*\n\s*(\d+)', p4)]
checks = {}
for kind, label in (('dnb', 'Post-MBBS DNB'), ('dip', 'Post-MBBS Diploma')):
    got = [x for x in lines if x['kind'] == kind]
    s = (sum(x['intake'] for x in got), sum(x['om'] for x in got), sum(x['cat'] for x in got))
    checks[label] = {'read': s, 'printed_total': totals.get(kind)}
    if s != totals.get(kind):
        raise SystemExit(f'{label}: read {s} vs printed TOTAL {totals.get(kind)}')
if cat_tot != [46, 24] or (totals['dnb'][0], totals['dip'][0]) != (46, 24):
    raise SystemExit(f'category table totals {cat_tot} vs matrix {totals}')
for i, r in enumerate(rows, 1):
    r['sl_no'] = i
seats = sum(r['seats'] for r in rows)
print(json.dumps(checks), '| rows', len(rows), 'seats', seats, '| hospitals', len({r['college_name'] for r in rows}))
assert seats == 70
json.dump(rows, open(OUT, 'w'), ensure_ascii=False)
if os.environ.get('POST'):
    KEY = json.load(open(os.path.expanduser('~/.goocampus/news_ingest.json')))['key']
    p = {'body': 'Jammu & Kashmir — DNB — State Counselling', 'year': '2026-27', 'section': 'state', 'authority_code': 'jk_bopee',
         'sort_order': 2, 'rows': rows,
         'source_file_name': 'J&K BOPEE Seat Matrix of NEET PG DNB Courses 2026 (Post-MBBS DNB + Post-MBBS Diploma), First Round, V 1.0, 26-11-2026',
         'pdf_name': 'JKBOPEE_DNB2026_Seat_Matrix_Round1_2026-11-26.pdf', 'pdf_b64': base64.b64encode(open(PDF, 'rb').read()).decode(),
         'notes': f'70 in-service seats (46 Post-MBBS DNB + 24 Post-MBBS Diploma) at government hospitals; OM / reserved as printed; sha256 {hashlib.sha256(open(PDF, "rb").read()).hexdigest()}.'}
    req = urllib.request.Request('https://goocampus-hr-portal-staging.onrender.com/api/pg/seat-matrix/ingest', data=json.dumps(p).encode(),
                                 headers={'X-News-Key': KEY, 'Content-Type': 'application/json'})
    print(urllib.request.urlopen(req, timeout=600).read().decode()[:300])
