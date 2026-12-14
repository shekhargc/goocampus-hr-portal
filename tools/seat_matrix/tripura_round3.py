"""Tripura PG Medical 2026 Round 3 seat matrix (DME Tripura / TRMCC "SEAT MATRIX OF ROUND-3 OF TRIPURA POSTGRADUATE
MEDICAL COUNSELLING 2026 FOR THE ACADEMIC SESSION 2026-2027, DATE- 13-12-2026", 3 pages, text layer, inbox 2559, news 710)
→ rows for a SEPARATE body "Tripura — Round 3 — State Counselling" (authority `dme_tripura`, round_no 3, list_type
'vacancy'). The Round 1 ("Tripura — State Counselling") and Round 2 bodies are never touched.

Same layout as Round 2 (tripura_round2.py): Sl No / Subject / UR / EWS / ST / SC / OBC-NCL / Total Seat, a Total line
under each table — but FIVE institution tables again (AGMC, TMC, IGM Hospital NBEMS diplomas, Modern Psychiatric
Hospital DNB, and LGBRIMH Tezpur DNB Psychiatry, which Round 2 did not print). COLLEGES / COURSES / CATS are read (ast)
from tripura.py and the two Round 2 subject maps (PROPOSED_COURSES: "Darmatoloty (MD)" → MD - Dermatology, Physical
Medicine & Rehabilitation) from tripura_round2.py, as loaded in the Round 2 body. Lines printed 0 are counted, not
stored. AGMC Dermatology's SC cell '1- WESM' = 1 SC seat (as Round 1 / 2).

new_in_round = max(0, Round 3 − the larger of the Round 1 / Round 2 seats of the same college + course), put on the
categories that went up. The stored-body dumps (staging seatmatrix-dump) leave out DNB rows, so DNB lines (hidden from
doctors) are given new_in_round 0.
Checks (stop on failure): sha256, title, headings, Sl No 1…n per table, every row's categories = its Total, every table
column = its Total line, the five tables = 46 (news 710).
Run with /usr/bin/python3 (PyMuPDF):
  tripura_round3.py <round3.pdf> <round1_rows.json> <round2_rows.json> <cutoffs2025.json> <out.json>"""
import ast, collections, hashlib, json, os, re, sys
import fitz
sys.path.insert(0, os.path.dirname(__file__))
from common import clean, load_cuts, build, report

ARGS = [a for a in sys.argv[1:] if not a.startswith('--')]
if len(ARGS) != 5:
    raise SystemExit(__doc__)
PDF, R1, R2, CUTS, OUT = ARGS
SHA = 'c033f5fc73819db5de5d8b9d64ea7e9a808e686525dde202400dc4b030a88b67'
GRAND = 46
nows = lambda s: re.sub(r'\s+', '', s or '').upper()
HERE = os.path.dirname(__file__)


def _lits(fn, names):
    out = {}
    for n in ast.parse(open(os.path.join(HERE, fn)).read()).body:
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and n.targets[0].id in names:
            out[n.targets[0].id] = ast.literal_eval(n.value)
    return out


_l = _lits('tripura.py', ('COLLEGES', 'COURSES', 'CATS'))
COLLEGES, COURSES, CATS = _l['COLLEGES'], dict(_l['COURSES']), _l['CATS']    # CATS = UR EWS ST SC OBC
COURSES.update(_lits('tripura_round2.py', ('PROPOSED_COURSES',))['PROPOSED_COURSES'])
NOTES = {'1-WESM': 1}
HEAD = ['SlNo', 'Subject', 'UR', 'EWS', 'ST', 'SC', 'OBC-NCL', 'TotalSeat']
TITLE = ('SEAT MATRIX OF ROUND-3 OF TRIPURA POSTGRADUATE MEDICAL COUNSELLING 2026 '
         'FOR THE ACADEMIC SESSION 2026-2027, DATE- 13-12-2026')
NAMES = {nows(k): k for k in COLLEGES}
SUBJ = {nows(k): v for k, v in COURSES.items()}


def num(s):
    s = nows(s)
    if s in NOTES:
        return NOTES[s]
    if not s.isdigit():
        raise SystemExit(f'unexpected cell {s!r}')
    return int(s)


if hashlib.sha256(open(PDF, 'rb').read()).hexdigest() != SHA:
    raise SystemExit('PDF changed (sha256) — re-check the file and update SHA / GRAND')
doc = fitz.open(PDF)
if len(doc) != 3:
    raise SystemExit(f'{len(doc)} pages, expected 3')
if TITLE not in clean(doc[0].get_text()):
    raise SystemExit('title changed')

lines, unknown, college = [], set(), None
for page in doc:
    for t in page.find_tables().tables:
        for r in t.extract():
            r = [clean(c) for c in r]
            ne = [c for c in r if c]
            if not ne:
                continue
            if len(ne) == 1 and nows(ne[0]) in NAMES:
                college = NAMES[nows(ne[0])]
                lines.append(('college', college))
            elif [nows(c) for c in r] == [nows(h) for h in HEAD]:
                lines.append(('head', college))
            elif r[0] == '' and nows(r[1]) == 'TOTAL':
                lines.append(('total', college, r[2:]))
            elif r[0].isdigit():
                if nows(r[1]) not in SUBJ:
                    unknown.add(r[1])
                lines.append(('line', college, r))
            else:
                raise SystemExit(f'p{page.number + 1}: line not understood: {r}')
if unknown:
    raise SystemExit(f'UNKNOWN subjects (add a mapping first): {sorted(unknown)}')

rows, checks, zero_lines, part, sl, state, tables = [], {}, [], None, 0, None, []
for ln in lines:
    kind, college = ln[0], ln[1]
    if kind == 'college':
        if college in tables or state not in (None, 'done'):
            raise SystemExit(f'{college}: printed twice, or the table before it has no Total line')
        tables.append(college)
        part, sl, state = [0] * 6, 0, 'college'
        continue
    if kind == 'head':
        if state != 'college':
            raise SystemExit(f'{college}: heading not after the institution name')
        state = 'head'
        continue
    if state != 'head' or college is None:
        raise SystemExit(f'{kind} line outside a table: {ln}')
    if kind == 'total':
        vals = [num(v) for v in ln[2]]
        if len(vals) != 6:
            raise SystemExit(f'{college}: total line {ln[2]}')
        for h, g, v in zip(HEAD[2:], part, vals):
            checks[f'{COLLEGES[college][0][:32]} | {h}'] = (g, v)
        state = 'done'
        continue
    r = ln[2]
    sl += 1
    if r[0] != str(sl):
        raise SystemExit(f'{college}: Sl No {r[0]!r}, expected {sl}')
    course, section = SUBJ[nows(r[1])]
    vals = [num(v) for v in r[2:8]]
    if sum(vals[:5]) != vals[5]:
        raise SystemExit(f'{college} / {r[1]}: categories {vals[:5]} add to {sum(vals[:5])}, Total {vals[5]}')
    part = [a + b for a, b in zip(part, vals)]
    name, quota = COLLEGES[college]
    if vals[5] == 0:
        zero_lines.append((name, course))
    for c, n in zip(CATS, vals[:5]):
        if n:
            rows.append({'college': name, 'course': course, 'quota': quota, 'seats': n, 'section': section,
                         'category': c, 'institute_type': 'Government Institute' if quota == 'State Quota' else None})
if state != 'done':
    raise SystemExit('last table has no Total line')
if len(tables) != 5 or set(tables) != set(COLLEGES):
    raise SystemExit(f'institution tables read: {tables}')
checks['MATRIX (five tables, news 710: 46)'] = (sum(x['seats'] for x in rows), GRAND)
for x in rows:
    if x['institute_type'] is None:
        del x['institute_type']        # TMC: 2025 cut-off type (Private Institute) via common.build


def load(fp):
    d = json.load(open(fp))
    d = d['rows'] if isinstance(d, dict) else d
    cc, line = collections.Counter(), collections.Counter()
    for x in d:
        cc[(x['college_name'], x['course_name'])] += int(x['seats'])
        line[(x['college_name'], x['course_name'], x['quota'], x['category'])] += int(x['seats'])
    return cc, line


r1_cc, r1_line = load(R1)
r2_cc, r2_line = load(R2)
base_cc = {k: max(r1_cc.get(k, 0), r2_cc.get(k, 0)) for k in set(r1_cc) | set(r2_cc)}
base_line = {k: max(r1_line.get(k, 0), r2_line.get(k, 0)) for k in set(r1_line) | set(r2_line)}
r3_cc = collections.Counter()
for x in rows:
    r3_cc[(x['college'], x['course'])] += x['seats']
for cc, n3 in r3_cc.items():
    new = 0 if any(x['section'] == 'dnb' for x in rows if (x['college'], x['course']) == cc) else max(0, n3 - base_cc.get(cc, 0))
    for x in sorted((x for x in rows if (x['college'], x['course']) == cc), key=lambda x: CATS.index(x['category'])):
        take = min(new, max(0, x['seats'] - base_line.get((x['college'], x['course'], x['quota'], x['category']), 0)))
        x['new_in_round'], new = take, new - take
    if new:
        raise SystemExit(f'{cc}: {new} new seat(s) could not be placed on a category above Round 1 / 2')

cuts = load_cuts(CUTS, 'Tripura')
cat = lambda x: ('OBC-NCL', 'OBC') if x['category'] == 'OBC' else (x['category'],)     # = tripura.py
out = build(rows, cuts, 'Tripura', 'TR', lambda q: (q,), cat)
for o, x in zip(out, rows):
    o['new_in_round'] = x['new_in_round']
cmp = {'round1_seats_non_dnb': sum(r1_cc.values()), 'round2_seats_non_dnb': sum(r2_cc.values()),
       'round3_seats': sum(r3_cc.values()),
       'cc_above_round1_2': sorted([c, co, r1_cc.get((c, co), 0), r2_cc.get((c, co), 0), n] for (c, co), n in r3_cc.items()
                                   if n > base_cc.get((c, co), 0)),
       'printed_zero': zero_lines, 'new_in_round': sum(x['new_in_round'] for x in rows)}
json.dump({'rows': out, 'checks': checks, 'round_comparison': cmp}, open(OUT, 'w'), ensure_ascii=False, indent=0)
report(out, checks)
print('by section', {s: sum(r['seats'] for r in out if r['section'] == s) for s in ('mdms', 'diploma', 'dnb')})
print('by college', dict(collections.Counter({c: sum(r['seats'] for r in out if r['college_name'] == c) for c in {r['college_name'] for r in out}})))
print('lines printed 0 (not stored):', len(zero_lines))
print('new_in_round', cmp['new_in_round'], '| above Round 1/2 (college, course, R1, R2, R3):')
for c, co, a, b, n in cmp['cc_above_round1_2']:
    print(f'   {c[:40]:40} | {co:45} | {a} / {b} → {n}')
