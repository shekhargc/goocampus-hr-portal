"""Uttarakhand (HNBUMU, authority `hnbumu`) NEET-PG 2026 Round-III (Tentative) seat matrices → the Round 3 VACANT seats as
their own body "Uttarakhand — Round 3 — State Counselling" (round_no 3, list_type vacancy → superseded=2), like the Round 2
body. The Round 1 ("Uttarakhand — State Counselling") and Round 2 bodies are never touched.

Same three files and layout as Round II (PDFs made 06.12.2026, no printed date):
  * "SEAT MATRIX FOR ALL INDIA- OPEN QUOTA SEATS – Round-III (Tentative)" — Himalayan (Revised) 67, SGRR 94, GBCM 13 = 174
  * "SEAT MATRIX FOR STATE QUOTA SEATS Round-III (Tentative)" — 1 page, ONLY Government Medical College, Haldwani
    (roster S.No 1-41; the other government colleges are not printed in Round III)
  * "SEAT MATRIX FOR NRI- QUOTA SEATS _Round-III (Tentative)" — SGRR 16, GBCM 3 = 19
Parsing, name maps, quota / category labels and every check (printed per-college totals, status split = No. of Seats, roster
S.No 1..n, unknown subject → stop) are uttarakhand.py's: this script checks the Round-III titles, runs uttarakhand.py on the
three files (its "ROUND 2 VACANT" output = the Vacant seats of whatever round the files are), and keeps the Vacant rows.
new_in_round = seats of the Round-III full matrix (Filled + Vacant) above the Round 1 body for the same college + course +
quota, placed on that key's vacant lines (round1_smraw.json = seatmatrix-dump smraw=Uttarakhand — State Counselling).

    /usr/bin/python3 uttarakhand_round3.py <aiq.pdf> <state.pdf> <nri.pdf> <round1_smraw.json> <cutoffs2025.json> <out_r3.json>
"""
import collections, json, os, re, subprocess, sys
import fitz

if len(sys.argv) != 7:
    raise SystemExit(__doc__)
AIQ, STATE, NRI, R1, CUTS, OUT = sys.argv[1:7]
HERE = os.path.dirname(os.path.abspath(__file__))
for pdf, want in ((AIQ, 'SEAT MATRIX FOR ALL INDIA- OPEN QUOTA SEATS'), (STATE, 'SEAT MATRIX FOR STATE QUOTA SEATS'),
                  (NRI, 'SEAT MATRIX FOR NRI- QUOTA SEATS')):
    head = re.sub(r'\s+', ' ', fitz.open(pdf)[0].get_text()[:400])
    if want not in head or not re.search(r'Round-III \(Tentative\)', head):
        raise SystemExit(f'{pdf}: not the Round-III {want!r} file: {head[:200]!r}')

full_tmp, vac_tmp = OUT + '.full.json', OUT + '.vacant.json'
p = subprocess.run([sys.executable, os.path.join(HERE, 'uttarakhand.py'), AIQ, STATE, NRI, CUTS, full_tmp, vac_tmp],
                   capture_output=True, text=True)
print(p.stdout)
if p.returncode:
    raise SystemExit('uttarakhand.py stopped:\n' + p.stderr)
full = json.load(open(full_tmp))
vac = json.load(open(vac_tmp))
checks = full['checks']
want_tot = {'aiq total': 174, 'nri total': 19, 'state roster lines': 41}   # Round-III printed totals / roster rows
for k, v in want_tot.items():
    if tuple(checks[k]) != (v, v):
        raise SystemExit(f'{k}: {checks[k]} (expected {v} printed)')

key = lambda x: (x['college_name'], x['course_name'], x['quota'])
_r1 = json.load(open(R1))
r1 = collections.Counter()
for x in (_r1['rows'] if isinstance(_r1, dict) else _r1):
    r1[key(x)] += int(x['seats'])
cur = collections.Counter()
for x in full['rows']:
    cur[key(x)] += int(x['seats'])
left = {k: max(0, v - r1.get(k, 0)) for k, v in cur.items()}
rows = vac['rows']
for i, o in enumerate(rows, 1):
    o['sl_no'] = i
    k = key(o)
    o['new_in_round'] = min(o['seats'], left.get(k, 0)); left[k] = left.get(k, 0) - o['new_in_round']
checks = {**checks, 'full matrix seats (filled + vacant)': (sum(x['seats'] for x in full['rows']), 174 + 19 + 41)}
if checks['full matrix seats (filled + vacant)'][0] != checks['full matrix seats (filled + vacant)'][1]:
    raise SystemExit('full matrix does not re-add to 174 + 19 + 41')
json.dump({'rows': rows, 'checks': checks}, open(OUT, 'w'), ensure_ascii=False, indent=0)
print('ROUND 3 VACANT rows', len(rows), 'seats', sum(r['seats'] for r in rows), 'colleges',
      len({r['college_name'] for r in rows}))
print('by quota', {q: sum(r['seats'] for r in rows if r['quota'] == q) for q in sorted({r['quota'] for r in rows})})
print('new_in_round', sum(r['new_in_round'] for r in rows),
      sorted({key(r) for r in rows if r['new_in_round']}))
print('full-matrix keys above Round 1 (any status):', {k: (v, r1.get(k, 0)) for k, v in cur.items() if v > r1.get(k, 0)})
