"""Jharkhand JCECEB "State Merit List of NEET (PG) - 2026" (25-column landscape table) -> rank-bridge rows.

Usage: /usr/bin/python3 read_jceceb.py <merit.pdf> --round N --stage provisional|final [--published YYYY-MM-DD]
                                        [--compare <earlier_list.pdf>] [--out DIR]
  writes jceceb_r<N>_<stage>.json, list 'Round N <Stage> State Merit List'.

Columns: Sl. No., App. No., NEET App. No., NEET Roll No., Name, Gender, D.O.B., Category, NEET (PG) Category,
Is EWS, Is PTG, PTG Type, Is PWD, Disability Type, Incentive %, NEET PG All India Rank, NEET PG Score,
Total Score With Incentive, CML Rank, Category Rank, EWS Rank, P.T.G. Rank, D.Q. Rank, Remarks, Remarks 2.
Read ONLY: Sl. No., roll, Category, NEET category, EWS/PTG/PWD flags, incentive %, AIR, NEET score, total,
CML / category / EWS / PTG / DQ ranks. App. nos, name, gender and D.O.B. are never read into the output.
Same conventions as the Round 1 load (sm4_jh_build.py): state_rank = CML Rank, score = Total Score With Incentive,
category = the state 'Category' column, quota ''. The NEET title / date is an image on this file, so the round,
stage and date come from the inbox title (arguments). Strict: anything unexpected -> SystemExit. Rolls never printed.
"""
import sys, os, re, json, collections
import fitz

DEFAULT_OUT = '/private/tmp/claude-501/-Users-Santosh-Desktop-Claude-Code/19945316-59b6-4770-8040-221aff24a059/scratchpad/merit_dec08/'
ROLL = re.compile(r'^2666\d{7}$')
HEAD = ['Sl. No.', 'App. No.', 'NEET PG - 2026 App. No.', 'NEET PG - 2026 Roll No.', 'Name of the Candidate', 'Gender',
        'D.O.B.', 'Category', 'NEET (PG) - 2026 Category', 'Is EWS', 'Is PTG', 'PTG Type', 'Is PWD', 'DisabilityType',
        'Incentive %', 'NEET PG All India Rank', 'NEET PG Score', 'Total Score With Incentive', 'CML Rank',
        'Category Rank', 'EWS Rank', 'P.T.G. Rank', 'D.Q. Rank', 'Remarks', 'Remarks 2']
CATS = {'GENERAL', 'BC-I', 'BC-II', 'SC', 'ST'}


def arg(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def toi(s):
    s = (s or '').strip()
    return int(s) if re.fullmatch(r'-?\d+', s) else None


def tof(s):
    s = (s or '').strip()
    try:
        return float(s)
    except ValueError:
        return None


def contiguity(nums):
    nums = [n for n in nums if n is not None]
    c = collections.Counter(nums)
    s = set(nums)
    return {'n': len(nums), 'min': min(s) if s else None, 'max': max(s) if s else None,
            'n_duplicates': sum(1 for v in c.values() if v > 1),
            'n_gaps': len(set(range(1, max(s) + 1)) - s) if s else 0}


def read(path):
    d = fitz.open(path)
    recs, text_rolls = [], 0
    for p in d:
        text_rolls += len(re.findall(r'(?<!\d)2666\d{7}(?!\d)', p.get_text()))
        for tb in p.find_tables().tables:
            for r in tb.extract():
                c = [' '.join((x or '').split()) for x in r]
                if len(c) != 25:
                    raise SystemExit(f'p{p.number + 1}: table with {len(c)} columns')
                if c[0] == 'Sl. No.':
                    if c != HEAD:
                        raise SystemExit(f'p{p.number + 1}: column headings changed')
                    continue
                if not re.fullmatch(r'\d+', c[0]):
                    raise SystemExit(f'p{p.number + 1}: unexpected non-data row')
                where = f'p{p.number + 1} sl {c[0]}'
                if not ROLL.match(c[3]):
                    raise SystemExit(f'{where}: roll shape')
                if c[7] not in CATS:
                    raise SystemExit(f'{where}: unknown category {c[7]!r}')
                rec = {'sno': int(c[0]), 'roll': c[3], 'cat': c[7], 'neetcat': c[8], 'ews': c[9], 'ptg': c[10],
                       'pwd': c[12], 'inc': tof(c[14]), 'air': toi(c[15]), 'score': tof(c[16]), 'total': tof(c[17]),
                       'cml': toi(c[18]), 'catrank': toi(c[19]), 'ewsrank': toi(c[20]), 'ptgrank': toi(c[21]),
                       'dqrank': toi(c[22]), 'remark': c[23] or c[24]}
                if None in (rec['inc'], rec['air'], rec['score'], rec['total'], rec['cml']):
                    raise SystemExit(f'{where}: incentive / AIR / score / total / CML not numeric')
                recs.append(rec)
    return d.page_count, text_rolls, recs


def main():
    path = sys.argv[1]
    rnd, stage = toi(arg('--round')), arg('--stage')
    if not rnd or stage not in ('provisional', 'final'):
        raise SystemExit(__doc__)
    out = arg('--out', DEFAULT_OUT)
    pages, text_rolls, rev = read(path)
    if text_rolls != len(rev):
        raise SystemExit(f'rolls in text {text_rolls} != rows {len(rev)}')
    if [r['sno'] for r in rev] != list(range(1, len(rev) + 1)):
        raise SystemExit('Sl. No. not 1..n in print order')
    dup = [k for k, v in collections.Counter(r['roll'] for r in rev).items() if v > 1]
    if dup:
        raise SystemExit(f'{len(dup)} duplicate rolls')
    rows = [{'roll': r['roll'], 'air': r['air'], 'state_rank': r['cml'], 'score': r['total'], 'category': r['cat'],
             'quota': ''} for r in rev]
    arith_bad = sum(1 for r in rev if abs(r['score'] * (1 + r['inc'] / 100) - r['total']) > 0.051)
    srt = sorted(rows, key=lambda x: x['state_rank'])
    order_breaks = sum(1 for a, b in zip(srt, srt[1:]) if b['score'] > a['score'])
    no_inc = [r for r in rev if r['inc'] == 0]
    catrank = collections.defaultdict(list)
    for r in rev:
        if r['catrank'] is not None:
            catrank[r['cat']].append(r['catrank'])
    checks = {
        'page_count': pages, 'row_count': len(rows), 'rolls_in_pdf_text': text_rolls,
        'printed_total': 'none printed; last Sl. No. = row count',
        'state_rank_source': 'CML Rank column',
        'state_rank_contiguity': contiguity([r['state_rank'] for r in rows]),
        'cml_equals_sno': sum(1 for r in rev if r['cml'] == r['sno']),
        'air_source': "printed 'NEET PG All India Rank'", 'air_min': min(r['air'] for r in rows),
        'air_max': max(r['air'] for r in rows),
        'air_order_breaks_among_rows_without_incentive': sum(1 for a, b in zip(no_inc, no_inc[1:]) if b['air'] < a['air']),
        'score_definition': 'Total Score With Incentive (NEET PG score + in-service incentive % of score)',
        'incentive_arithmetic_mismatches': arith_bad,
        'merit_order_breaks_total_vs_cml': order_breaks,
        'categories': dict(collections.Counter(r['category'] for r in rows).most_common()),
        'neet_categories': dict(collections.Counter(r['neetcat'] for r in rev).most_common()),
        'category_note': "category = state 'Category' column; the list also prints a separate NEET PG 2026 category",
        'ews_yes': sum(1 for r in rev if r['ews'] == 'YES'), 'ptg_yes': sum(1 for r in rev if r['ptg'] == 'YES'),
        'pwd_yes': sum(1 for r in rev if r['pwd'] == 'YES'),
        'incentive_pct_counts': {str(k): v for k, v in sorted(collections.Counter(r['inc'] for r in rev).items())},
        'category_rank_by_category': {k: contiguity(v) for k, v in sorted(catrank.items())},
        'ews_rank': contiguity([r['ewsrank'] for r in rev]), 'ptg_rank': contiguity([r['ptgrank'] for r in rev]),
        'dq_rank': contiguity([r['dqrank'] for r in rev]),
        'remarks': dict(collections.Counter(r['remark'] for r in rev).most_common(10)),
        'nbems_check': 'not done locally (NBEMS file not on this Mac) - the ingest counts air_mismatch by roll',
    }
    cmp = arg('--compare')
    if cmp:
        _, _, old = read(cmp)
        om = {r['roll']: r for r in old}
        diffs = collections.Counter()
        for r in rev:
            o = om.get(r['roll'])
            if not o:
                diffs['roll_not_in_earlier'] += 1
                continue
            for k in ('cml', 'cat', 'neetcat', 'catrank', 'total', 'air', 'inc'):
                if o[k] != r[k]:
                    diffs['changed_' + k] += 1
        checks['compare_' + os.path.basename(cmp)] = {
            'rows': len(old), 'in_both': len(set(om) & {r['roll'] for r in rev}),
            'earlier_rolls_not_in_this_list': len(set(om) - {r['roll'] for r in rev}), 'diffs': dict(diffs)}
    title = f'Round {rnd} {stage.capitalize()} State Merit List'
    obj = {'authority_code': 'jceceb', 'list_name': title, 'published_on': arg('--published', ''),
           'source_file_name': os.path.basename(path),
           'notes': (f'JCECEB {stage} State Merit List of NEET (PG)-2026 for Round {rnd} of State Quota PG Medical '
                     'counselling. state_rank = CML Rank; score = Total Score With Incentive; AIR printed for every '
                     'row; category = state Category. Earlier rounds kept under their own names.'),
           'rows': rows, 'checks': checks}
    fp = os.path.join(out, f'jceceb_r{rnd}_{stage}.json')
    with open(fp, 'w') as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)
    print(fp)
    print(json.dumps(checks, indent=1, ensure_ascii=False))


if __name__ == '__main__':
    main()
