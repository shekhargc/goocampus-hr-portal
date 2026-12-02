"""Manipur (DME Manipur, authority `dhs_manipur`) Round 2 State Level Medical PG Counselling 2026-27 allotment
(notification No. DME-5/1/2026-HEALTH, Imphal 2 Dec 2026, 9 pages, TEXT layer) -> rows for POST /api/pg/results/ingest.

Usage: /usr/bin/python3 manipur_r2.py <allotment.pdf> <round2_merit.pdf> <round1_rows.json> <out.json> [--post]
  round2_merit.pdf = "Merit list for Round 2 NEET PG counselling" (30.11.2026, inbox 2063, one PDF, Annexure A..I).
  round1_rows.json = the stored Round 1 rows (staging dump resget=/api/pg/results authority=dhs_manipur round=Round 1).
  --post            ingest on STAGING (X-News-Key from ~/.goocampus/news_ingest.json).

Page 1 = notice; pages 2-9 = one annexure per seat type, title "LIST OF ALLOTTED CANDIDATES (NEWLY ALLOTTED/UPGRADED)
IN ROUND 2 …", columns SI. No. | Candidate Name | Candidate Category | Is PWD? | Allotted Specialty | Allotted Seat Type
(the SAHS management page has no category / PwD columns). The text layer splits words into letter groups
('M D _G EN ERA L_M ED ICIN E'), so words are put into columns by x (from the header words) and rows are anchored on
the seat-type cell; specialty / seat / category are compared on letters only. No rank or roll is printed.

Rank: each row is matched to ONE row of its seat type's Round 2 merit list by candidate NAME compared on letters only
(case / spacing / punctuation ignored) — the name exists only in memory, never printed or written. A match is kept only
when the letters occur exactly once in that list and once in the allotment, and the printed category agrees with the
merit list's category or sub-category. rank = State Merit Rank within that list (ranks restart per list; quota_raw
names the list), rank_ai = NEET-PG AIR from the same line.

round_status: the list holds ONLY newly allotted / upgraded candidates. A row whose AIR holds a seat in our stored
Round 1 rows is 'upgraded' (prev_* = that Round 1 seat); else 'fresh' (unmatched rows: 'fresh' only when no Round 1 row
could be the same doctor is not provable → left blank). Doctors who kept their Round 1 seat (Freeze, or Float not
upgraded) are NOT printed, so no 'retained' rows are made — their Round 1 row stays their latest seat.
Checks (stop on failure): notice text, annexure titles, serials 1..n per seat type with the per-type counts
12+4+7+9+2+3+1+3 = 41, every specialty / seat type known, one row per serial."""
import base64, collections, json, os, re, sys, urllib.request
import fitz

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import manipur as M          # LISTS / LIST_LABEL / INST / SPEC / letters / cat_agrees — same maps as Round 1

EXPECT = {'RIMS_OPEN': 12, 'NON_RIMS_OPEN': 4, 'RIMS_IN_SERVICE': 7, 'JNIMS_DIRECT': 9,
          'JNIMS_INSTITUTIONAL_PREFERENCE': 2, 'JNIMS_IN_SERVICE': 3, 'SAHS_DIRECT': 1, 'SAHS_MGMT': 3}
SEAT_BY_LETTERS = {M.letters(k): k for k in M.LISTS}
SPEC_BY_LETTERS = {M.letters(k): k for k in M.SPEC}
CAT_BY_LETTERS = {M.letters(c): c for c in ('GENERAL', 'OBC', 'SC', 'ST', 'EWS')}
TITLE = 'LIST OF ALLOTTED CANDIDATES (NEWLY ALLOTTED/UPGRADED) IN ROUND 2 OF STATE LEVEL MEDICAL PG COUNSELLING 2026-27'


def read_allotment(path):
    doc = fitz.open(path)
    if doc.page_count != 9:
        raise SystemExit(f'expected 9 pages, got {doc.page_count}')
    p1 = ' '.join(doc[0].get_text().split())
    for need in ('Round 2 of State Level Medical PG Counselling', 'DME-5/1/2026-HEALTH', 'Imphal, the 2nd December 2026',
                 'Newly Allotted/Upgraded'):
        if need not in p1:
            raise SystemExit(f'notice page changed: {need!r} missing')
    rows = []
    for pno in range(1, doc.page_count):
        page = doc[pno]
        if TITLE not in ' '.join(page.get_text().split()):
            raise SystemExit(f'p{pno + 1}: annexure title missing')
        W = page.get_text('words')
        hdr = [w for w in W if w[4] in ('Candidate', 'Name', 'Category', 'Is', 'PWD?', 'Allotted', 'Specialty', 'Seat', 'Type', 'SI.', 'No.')]
        hy = max(w[3] for w in hdr)
        xname = min(w[0] for w in hdr if w[4] == 'Name')                   # serial digits sit left of the name header
        xs = sorted(w[0] for w in hdr if w[4] == 'Allotted')                 # Allotted Specialty, Allotted Seat
        has_cat = any(w[4] == 'PWD?' for w in hdr)
        xcat = min(w[0] for w in hdr if w[4] == 'Category') - 15 if has_cat else None
        xpwd = min(w[0] for w in hdr if w[4] == 'Is') - 8 if has_cat else None
        xspec, xseat = xs[0] - 45, xs[-1] - 10          # xspec used only on the page without category / PwD
        body = [w for w in W if w[1] > hy + 2 and not re.match(r'^(Page|of)$', w[4]) and w[1] < page.rect.height - 40]
        body = [w for w in body if not (w[4].isdigit() and w[0] > 700 and w[1] > page.rect.height - 70)]
        # seat-type words: on each text line, the shortest right-hand run of words whose letters are a seat type
        # (or the start of one that wraps onto the next line). Its column can start left of its header.
        lines = collections.defaultdict(list)
        for w in body:
            if w[0] > xspec - 60:
                lines[round((w[1] + w[3]) / 2)].append(w)
        is_key = lambda s: s in SEAT_BY_LETTERS
        is_pre = lambda s: len(s) >= 4 and any(k.startswith(s) for k in SEAT_BY_LETTERS)
        seat_ids, anchors, buf, ys = set(), [], '', []
        for y in sorted(lines):
            ws = sorted(lines[y], key=lambda w: w[0])
            cut = None
            for i in range(len(ws)):
                s = buf + M.letters(''.join(w[4] for w in ws[i:]))
                if is_key(s) or is_pre(s):
                    cut = i
                    break
            if cut is None:
                if buf:
                    raise SystemExit(f'p{pno + 1}: wrapped seat type not completed at y={y}')
                continue
            seat_ids.update(id(w) for w in ws[cut:])
            buf += M.letters(''.join(w[4] for w in ws[cut:]))
            ys.append(y)
            if is_key(buf):
                anchors.append({'y': sum(ys) / len(ys), 'seat': SEAT_BY_LETTERS[buf], 'w': [], 'span': (min(ys), max(ys))})
                buf, ys = '', []
        if buf:
            raise SystemExit(f'p{pno + 1}: seat type cut off at the end of the page')
        if not anchors:
            raise SystemExit(f'p{pno + 1}: no rows')
        for w in body:
            if id(w) in seat_ids:
                continue
            yc = (w[1] + w[3]) / 2
            dist = lambda a: 0 if a['span'][0] - 1 <= yc <= a['span'][1] + 1 else min(abs(yc - s) for s in a['span'])
            a = min(anchors, key=dist)
            if dist(a) > 6.5:
                raise SystemExit(f'p{pno + 1}: a word is not near any row (y={yc:.0f})')
            a['w'].append(w)
        for a in anchors:
            col = collections.defaultdict(list)
            for w in sorted(a['w'], key=lambda w: ((w[1] + w[3]) / 2 > a['y'] + 3, (w[1] + w[3]) / 2 < a['y'] - 3, w[1], w[0])):
                x = w[0]
                if has_cat and x >= xpwd:      # PwD cell is TRUE/FALSE; the specialty starts right after it
                    c = 'pwd' if w[4] in ('TRUE', 'FALSE') else 'spec'
                elif has_cat and x >= xcat:
                    c = 'cat'
                elif not has_cat and x >= xspec:
                    c = 'spec'
                else:
                    c = 'sl' if re.fullmatch(r'\d{1,3}\.?', w[4]) and x < xname else 'name'
                col[c].append(w)
            sl = ''.join(w[4] for w in col['sl']).rstrip('.')
            spec = SPEC_BY_LETTERS.get(M.letters(''.join(w[4] for w in sorted(col['spec'], key=lambda w: (round(w[1]), w[0])))))
            cat = CAT_BY_LETTERS.get(M.letters(''.join(w[4] for w in col['cat']))) if has_cat else ''
            pwd = ''.join(w[4] for w in col['pwd']) if has_cat else 'FALSE'
            name = ''.join(w[4] for w in sorted(col['name'], key=lambda w: (round(w[1]), w[0])))
            if not sl.isdigit() or not spec or (has_cat and (not cat or pwd not in ('TRUE', 'FALSE'))) or not M.letters(name):
                raise SystemExit(f'p{pno + 1}: row near y={a["y"]} not fully read '
                                 f'(serial={sl!r} spec={bool(spec)} cat={cat!r} pwd={pwd!r})')
            rows.append({'page': pno + 1, 'seat': a['seat'], 'sl': int(sl), 'spec': spec, 'cat': cat,
                         'pwd': pwd == 'TRUE', 'name': name})
    by = collections.defaultdict(list)
    for r in rows:
        by[r['seat']].append(r['sl'])
    for seat, n in EXPECT.items():
        if by.get(seat) != list(range(1, n + 1)):
            raise SystemExit(f'{seat}: serials {by.get(seat)} (expected 1..{n})')
    if set(by) != set(EXPECT):
        raise SystemExit(f'unexpected seat types {sorted(set(by) - set(EXPECT))}')
    return rows


def read_merit(path):
    doc = fitz.open(path)
    by = collections.defaultdict(list)
    for page in doc:
        t0 = ' '.join(page.get_text().split())
        if not t0:
            continue
        m = re.search(r'MERIT LIST OF CANDIDATES APPLYING FOR (.+?) \(ROUND 2\) ANNEXURE-([A-I])\b', t0)
        if not m:
            raise SystemExit('merit page title not understood')
        ann = m.group(2)
        if not any(v[0] == ann and v[1] == m.group(1) for v in M.LISTS.values()):
            raise SystemExit(f'merit annexure {ann}: title {m.group(1)!r} not the Round 1 list name')
        for t in page.find_tables().tables:
            for r in t.extract():
                c = [' '.join((x or '').split()) for x in r]
                if not c or not c[0].isdigit():
                    continue
                if not re.match(r'^2666\d{7}$', c[1]):
                    raise SystemExit(f'{ann}: roll column not understood')
                if len(c) in (8, 10):          # 10 = in-service lists (+ grace marks, total score); AIR is last
                    sub = '' if c[4] in ('N/A', '-', '') else c[4]
                    cat, pwd = c[3] + ('/' + sub if sub else ''), c[5].upper() in ('YES', 'TRUE')
                elif len(c) == 5:
                    cat, pwd = '', False
                else:
                    raise SystemExit(f'{ann}: {len(c)} columns')
                by[ann].append({'rank': int(c[0]), 'air': int(c[-1]), 'name': c[2], 'cat': cat, 'pwd': pwd})
    for ann, recs in by.items():
        if [r['rank'] for r in recs] != list(range(1, len(recs) + 1)):
            raise SystemExit(f'merit {ann}: ranks not 1..n')
    if sorted(by) != list('ABCDEFGHI'):
        raise SystemExit(f'merit lists found: {sorted(by)}')
    return by


def main():
    a = sys.argv[1:]
    post = '--post' in a
    a = [x for x in a if x != '--post']
    if len(a) != 4:
        raise SystemExit(__doc__)
    pdf_path, merit_path, r1_path, out = a
    approved = {c['course'] for c in json.load(open(M.SHEET))['courses']}
    if not set(M.SPEC.values()) <= approved:
        raise SystemExit('course not in specialty sheet')
    rows = read_allotment(pdf_path)
    merit = read_merit(merit_path)
    keys = {ann: collections.Counter(M.letters(r['name']) for r in recs) for ann, recs in merit.items()}
    allot_keys = collections.Counter(M.letters(r['name']) for r in rows)
    r1 = json.load(open(r1_path))
    r1 = (r1.get('data') or r1).get('rows') if isinstance(r1, dict) else r1
    r1_by_air = collections.defaultdict(list)
    for x in r1:
        if x.get('rank_ai'):
            r1_by_air[int(x['rank_ai'])].append(x)
    res, link, used, out_rows = collections.Counter(), collections.Counter(), set(), []
    for i, r in enumerate(rows):
        ann, _, quota, inst = M.LISTS[r['seat']]
        k = M.letters(r['name'])
        hit = None
        if keys[ann][k] > 1 or allot_keys[k] > 1:
            why = 'ambiguous_same_name'
        elif keys[ann][k] == 0:
            why = 'unmatched_in_other_list_only' if any(keys[o][k] for o in keys) else 'unmatched_no_name'
        else:
            hit = next(m for m in merit[ann] if M.letters(m['name']) == k)
            if not M.cat_agrees(r['cat'], hit['cat']):
                why, hit = 'unmatched_category_disagrees', None
            elif (ann, hit['rank']) in used:
                why, hit = 'ambiguous_merit_row_twice', None
            else:
                why = 'matched'
                used.add((ann, hit['rank']))
        res[why] += 1
        cat = r['cat'] or (hit['cat'].split('/')[0] if hit and hit['cat'] else '')
        acat = (cat + ' PwD' if r['pwd'] else cat) if cat else ''
        iraw, istd = M.INST[inst]
        row = {'sno': i + 1, 'rank': hit['rank'] if hit else None, 'rank_ai': hit['air'] if hit else None,
               'quota_raw': f"{r['seat']} (merit list Annexure {ann})", 'quota': quota,
               'institute_raw': iraw, 'institute': istd, 'course_raw': r['spec'], 'course': M.SPEC[r['spec']],
               'section': 'mdms', 'allotted_category': acat, 'allotted_category_raw': '', 'candidate_category': acat,
               'remarks': f"Merit list (Round 2): Annexure {ann} - {M.LIST_LABEL[ann]}; Sl. {r['sl']} of {r['seat']}"
                          + ('' if hit else '; rank not matched'),
               'round_status_raw': 'Newly Allotted/Upgraded'}
        prev = r1_by_air.get(hit['air']) if hit else None
        if hit and prev and len(prev) == 1:
            p = prev[0]
            row.update({'round_status': 'upgraded', 'prev_quota_raw': p.get('quota_raw') or '',
                        'prev_quota': p.get('quota') or '', 'prev_institute_raw': p.get('institute_raw') or '',
                        'prev_course_raw': p.get('course_raw') or '', 'prev_course': p.get('course') or '',
                        'prev_remarks': 'Round 1 seat (same NEET AIR)'})
            link['upgraded (AIR holds a Round 1 seat)'] += 1
            if (p.get('institute_raw'), p.get('course_raw')) == (iraw, r['spec']):
                link['upgraded: same college + course as Round 1 (seat type change)'] += 1
        elif hit:
            row['round_status'] = 'fresh'
            link['fresh (AIR has no Round 1 seat)'] += 1
        else:
            link['status unknown (rank not matched)'] += 1
        out_rows.append(row)
    del rows, merit, keys, allot_keys                    # names leave memory here
    checks = {'rows': len(out_rows), 'match': dict(res), 'link_to_round1': dict(link),
              'by_seat_type': dict(collections.Counter(r['quota_raw'] for r in out_rows)),
              'by_course': dict(collections.Counter(r['course'] for r in out_rows).most_common()),
              'by_category': dict(collections.Counter(r['allotted_category'] or '?' for r in out_rows).most_common()),
              'by_round_status': dict(collections.Counter(r.get('round_status') or '?' for r in out_rows)),
              'rank_ai_filled': sum(1 for r in out_rows if r['rank_ai'])}
    if len(out_rows) != sum(EXPECT.values()):
        raise SystemExit(f'{len(out_rows)} rows')
    pdf = open(pdf_path, 'rb').read()
    pdf_name = 'Manipur-PG-2026-R2-Allotment-2026-12-02.pdf'
    body = {'authority_code': 'dhs_manipur', 'round': 'Round 2', 'round_order': 2, 'status': 'provisional',
            'title': 'Manipur PG Medical Counselling 2026 — Provisional Allotment, Round 2 (newly allotted / upgraded)',
            'published_on': '2026-12-02', 'source_file_name': pdf_name, 'pdf_name': pdf_name,
            'pdf_b64': base64.b64encode(pdf).decode(),
            'notes': ('DME Manipur Round 2 State Level Medical PG Counselling 2026-27, list of allotted candidates (Newly '
                      'Allotted/Upgraded) (notification DME-5/1/2026-HEALTH, Imphal 2.12.2026; candidates download the '
                      'Provisional Allotment letter and Freeze/Float/Reject). No rank or roll printed: each row was matched '
                      'by candidate name to the Round 2 merit list (Annexure A-I, 30.11.2026) of its seat type - rank = '
                      'State Merit Rank WITHIN that list (quota_raw names the list), rank_ai = NEET-PG AIR. round_status: '
                      'upgraded = the AIR held a Round 1 seat (prev_* = that seat), fresh = no Round 1 seat. Doctors who kept '
                      'their Round 1 seat are not printed, so this round has no retained rows. Seat category is not printed: '
                      'category = the candidate category. No names or roll numbers stored.'),
            'rows': out_rows, 'checks': checks}
    json.dump(body, open(out, 'w'), indent=1, ensure_ascii=False)
    print(json.dumps(checks, indent=1, ensure_ascii=False))
    if post:
        key = json.load(open(os.path.expanduser('~/.goocampus/news_ingest.json')))['key']
        req = urllib.request.Request('https://goocampus-hr-portal-staging.onrender.com/api/pg/results/ingest',
                                     data=json.dumps(body).encode(), headers={'X-News-Key': key,
                                                                              'Content-Type': 'application/json'})
        print(urllib.request.urlopen(req, timeout=600).read().decode()[:600])


if __name__ == '__main__':
    main()
