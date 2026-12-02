"""Tamil Nadu Selection Committee — in-service DNB (Broad Speciality Post MBBS + 2-year DNB Diploma) allotments 2026-27
→ ingest bodies as SEPARATE lists 'Round 1 (In-service DNB)' / 'Round 2 (In-service DNB)' (section 'dnb', hospitals as
printed), so TN's main MD/MS Round 1 / Round 2 are never replaced. (2026-12-02)

Sources (tnmedicalselection.net, tag cssPG004; first missed by the fetcher — its exclude 'POST DIPLOMA' also dropped
"Post MBBS and Post Diploma" lists; fixed 2026-12-02):
  news/05112026054621.pdf  "Provisional List of Candidates allotted on - 05.11.2026"  (11 lines, 1 page)
  news/24112026031101.pdf  "Provisional List of Candidates allotted on - 24.11.2026"  (5 lines, 1 page; ALLOTTED FROM column)
Columns: SNO, GRANK (position in the in-service DNB provisional rank list, 28.10.2026), APP.NO / ARNO, NAME, COMMUNITY,
SERVICE, T.MARK, [ALLOTTED FROM,] ALLOTTED TO ("Post MBBS - <course> <hospital>" / "DNB 2 years Diploma - <course> <hospital>").
APP.NO and NAME are never read into the output.
rank = GRANK. rank_ai = NEET-PG AIR: GRANK → roll in the rank list (839c6d34eeff.pdf, in memory) → AIR from the NBEMS
NEET-PG 2026 result file (--nbems <neet2026.json> {roll: {air, ...}}). Without --nbems rank_ai stays empty and --post
refuses (the website reads COALESCE(rank_ai, rank) as AIR — a service-list position must never show as an AIR).
Round 2 lists only movements: same seat as Round 1 for that GRANK = retained; ALLOTTED FROM filled = upgraded (prev_*);
otherwise fresh. quota = 'In-service Quota (DNB)', allotted_category = COMMUNITY as printed.
Usage: /usr/bin/python3 tamil_nadu_dnb.py <r1.pdf> <r2.pdf> <ranklist.pdf> <out_dir> [--nbems neet2026.json] [--post]"""
import base64, collections, json, os, re, sys, urllib.request
import fitz

args = sys.argv[1:]
NB = None
if '--nbems' in args:
    i = args.index('--nbems'); NB = args[i + 1]; del args[i:i + 2]
POST = '--post' in args
args = [a for a in args if a != '--post']
R1PDF, R2PDF, RANKPDF, OUT = args
COURSE = {'General Medicinie': 'DNB - General Medicine (Post-MBBS)', 'General Medicine': 'DNB - General Medicine (Post-MBBS)',
          'Paediatrics': 'DNB - Paediatrics (Post-MBBS)', 'General Surgery': 'DNB - General Surgery (Post-MBBS)',
          'Obstetrics and Gynaecology': 'DNB - Obstetrics and Gynaecology (Post-MBBS)',
          'Orthopaedic Surgery': 'DNB - Orthopaedics (Post-MBBS)'}
DIPLOMA = {'Radio diagnosis': 'Diploma in Radio Diagnosis', 'Paediatrics': 'Diploma in Child Health / Paediatrics'}
COMM = {'BC', 'BCM', 'MBC&DNC', 'MBC', 'DNC', 'SC', 'SCA', 'ST', 'OC'}
SEAT = re.compile(r'(Post MBBS|DNB 2 years Diploma) - (.+?) ((?:Govt\.|Government) .+)$')
clean = lambda s: re.sub(r'\s+', ' ', (s or '').replace('\n', ' ')).strip()


def seat(text):
    m = SEAT.fullmatch(clean(text))
    if not m:
        raise SystemExit(f'seat text not understood: {text!r}')
    kind, crs, hosp = m.groups()
    c = (COURSE if kind == 'Post MBBS' else DIPLOMA).get(crs)
    if not c:
        raise SystemExit(f'course not in the map: {kind} / {crs}')
    return c, clean(text), hosp


def table(pdf, ncols, date):
    d = fitz.open(pdf)
    if 'DNB Broad Speciality Post MBBS and Post Diploma Courses Session :2026 - 2027' not in d[0].get_text() \
            or f'Provisional List of Candidates allotted on - {date}' not in d[0].get_text():
        raise SystemExit(f'{os.path.basename(pdf)}: title / date changed')
    rows = [r for p in d for t in p.find_tables().tables for r in t.extract()]
    if len({len(r) for r in rows}) != 1 or len(rows[0]) != ncols:
        raise SystemExit(f'{os.path.basename(pdf)}: expected {ncols} columns')
    body = [r for r in rows[1:] if (r[0] or '').strip().isdigit()]
    if [int(r[0]) for r in body] != list(range(1, len(body) + 1)):
        raise SystemExit('SNO not 1..N')
    return body


air_of = {}
if NB:
    nb = json.load(open(NB)); nb = nb if isinstance(nb, dict) else {x['roll']: x for x in nb}
    rk = [r for p in fitz.open(RANKPDF) for t in p.find_tables().tables for r in t.extract()]
    for r in rk:
        if (r[0] or '').strip().isdigit() and re.fullmatch(r'2666\d{7}', (r[2] or '').strip()):
            a = (nb.get(r[2].strip()) or {}).get('air')
            if a:
                air_of[int(r[0])] = int(a)
    del nb, rk

r1 = []
for r in table(R1PDF, 8, '05.11.2026'):
    sno, grank, comm, serv, mark, to = int(r[0]), int(r[1]), clean(r[4]), clean(r[5]), clean(r[6]), r[7]
    if comm not in COMM or serv != 'Service':
        raise SystemExit(f'R1 SNO {sno}: community/service not as expected')
    c, raw, hosp = seat(to)
    r1.append({'sno': sno, 'rank': grank, 'rank_ai': air_of.get(grank), 'quota_raw': 'Service',
               'quota': 'In-service Quota (DNB)', 'institute_raw': hosp, 'course_raw': raw, 'course': c, 'section': 'dnb',
               'allotted_category': comm, 'allotted_category_raw': comm, 'candidate_category': comm, 'remarks': ''})
by1 = {x['rank']: x for x in r1}
r2, st = [], collections.Counter()
for r in table(R2PDF, 9, '24.11.2026'):
    sno, grank, comm, serv, frm, to = int(r[0]), int(r[1]), clean(r[4]), clean(r[5]), clean(r[7]), r[8]
    if comm not in COMM or serv != 'Service':
        raise SystemExit(f'R2 SNO {sno}: community/service not as expected')
    c, raw, hosp = seat(to)
    x = {'sno': sno, 'rank': grank, 'rank_ai': air_of.get(grank), 'quota_raw': 'Service', 'quota': 'In-service Quota (DNB)',
         'institute_raw': hosp, 'course_raw': raw, 'course': c, 'section': 'dnb', 'allotted_category': comm,
         'allotted_category_raw': comm, 'candidate_category': comm, 'remarks': ''}
    p = by1.get(grank)
    if frm:
        fc, fraw, fh = seat(frm)
        if not p or p['course_raw'] != fraw:
            raise SystemExit(f'R2 SNO {sno}: ALLOTTED FROM does not match the Round 1 line of GRANK {grank}')
        x.update({'round_status': 'upgraded', 'prev_institute_raw': fh, 'prev_course_raw': fraw, 'prev_course': fc,
                  'prev_quota_raw': 'Service', 'prev_quota': 'In-service Quota (DNB)'})
    elif p and p['course_raw'] == raw:
        x['round_status'] = 'retained'
    else:
        x['round_status'] = 'fresh'
    st[x['round_status']] += 1
    r2.append(x)

bodies = {}
for n, rows, date, iso, pdf in ((1, r1, '05.11.2026', '2026-11-05', R1PDF), (2, r2, '24.11.2026', '2026-11-24', R2PDF)):
    bodies[n] = {'authority_code': 'dmer_tn', 'year': '2026-27', 'round': f'Round {n} (In-service DNB)', 'round_order': n,
                 'status': 'provisional', 'published_on': iso,
                 'title': f'Tamil Nadu in-service DNB (Post MBBS + 2-year DNB Diploma) — provisional allotment ({date})',
                 'source_file_name': os.path.basename(pdf), 'pdf_name': f'TN_InService_DNB_2026_Round{n}.pdf',
                 'notes': ('TN Selection Committee in-service DNB route (separate from the MD/MS lists). rank = position in the '
                           'in-service DNB rank list (GRANK); rank_ai = NEET-PG AIR via roll → NBEMS. '
                           + ('Round 2 lists only movements; Round 1 seats not listed stay as loaded.' if n == 2 else '')),
                 'rows': rows}
    json.dump(bodies[n], open(os.path.join(OUT, f'tn_dnb_r{n}.json'), 'w'), ensure_ascii=False)
    print(f'Round {n} (In-service DNB): {len(rows)} rows | AIR filled {sum(1 for x in rows if x["rank_ai"])} |',
          dict(collections.Counter(x['course'] for x in rows)), dict(collections.Counter(x.get('round_status', '-') for x in rows)))

if POST:
    if any(not x['rank_ai'] for b in bodies.values() for x in b['rows']):
        raise SystemExit('not posting: rank_ai missing (pass --nbems) — a service-list position must not show as AIR')
    K = json.load(open(os.path.expanduser('~/.goocampus/news_ingest.json')))['key']
    for n, b in bodies.items():
        b = dict(b); b['pdf_b64'] = base64.b64encode(open(R1PDF if n == 1 else R2PDF, 'rb').read()).decode()
        req = urllib.request.Request('https://goocampus-hr-portal-staging.onrender.com/api/pg/results/ingest',
                                     data=json.dumps(b).encode(), headers={'X-News-Key': K, 'Content-Type': 'application/json'})
        print(n, urllib.request.urlopen(req, timeout=600).read().decode()[:300])
