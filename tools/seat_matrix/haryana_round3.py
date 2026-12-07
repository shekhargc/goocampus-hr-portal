"""Haryana (DMER Haryana / UHSR, authority `dmer_hr`) NEET-PG 2026 Round 3 tentative seat matrix → rows for a separate body
"Haryana — Round 3 — State Counselling" (round_no 3, list_type vacancy → superseded=2; the Round 1 / Round 2 bodies are
never touched).

Source: "Tentative seat matrix for round-3 of counselling … as on 04-12-2026 5:30 PM" (6 pages, text layer). Same table as
Rounds 1-2 (College Name | Course Name | 45 category columns | Total), but the 2026 Round-3 print CLIPS long names at the
cell edge ("MAHARISHI MARKANDESHWAR COLLEGE OF MEDI", "Post MBBS DNB - Obstetrics & Gynec"). A printed name is matched to
the maps of tools/results/haryana.py (read with ast, as haryana.py does) exactly, else as a clipped prefix that must fit
exactly ONE map key (≥ 20 characters) — anything else stops the run. Where the clipped course text spills 1-3 letters into
the first category cell ("…Anaesthesiolog" | "y0"), the letters are moved back to the course and the digit kept. Quota / category / section rules are haryana.py's
(Mgmt → Management Quota / MNG, Minority, NRI, State / Private Quota[-Inservice], Post MBBS DNB → DNB Quota; Post-MBBS DNB
and diploma lines → section dnb).
Checks (stop on failure): title (round-3, 04-12-2026), same heading on every page, every table row is either the heading or
a data line (no row skipped), every line's categories add to its Total, every name known. The Round-3 print has NO grand
total row, so the output must re-add to the sum of the printed line Totals.
new_in_round = max(0, Round-3 seats − Round 1 seats) per college + course + quota (Round 1 body from seatmatrix-dump smraw).

    /usr/bin/python3 haryana_round3.py <matrix.pdf> <round1_smraw.json> <cutoffs2025.json> <out.json>
"""
import ast, collections, json, os, re, sys
import fitz
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import load_cuts, build, report

if len(sys.argv) != 5:
    raise SystemExit(__doc__)
PDF, R1, CUTS, OUT = sys.argv[1:5]
HERE = os.path.dirname(os.path.abspath(__file__))
_src = ast.parse(open(os.path.join(HERE, '..', 'results', 'haryana.py')).read())
_lit = {t.id: ast.literal_eval(n.value) for n in _src.body if isinstance(n, ast.Assign)
        for t in n.targets if isinstance(t, ast.Name) and t.id in ('COLLEGES', 'COURSES', 'CAT_TOKENS')}
COLLEGES, COURSES, CAT_TOKENS = _lit['COLLEGES'], _lit['COURSES'], _lit['CAT_TOKENS']
cl = lambda s: re.sub(r'\s+', ' ', (s or '').replace('\n', ' ')).strip()
CLIPPED, SPILL = collections.Counter(), collections.Counter()


def resolve(name, table, kind):
    if name in table:
        return name
    hits = [k for k in table if k.startswith(name)]
    if len(name) >= 20 and len(hits) == 1:
        CLIPPED[f'{kind}: {name!r} → {hits[0]!r}'] += 1
        return hits[0]
    return None


def quota_cat(college, course, cat):        # = haryana.py quota_cat
    if course.startswith('Post MBBS DNB'):
        q = 'DNB Quota'
    elif cat == 'Mgmt':
        return 'Management Quota', 'MNG'
    elif cat == 'Minority':
        return 'Minority Quota', 'Minority'
    elif cat == 'NRI':
        return 'NRI Quota', 'NRI'
    else:
        q = None
    toks = cat.split()
    if any(t not in CAT_TOKENS for t in toks):
        raise SystemExit(f'unknown category column {cat!r}')
    if q is None:
        govt = COLLEGES[college][1] == 'Government Institute'
        q = ('State Quota' if govt else 'Private Quota') + ('-Inservice' if 'IS' in toks else '')
    return q, '-'.join('PH' if t == 'PWD' else t for t in toks)


doc = fitz.open(PDF)
title = cl(doc[0].find_tables().tables[0].extract()[0][0]).lower()
if 'round-3' not in title or '04-12-2026' not in title:
    raise SystemExit(f'not the Round 3 (04-12-2026) matrix: {title[:120]!r}')
head, lines, other = None, [], []
for pno, page in enumerate(doc, 1):
    for t in page.find_tables().tables:
        for r in t.extract():
            r = [cl(x) for x in r]
            m = re.fullmatch(r'([A-Za-z)]{1,3})(\d+)', r[2]) if len(r) > 2 else None
            if m and r[1]:            # a clipped course name's last letters spill into the BCA cell ("…Anaesthesiolog" | "y0")
                SPILL[f'course {r[1]!r} + {m.group(1)!r}'] += 1
                r[1], r[2] = r[1] + m.group(1), m.group(2)
            m = re.fullmatch(r'([A-Za-z]{1,3})((?:MD|MS) - .*|Post MBBS .*)', r[1]) if len(r) > 2 and r[0] else None
            if m and not r[1].startswith(('MD - ', 'MS - ', 'Post MBBS')):   # same for a clipped college name
                SPILL[f'college {r[0]!r} + {m.group(1)!r}'] += 1
                r[0], r[1] = r[0] + m.group(1), m.group(2)
            if r[0] == 'College Name':
                if head and r != head:
                    raise SystemExit(f'p{pno}: heading changed')
                head = r
                continue
            if head and len(r) == len(head) and r[0] and r[1] and all(x.isdigit() for x in r[2:]):
                lines.append(r)
            else:
                other.append((pno, r[:2]))
# only the title + the notes box (page 1, before the heading) may be non-data rows
if [o for o in other if not (o[0] == 1 and (o[1][0].lower().startswith('tentative seat matrix for round-3')
                                             or o[1][0].startswith('1. All colleges')))]:
    raise SystemExit(f'unread table rows: {other[:6]}')
if not head or head[1] != 'Course Name' or head[-1] != 'Total' or len(head) != 48:
    raise SystemExit('table heading not found / changed')
cats = head[2:-1]
rows, unknown = [], collections.Counter()
for r in lines:
    if sum(int(x) for x in r[2:-1]) != int(r[-1]):
        raise SystemExit(f'{r[0]} | {r[1]}: categories do not add to the Total')
    col, crs = resolve(r[0], COLLEGES, 'college'), resolve(r[1], COURSES, 'course')
    if not col:
        unknown['college: ' + r[0]] += 1; continue
    if not crs:
        unknown['course: ' + r[1]] += 1; continue
    for c, n in zip(cats, r[2:-1]):
        if int(n):
            q, cat = quota_cat(col, crs, c)
            rows.append({'college': COLLEGES[col][0], 'course': COURSES[crs], 'quota': q, 'category': cat,
                         'seats': int(n), 'section': 'dnb' if crs.startswith('Post MBBS') else 'mdms',
                         'institute_type': COLLEGES[col][1]})
if unknown:
    raise SystemExit('NOT IN THE MAPS:\n  ' + '\n  '.join(f'{k} x{v}' for k, v in sorted(unknown.items())))
dup = [k for k, v in collections.Counter((r[0], r[1]) for r in lines).items() if v > 1]
if dup:
    raise SystemExit(f'college + course printed twice: {dup}')
checks = {'seats = sum of printed line Totals': (sum(x['seats'] for x in rows), sum(int(r[-1]) for r in lines))}

cuts = load_cuts(CUTS, 'Haryana')
family = lambda q: ('State Quota$',) if q == 'DNB Quota' else (q + '$',)   # = haryana.py
out = build(rows, cuts, 'Haryana', 'HR', family, lambda x: (x['category'],))
_r1 = json.load(open(R1))
r1 = collections.Counter()
for x in (_r1['rows'] if isinstance(_r1, dict) else _r1):
    r1[(x['college_name'], x['course_name'], x['quota'])] += int(x['seats'])
cur = collections.Counter()
for o in out:
    cur[(o['college_name'], o['course_name'], o['quota'])] += o['seats']
left = {k: max(0, v - r1.get(k, 0)) for k, v in cur.items()}     # spread the excess over that key's lines
for o in out:
    k = (o['college_name'], o['course_name'], o['quota'])
    o['new_in_round'] = min(o['seats'], left[k]); left[k] -= o['new_in_round']
json.dump({'rows': out, 'checks': checks}, open(OUT, 'w'), ensure_ascii=False, indent=0)
report(out, checks)
print('letters spilled into the BCA cell, moved back to the course:', dict(SPILL))
print('lines', len(lines), '| clipped names resolved:\n  ' + '\n  '.join(f'{k} x{v}' for k, v in sorted(CLIPPED.items())))
print('by section', {s: sum(r['seats'] for r in out if r['section'] == s) for s in ('mdms', 'dnb')})
print('new_in_round', sum(o['new_in_round'] for o in out),
      sorted({(o['college_name'][:40], o['course_name'], o['quota']) for o in out if o['new_in_round']}))
