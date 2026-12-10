"""Madhya Pradesh (DME MP) NEET-PG Round 2+ allotment (provisional / final) → body for POST /api/pg/results/ingest.

    madhya_pradesh_r2.py <allotment.pdf> <opening_closing.pdf> <out.json> [--prev <Round 1 rows.json>] [--round 2]
                         [--status provisional|final] [--published 2026-12-10]

The Round 2 allotment list has 26 columns, one line per candidate:
  S.NO, roll no, name, state common merit rank, NEET PG AI rank, score, final score, candidate type, in-service
  eligible, DNB eligible, MBBS passed from MP, eligible category,
  FIRST ROUND seat   (course, institute type, institute, subject, subject type, category/class — or NOT ALLOTTED / blank)
  SECOND ROUND seat  (same six columns — or NOT ALLOTTED),
  STATUS (FRESH ALLOTTED / UPGRADED FROM FIRST ROUND / NOT UPGRADED / NOT ALLOTTED), NEED TO REPORT AT ALLOTTED COLLEGE.
  'FRESH ALLOTTED' → round_status fresh, 'UPGRADED FROM FIRST ROUND' → upgraded, 'NOT UPGRADED' → retained (the Round 2
  seat columns repeat the Round 1 seat, category printed). NOT ALLOTTED lines are counted and skipped.
  The Round 1 seat of upgraded / retained lines goes in prev_* (a Round 1 DNB seat → prev_remarks only).
Roll numbers and names are never kept. Cells wrap mid-word ('OTORHINOLARYNGOLOG Y (ENT)', 'NON INST/' for 'NON_INST/');
every text value is put back on one spelling (whitespace-insensitive; Round 1 spellings from --prev win).
Opening/closing PDF (16 columns, + NEED TO REPORT) lists only the seats taken in this round (fresh + upgraded): every
institute × course × subject × allotted category × MBBS-from-MP group must equal the lines read (count, opening/closing
AI rank and state rank, institute type, subject type) — else the run stops.
`rank` = State Common Merit Rank, `rank_ai` = NEET PG All-India rank. Quota / category / course spellings as
madhya_pradesh.py (2025 MP cut-off spellings). Run with /usr/bin/python3 (PyMuPDF)."""
import json, os, re, sys, collections
import fitz

ARGS = sys.argv[1:]
ALLOT, OC, OUT = ARGS[:3]
opt = {ARGS[i]: ARGS[i + 1] for i in range(3, len(ARGS) - 1, 2)}
ROUND = int(opt.get('--round', 2))
STATUS = opt.get('--status', 'provisional')
SHEET = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'pg_admin', 'data', 'specialty_sheet.json')

HEAD = ['S. NO', 'NEET PG 2026 ROLL NUMBER', 'CANDIDATE NAME', 'STATE COMMON MERIT RANK', 'NEET PG 2026 AI RANK',
        'NEET PG 2026 SCORE (OUT OF 720)', 'FINAL SCORE (WEIGHTAGE MARKS + NEET PG', 'CANDIDATE TYPE',
        'ELIGIBLE FOR INSERVICE (30% Quota) SEATS', 'ELIGIBLE FOR DNB SEATS', 'MBBS PASSED FROM MP',
        'ELIGIBLE CATEGORY'] + ['ALLOTTED COURSE', 'ALLOTTED INSTITUTE TYPE', 'ALLOTTED INSTITUTE NAME',
                                'ALLOTTED SUBJECT', 'ALLOTTED SUBJECT TYPE', 'ALLOTTED CATEGORY/CLASS'] * 2 + [
        'STATUS', 'NEED TO REPORT AT ALLOTTED COLLEGE']
OC_HEAD = ['INSTITUTE CODE', 'INSTITUTE NAME', 'INSTITUTE TYPE', 'COURSE', 'SUBJECT', 'SUBJECT TYPE',
           'OPENING NEET PG AI RANK', 'CLOSING NEET PG AI RANK', 'OPENING STATE COMMON MERIT RANK',
           'CLOSING STATE COMMON MERIT RANK', 'OPENING NEET PG SCORE', 'CLOSING NEET PG SCORE', 'ALLOTTED_CATEGORY',
           'ALLOTTED COUNT', 'MBBS PASSED FROM MP STATE', 'NEED TO REPORT AT ALLOTTED COLLEGE']
STATUS_MAP = {'FRESH ALLOTTED': ('fresh', 'YES'), 'UPGRADED FROM FIRST ROUND': ('upgraded', 'YES'),
              'NOT UPGRADED': ('retained', 'NO')}

ACAT = {}
for c in ('UR', 'OBC', 'SC', 'ST', 'EWS'):
    for h in ('X', 'PH'):
        ACAT[f'INST/{c}/{h}/OP'] = ('INST', f'{c}/{h}/OP')
        ACAT[f'NON_INST/{c}/{h}/OP'] = ('NON_INST', f'{c}/{h}/OP')
        ACAT[f'IN_{c}/{h}/OP'] = ('IN', f'IN_{c}/{h}/OP')
ACAT['INST/UR/NRI/OP'] = ('NRI', 'UR/NRI/OP')
QUOTA = {('Govt', 'INST'): 'Institutional Quota', ('Govt', 'IN'): 'Government Quota-Inservice',
         ('Private', 'INST'): 'Institutional Quota', ('Private', 'NON_INST'): 'Private Quota',
         ('Private', 'IN'): 'Private Quota-Inservice', ('Private', 'NRI'): 'NRI Quota'}
QUOTA_RAW = {'INST': 'INST', 'NON_INST': 'NON_INST', 'IN': 'IN_', 'NRI': 'INST NRI'}
COURSE_CODE = {'MD': 'MD', 'MS': 'MS', 'POSTDIP': 'POST MBBS PG DIP', 'POST MBBS PG DIP': 'POST MBBS PG DIP',
               'POSTDNB': 'POST MBBS DNB', 'POST MBBS DNB': 'POST MBBS DNB'}
COURSES = {
    ('MD', 'ANAESTHESIOLOGY'): 'MD - Anaesthesiology', ('MD', 'BIOCHEMISTRY'): 'MD - Biochemistry',
    ('MD', 'COMMUNITY MEDICINE'): 'MD - Social & Preventive Medicine / Community Medicine',
    ('MD', 'DERMATOLOGY VENEREOLOGY AND LEPROSY'): 'MD - Dermatology',
    ('MD', 'EMERGENCY MEDICINE'): 'MD - Emergency Medicine',
    ('MD', 'FORENSIC MEDICINE AND TOXICOLOGY'): 'MD - Forensic Medicine',
    ('MD', 'GENERAL MEDICINE'): 'MD - General Medicine',
    ('MD', 'IMMUNO HAEMATOLOGY AND BLOOD TRANSFUSION'): 'MD - Transfusion Medicine / Immuno-Haematology and Blood Transfusion',
    ('MD', 'MICROBIOLOGY'): 'MD - Microbiology', ('MD', 'PAEDIATRICS'): 'MD - Paediatrics',
    ('MD', 'PATHOLOGY'): 'MD - Pathology', ('MD', 'PHARMACOLOGY'): 'MD - Pharmacology',
    ('MD', 'PHYSIOLOGY'): 'MD - Physiology', ('MD', 'PSYCHIATRY'): 'MD - Psychiatry',
    ('MD', 'RADIATION ONCOLOGY'): 'MD - Radiotherapy / Radiation Oncology',
    ('MD', 'RADIODIAGNOSIS'): 'MD - Radio-Diagnosis', ('MD', 'RESPIRATORY MEDICINE'): 'MD - Respiratory Medicine',
    ('MD', 'NUCLEAR MEDICINE'): 'MD - Nuclear Medicine',
    ('MD', 'ANATOMY'): 'MD/MS - Anatomy', ('MS', 'ANATOMY'): 'MD/MS - Anatomy',
    ('MS', 'GENERAL SURGERY'): 'MS - General Surgery',
    ('MS', 'OBSTETRICS AND GYNAECOLOGY'): 'MS - Obstetrics and Gynaecology',
    ('MS', 'OPHTHALMOLOGY'): 'MS - Ophthalmology', ('MS', 'ORTHOPAEDICS'): 'MS - Orthopaedics',
    ('MS', 'OTORHINOLARYNGOLOGY (ENT)'): 'MS - ENT (Otorhinolaryngology)',
    ('POST MBBS PG DIP', 'Paediatrics'): 'Diploma in Child Health / Paediatrics',
    ('POST MBBS PG DIP', 'OBGY'): 'Diploma in Obstetrics and Gynaecology',
    ('POST MBBS PG DIP', 'Anesthesiology'): 'Diploma in Anaesthesiology',
    ('POST MBBS PG DIP', 'Opthalmology'): 'Diploma in Ophthalmology',
    ('POST MBBS PG DIP', 'Family Medicine'): 'Diploma in Family Medicine',
    ('POST MBBS PG DIP', 'ENT'): 'Diploma in ENT',
    ('POST MBBS DNB', 'Paediatrics'): 'DNB - Paediatrics (Post-MBBS)',
    ('POST MBBS DNB', 'General Medicine'): 'DNB - General Medicine (Post-MBBS)'}
SECTION = {'MD': 'mdms', 'MS': 'mdms', 'POST MBBS PG DIP': 'diploma', 'POST MBBS DNB': 'dnb'}

clean = lambda s: re.sub(r'\s+', ' ', (s or '').replace('\n', ' ')).strip()
nz = lambda s: re.sub(r'[\s_]+', '', s or '')       # case kept: 'PAEDIATRICS' (MD) ≠ 'Paediatrics' (diploma)


def num(s, what):
    if not re.fullmatch(r'\d+', s):
        raise SystemExit(f'{what} is not a number: {s!r}')
    return int(s)


def tables(pdf, head, width):
    out, title = [], ''
    for pg in fitz.open(pdf):
        for t in pg.find_tables().tables:
            for r in t.extract():
                if len(r) != width:
                    raise SystemExit(f'{os.path.basename(pdf)} p{pg.number + 1}: a table line has {len(r)} columns')
                r = [clean(x) for x in r]
                if r[0] == head[0]:
                    if r != head:
                        raise SystemExit(f'{os.path.basename(pdf)} p{pg.number + 1}: column headings changed: {r}')
                elif r[0].isdigit():
                    out.append(r)
                elif not title and 'Allotment' in r[0]:
                    title = r[0]
    return out, title


lines, TITLE = tables(ALLOT, HEAD, 26)
for r in lines:
    r[1] = r[2] = ''                       # roll number + name: never kept
sn = sorted(int(r[0]) for r in lines)
if sn != list(range(1, len(sn) + 1)):
    raise SystemExit(f'serial numbers are not 1..{len(sn)} — lines missing or read twice')
oc_lines, OC_TITLE = tables(OC, OC_HEAD, 16)

# ── one spelling per value (cells wrap mid-word) ──
canon = {}
prev_rows = json.load(open(opt['--prev']))['rows'] if '--prev' in opt else []
for p in prev_rows:                                     # Round 1 spellings (already in the name memory) win
    if p.get('institute_raw'):
        canon.setdefault(nz(p['institute_raw']), p['institute_raw'])
seen = collections.defaultdict(collections.Counter)
for r in lines:
    for i in (14, 15, 20, 21):
        seen[nz(r[i])][r[i]] += 1
for r in oc_lines:
    for i in (1, 4):
        seen[nz(r[i])][r[i]] += 1
for k, c in seen.items():
    if k not in canon:
        # prefer a spelling with no break inside a word: the fewest spaces among the most common
        canon[k] = sorted(c.items(), key=lambda kv: (-kv[1], kv[0].count(' ')))[0][0]
for s in COURSES:                                       # known subject spellings
    canon.setdefault(nz(s[1]), s[1])
respelled = collections.Counter()


def fix(v):
    c = canon.get(nz(v), v)
    if c != v:
        respelled[v] += 1
    return c


def fix_acat(v):
    v = re.sub(r'^NON[ _]INST/', 'NON_INST/', v)
    return re.sub(r'^IN[ _](UR|OBC|SC|ST|EWS)/', r'IN_\1/', v)


approved = {c['course'] for c in json.load(open(SHEET))['courses']}
unknown = collections.Counter()


def seat(course, itype, inst, subj, stype, acat, sno):
    """The six seat columns → seat dict (None for NOT ALLOTTED / blank)."""
    if course in ('', 'NOT ALLOTTED'):
        if {itype, inst, subj, stype, acat} - {'', 'NOT ALLOTTED'}:
            raise SystemExit(f'S.NO {sno}: no course but seat columns filled')
        return None
    code = COURSE_CODE.get(course)
    inst, subj, acat = fix(inst), fix(subj), fix_acat(acat)
    if code is None:
        unknown['course code: ' + course] += 1; return None
    if acat not in ACAT:
        unknown['category: ' + acat] += 1; return None
    pre, cat = ACAT[acat]
    if (itype, pre) not in QUOTA:
        unknown[f'quota: {itype} + {pre}'] += 1; return None
    if (code, subj) not in COURSES:
        unknown[f'course: {code} / {subj}'] += 1; return None
    std, section = COURSES[(code, subj)], SECTION[code]
    if section != 'dnb' and std not in approved:
        raise SystemExit(f'{std!r} is not in specialty_sheet.json')
    if section == 'mdms' and not (std.startswith(code + ' - ') or std.startswith('MD/MS - ')):
        raise SystemExit(f'S.NO {sno}: {code} {subj} mapped to {std}')
    if not inst:
        raise SystemExit(f'S.NO {sno}: no institute')
    return {'quota_raw': f'{QUOTA_RAW[pre]} ({itype})', 'quota': QUOTA[(itype, pre)], 'institute_raw': inst,
            'course_raw': f'{code} {subj}', 'course': std, 'section': section, 'allotted_category': cat,
            'allotted_category_raw': acat, '_k': (nz(inst), code, nz(subj), acat), '_type': (itype, stype)}


rows, not_allotted, link = [], 0, collections.Counter()
for r in lines:
    sno, _, _, smr, air, score, final, ctype, _, _, mp, ecat = r[:12]
    st, rep = r[24], r[25]
    smr, air = num(smr, f'S.NO {sno} state rank'), num(air, f'S.NO {sno} AI rank')
    s1, s2 = seat(*r[12:18], sno), seat(*r[18:24], sno)
    if st == 'NOT ALLOTTED':
        if s2 or rep != 'NO':
            raise SystemExit(f'S.NO {sno}: NOT ALLOTTED but a Round {ROUND} seat / report flag')
        not_allotted += 1
        continue
    if st not in STATUS_MAP:
        unknown['status: ' + st] += 1; continue
    rs, want_rep = STATUS_MAP[st]
    if rep != want_rep:
        raise SystemExit(f'S.NO {sno}: status {st} with need-to-report {rep}')
    if not s2:
        if not unknown:
            raise SystemExit(f'S.NO {sno}: {st} but no Round {ROUND} seat')
        continue
    if rs == 'fresh' and s1:
        raise SystemExit(f'S.NO {sno}: fresh allotment but a Round 1 seat printed')
    if rs in ('upgraded', 'retained') and not s1 and not unknown:
        raise SystemExit(f'S.NO {sno}: {st} but no Round 1 seat printed')
    same = s1 and {k: v for k, v in s1.items()} == {k: v for k, v in s2.items()}
    if rs == 'retained' and not same:
        raise SystemExit(f'S.NO {sno}: NOT UPGRADED but the Round {ROUND} seat differs from the Round 1 seat')
    if rs == 'upgraded' and same:
        raise SystemExit(f'S.NO {sno}: UPGRADED but the same seat as Round 1')
    row = {'sno': int(sno), 'rank': smr, 'rank_ai': air, **{k: v for k, v in s2.items() if not k.startswith('_')},
           'candidate_category': re.sub(r'/[MF]$', '', ecat),
           'remarks': f'{ctype}; need to report at allotted college: {rep}',
           'round_status': rs, 'round_status_raw': st,
           '_k': s2['_k'] + (mp,), '_type': s2['_type']}
    if s1:
        if s1['section'] == 'dnb' and s2['section'] != 'dnb':
            row['prev_remarks'] = f'Round 1 seat: {s1["course_raw"]} (post-MBBS DNB) at {s1["institute_raw"]}'
            link['prev seat DNB → remarks only'] += 1
        else:
            row.update({'prev_quota_raw': s1['quota_raw'], 'prev_quota': s1['quota'],
                        'prev_institute_raw': s1['institute_raw'], 'prev_course_raw': s1['course_raw'],
                        'prev_course': s1['course'], 'prev_remarks': 'Round 1 seat'})
    rows.append(row)
if unknown:
    raise SystemExit(f'unknown values (add them to the maps): {dict(unknown)}')
if len(rows) + not_allotted != len(lines):
    raise SystemExit('allotted + not allotted ≠ lines')

# ── Round 1 seats printed here vs the loaded Round 1 (same AIR, same seat) ──
if prev_rows:
    p1 = collections.defaultdict(list)
    for p in prev_rows:
        p1[p.get('rank_ai')].append(p)
    for x in rows:
        if x['round_status'] == 'fresh':
            link['fresh: AIR held a loaded Round 1 seat' if x['rank_ai'] in p1 else 'fresh'] += 1
            continue
        ps = p1.get(x['rank_ai'], [])
        pi = x.get('prev_institute_raw') or ''
        ok = any(nz(p['institute_raw']) == nz(pi) and nz(p['course_raw']) == nz(x.get('prev_course_raw'))
                 for p in ps) if pi else bool(ps)
        link[f'{x["round_status"]}: Round 1 seat ' + ('= loaded Round 1' if ok else 'NOT FOUND in loaded Round 1')] += 1

# ── cross-check against the official opening / closing list (seats taken in this round only) ──
got = collections.defaultdict(list)
for x in rows:
    if x['round_status'] != 'retained':
        got[x['_k']].append(x)
oc, mism = {}, []
for r in oc_lines:
    code, inst, itype, course, subj, stype, oai, cai, osr, csr, _, _, acat, n, mp, rep = r
    if rep != 'YES':
        raise SystemExit(f'opening/closing line with need-to-report {rep}')
    k = (nz(inst), COURSE_CODE.get(course, course), nz(subj), fix_acat(acat), mp)
    if k in oc:
        raise SystemExit(f'opening/closing repeats {k}')
    oc[k] = (num(n, 'ALLOTTED COUNT'), num(oai, 'opening AI'), num(cai, 'closing AI'), num(osr, 'opening state'),
             num(csr, 'closing state'), itype, stype)
for k in set(oc) | set(got):
    g = got.get(k, [])
    mine = (len(g), min((x['rank_ai'] for x in g), default=None), max((x['rank_ai'] for x in g), default=None),
            min((x['rank'] for x in g), default=None), max((x['rank'] for x in g), default=None),
            g[0]['_type'][0] if g else None, g[0]['_type'][1] if g else None)
    if oc.get(k) != mine:
        mism.append({'group': ' | '.join(k), 'official': oc.get(k), 'parsed': mine})
oc_total = sum(v[0] for v in oc.values())
taken = sum(len(v) for v in got.values())
if mism or oc_total != taken:
    raise SystemExit(f'opening/closing check failed (official total {oc_total}, parsed {taken}): {mism[:20]}')
for x in rows:
    del x['_k'], x['_type']

rows.sort(key=lambda x: x['sno'])
C = lambda f: dict(collections.Counter(x.get(f) for x in rows).most_common())
checks = {'lines': len(lines), 'sno_1_to_n': True, 'held': len(rows), 'not_allotted': not_allotted,
          'by_round_status': C('round_status'), 'by_section': C('section'), 'by_quota': C('quota'),
          'by_allotted_category': C('allotted_category'), 'by_quota_raw': C('quota_raw'), 'by_course': C('course'),
          'link_to_round1': dict(link), 'respelled': dict(respelled),
          'opening_closing': {'groups': len(oc), 'groups_matched': len(oc) - len(mism),
                              'allotted_count_total': oc_total, 'taken_this_round': taken, 'mismatches': mism},
          'colleges': len({x['institute_raw'] for x in rows}),
          'state_rank': [min(x['rank'] for x in rows), max(x['rank'] for x in rows)],
          'ai_rank': [min(x['rank_ai'] for x in rows), max(x['rank_ai'] for x in rows)]}
pdate = re.search(r'Date:-\s*(\d\d)\.(\d\d)\.(\d{4})', TITLE)
out = {'authority_code': 'dme_mp', 'round': f'Round {ROUND}', 'round_order': ROUND, 'status': STATUS,
       'title': re.sub(r'\s*\(Date:-.*?\)\s*$', '', TITLE) or f'MP NEET PG 2026 Round {ROUND} allotment',
       'published_on': opt.get('--published') or (f'{pdate.group(3)}-{pdate.group(2)}-{pdate.group(1)}' if pdate else None),
       'source_file_name': os.path.basename(ALLOT),
       'notes': f'DME MP Round {ROUND} allotment (tools/results/madhya_pradesh_r2.py). One line per candidate; NOT ALLOTTED '
                f'lines skipped. round_status from STATUS: FRESH ALLOTTED = fresh, UPGRADED FROM FIRST ROUND = upgraded, '
                f'NOT UPGRADED = retained (keeps the Round 1 seat, no reporting). prev_* = the printed Round 1 seat. '
                f'rank = State Common Merit Rank, rank_ai = NEET PG AI rank. Every opening/closing group of the official '
                f'Opening Closing PDF matches (fresh + upgraded only). remarks = candidate type + need-to-report flag.',
       'rows': rows, 'checks': checks}
json.dump(out, open(OUT, 'w'), ensure_ascii=False)
for k in ('lines', 'held', 'not_allotted', 'by_round_status', 'by_section', 'by_quota', 'by_allotted_category',
          'link_to_round1', 'respelled', 'colleges', 'state_rank', 'ai_rank'):
    print(k, checks[k])
print(f'opening/closing: {len(oc)} groups all match, ALLOTTED COUNT total {oc_total} = fresh + upgraded {taken}')
print(out['status'], out['published_on'], out['title'])
