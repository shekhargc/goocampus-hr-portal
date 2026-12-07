"""MP: Revised Merit List of Registered Candidates. Usage: read_dme_mp.py <pdf> [--count-only]

Round is detected from the page title printed in the text layer:
  - 'Revised Merit list of Registered Candidates ... Second Round ... (Date- dd.mm.yyyy)' (06.12.2026)
        -> dme_mp_r2_registered_revised.json, list 'Second Round Merit List of Registered Candidates (Revised)'
  - otherwise the Round 1 revised list (27.10.2026) -> 'Merit List of Registered Candidates (Revised)'
If the local NBEMS result file is missing, the NBEMS comparisons are skipped here (the ingest still counts
air_mismatch by roll server-side). Names are never read into the output; rolls are never printed.
"""
import sys, os, re
import fitz
import merit_common
from merit_common import table_rows, num, check_rows, write

path = sys.argv[1]
count_only = '--count-only' in sys.argv
pages, trs, text_rolls = table_rows(path)
rows, snos, neet, other_sr, ctype = [], [], [], [], {}
bad = []
for pn, r in trs:
    if not r or not r[0].isdigit():
        continue
    if len(r) != 15:
        bad.append((pn, len(r))); continue
    sno, roll, sr, air, typ, _name, cat, _mp, ais, _pct, _wm, final = r[:12]
    # Category as printed ends with a gender letter (_M/_F); strip it (privacy). Keep the rest (e.g. IN_OBC_X).
    cat_out = re.sub(r'_[MF]$', '', cat)
    rows.append({'roll': roll, 'air': num(air), 'state_rank': num(sr), 'score': num(final),
                 'category': cat_out, 'quota': ''})
    snos.append(int(sno)); neet.append(num(ais))
    ctype[typ] = ctype.get(typ, 0) + 1
    if num(sr) != int(sno):
        other_sr.append(int(sno))
print('pages', pages, 'rows', len(rows), 'text rolls', sum(text_rolls.values()), 'bad rows', bad[:5])
if count_only:
    sys.exit()
t0 = ' '.join(fitz.open(path)[0].get_text().split())
second = 'Registered Candidates of MP State NEET PG Counselling Second Round' in t0
m = re.search(r'\(Date-\s*(\d{2})\.(\d{2})\.(\d{4})\)', t0)
if second and not (m and 'Revised Merit list' in t0):
    raise SystemExit('second-round title changed (Revised / Date not found)')
published = f'{m.group(3)}-{m.group(2)}-{m.group(1)}' if (second and m) else '2026-10-27'
nb_missing = not os.path.exists(merit_common.NBEMS_PATH)
if nb_missing:
    merit_common._nb = {}
extra = {'state_rank_source': "printed 'State Common Merit Rank' column",
         'rows_where_state_rank_ne_sno': len(other_sr),
         'candidate_types': ctype,
         'category_note': "printed 'Eligible Category' with the trailing gender letter (_M/_F) removed",
         'score_definition': "'Final Score' = NEET AI score (/720) + in-service weightage marks",
         'malformed_table_rows': bad[:20]}
c = check_rows(rows, snos, pages, sum(text_rolls.values()), extra, neet_scores=neet)
if nb_missing:
    for k in ('air_match_nbems', 'air_mismatch_nbems', 'air_blank_in_list', 'roll_missing_in_nbems', 'air_mismatches',
              'neet_score_match_nbems', 'neet_score_mismatch_nbems', 'neet_score_mismatches'):
        c.pop(k, None)
    c['air_mismatches'], c['neet_score_mismatches'] = [], []
    c['air_blank_in_list'] = sum(1 for r in rows if r['air'] is None)
    c['nbems_check'] = 'not done locally (NBEMS file not on this Mac) - the ingest counts air_mismatch by roll'
if second:
    write('dme_mp', 'r2_registered_revised', 'Second Round Merit List of Registered Candidates (Revised)', published,
          os.path.basename(path), rows, c)
else:
    write('dme_mp', 'registered_revised', 'Merit List of Registered Candidates (Revised)', published,
          os.path.basename(path), rows, c)
