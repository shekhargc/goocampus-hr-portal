"""Maharashtra CET Cell NEET-PG state merit lists -> rank-bridge rows.

Usage: read_cetcell_mh.py <pdf> [--out DIR]
  Detects the list from the page-1 title:
   - 'Common Provisional State Merit List'            -> cetcell_mh_common_provisional.json (quota '')
   - 'Provisional State Merit List of In-Service ...'  -> cetcell_mh_inservice_provisional.json (quota 'In-service')
  The 'Final Provisional State Merit List …' issues (02.11.2026) read the same way and keep the same list_name, so
  loading them replaces the earlier provisional list (the ingest's 'start' clears that list_name).

Reads ONLY: SML (merit no.), NEET PG rank, NEET PG score, roll no., category merit cell, NRI cell, candidature type,
remark and the @/$/d markers. The App. No. and Name columns are never read or printed (x-ranges skipped).
Rows are grouped by roll-number anchors (band = midpoint to the neighbouring roll).
"""
import sys, os, re, json, collections
import fitz
from sm4_common import nbems, contiguity, air_check, score_check

DEFAULT_OUT = '/private/tmp/claude-501/-Users-Santosh-Desktop-Claude-Code/19945316-59b6-4770-8040-221aff24a059/scratchpad/nov1/ml1/'
ROLL = re.compile(r'^2666\d{7}$')
# x-ranges (pt) per layout; 'skip' ranges are App. No. + Name (never read)
LAYOUTS = {
    'common': dict(sml=(0, 48), rank=(48, 100), score=(100, 145), roll=(145, 200), cat=(200, 300), nri=(300, 335),
                   skip=(335, 495), ctype=(495, 543), remark=(543, 600)),
    # 05.12.2026 Round 3 list: an extra 'Sr.No.' column in front; SML can carry an insertion suffix ('3677.1')
    'common_sr': dict(sr=(0, 45), sml=(45, 75), rank=(75, 115), score=(115, 150), roll=(150, 205), cat=(205, 300),
                      nri=(300, 335), skip=(335, 495), ctype=(495, 543), remark=(543, 600)),
    'inservice': dict(sml=(0, 52), mark=(52, 75), rank=(75, 140), score=(140, 198), roll=(198, 265), cat=(265, 345),
                      skip=(345, 530), remark=(530, 600)),
}
TAG = re.compile(r'^(OBC|SC|ST|SEBC|EWS|NT\([A-D]\)|DT-VJ\(A\)|VJ|SBC|Muslim|PWD|Orphan|NRI)-(\d+)$')
CATS = {'OPEN', 'OBC', 'SC', 'ST', 'SEBC', 'EWS', 'NT(B)', 'NT(C)', 'NT(D)', 'DT-VJ(A)', 'VJ', 'SBC'}
EXTRA_TAGS = {'Muslim', 'PWD', 'Orphan'}


def cell(band, rng):
    x0, x1 = rng
    return ' '.join(w[4] for w in sorted([w for w in band if x0 <= w[0] < x1], key=lambda w: (round(w[1]), w[0])))


def num(s):
    s = s.strip()
    if not s:
        return None
    try:
        v = float(s)
        return int(v) if v.is_integer() else v
    except ValueError:
        return None


def main():
    path = sys.argv[1]
    out = sys.argv[sys.argv.index('--out') + 1] if '--out' in sys.argv else DEFAULT_OUT
    d = fitz.open(path)
    title = ' '.join(d[0].get_text().split()[:60])
    kind = 'inservice' if 'In-Service Candidates' in title else 'common'
    sr_col = kind == 'common' and 'Sr.No.' in title
    L = LAYOUTS['common_sr' if sr_col else kind]
    m = re.search(r'Dated\s+(\d{2})/(\d{2})/(\d{4})', title)
    published = f'{m.group(3)}-{m.group(2)}-{m.group(1)}' if m else ''
    # CAP Round 3 fresh list (05.12.2026): 'Common Provisional State Merit List of NEET-PG-2026 For Maharashtra'
    round3 = kind == 'common' and 'NEET-PG-2026 For Maharashtra' in title and published >= '2026-12-01'
    if sr_col and not round3:
        raise SystemExit('Sr.No. layout on a list that is not the Round 3 list - check the title before loading')
    try:
        nb = nbems()
    except FileNotFoundError:
        nb = {}   # NBEMS file not on this Mac: the ingest counts air_mismatch by roll server-side

    recs, unparsed, no_sml = [], [], []
    text_rolls = 0
    for pn, p in enumerate(d):
        ws = p.get_text('words')
        text_rolls += len(re.findall(r'(?<!\d)2666\d{7}(?!\d)', p.get_text()))
        anchors = sorted([w for w in ws if ROLL.match(w[4]) and L['roll'][0] <= w[0] < L['roll'][1]], key=lambda w: w[1])
        if not anchors:
            continue
        used = set()
        for i, a in enumerate(anchors):
            y0 = (anchors[i - 1][1] + a[1]) / 2 if i else a[1] - 8
            y1 = (anchors[i + 1][1] + a[1]) / 2 if i + 1 < len(anchors) else a[1] + 8
            band = [w for w in ws if y0 <= w[1] < y1]
            used.update(id(w) for w in band)
            r = {k: cell(band, v) for k, v in L.items() if k != 'skip'}
            r['roll'] = a[4]
            r['_page'] = pn + 1
            # roll cell may also hold the start of a wide category-merit cell (e.g. 'OBC-1234' starts at x~215)
            r['cat'] = cell([w for w in band if w is not a], (L['roll'][0], L['cat'][1])) if kind == 'common' else r['cat']
            smls = re.findall(r'\d+', r['sml'])
            r['marks'] = ''.join(t for t in r['sml'].split() if not t.isdigit()) + r.get('mark', '')
            r['sml_ins'] = False
            if sr_col:
                # SML printed as 'n' or 'n.k' (inserted after n) - stored as its whole-number base n (README: ties /
                # insertions keep their base); the separate Sr.No. must be 1..n in print order (checked below)
                ms = re.fullmatch(r'(\D*?)(\d+)(?:\.(\d+))?(\D*)', r['sml'].replace(' ', ''))
                smls = [ms.group(2)] if ms else re.findall(r'\d+', r['sml'])
                r['marks'] = (ms.group(1) + ms.group(4)) if ms else r['marks']
                r['sml_ins'] = bool(ms and ms.group(3))
                r['sr_n'] = int(r['sr']) if r['sr'].isdigit() else None
            if kind == 'inservice':
                r['marks'] = r['mark']
                r['aghoshit'] = '¥' in r['rank']
                r['rank'] = r['rank'].replace('¥', '').strip()
            if len(smls) != 1:
                (no_sml if not smls else unparsed).append({'page': pn + 1, 'roll': r['roll'], 'issue': f'sml tokens={len(smls)}'})
                r['sml_n'] = None
            else:
                r['sml_n'] = int(smls[0])
            if num(r['rank']) is None or num(r['score']) is None:
                unparsed.append({'page': pn + 1, 'roll': r['roll'], 'issue': 'rank/score not numeric'})
            recs.append(r)
        # words in the data region that fell outside every row band
        top = anchors[0][1] - 8
        bot = anchors[-1][1] + 8
        stray = [w for w in ws if top <= w[1] < bot and id(w) not in used]
        for w in stray:
            unparsed.append({'page': pn + 1, 'issue': 'stray word in data region', 'x': round(w[0]), 'y': round(w[1])})

    # ---- category
    tagnums = collections.defaultdict(list)
    extra_tags = collections.Counter()
    converted = 0
    unknown_cat = []
    rows, neet = [], []
    printed_vs = []
    for r in recs:
        toks = r['cat'].split()
        main, conv = None, False
        for t in toks:
            if t == '(converted)':
                conv = True; continue
            mt = TAG.match(t)
            if kind == 'inservice' and t in CATS:
                main = main or t; continue
            if not mt:
                unknown_cat.append({'roll': r['roll'], 'cell_shape': re.sub(r'\d', '9', r['cat'])}); continue
            tg, n = mt.group(1), int(mt.group(2))
            if r['sml_n'] is not None:
                tagnums[tg].append(n)
            if tg in EXTRA_TAGS or tg == 'NRI':
                extra_tags[tg] += 1
            else:
                main = main or tg
        if conv:
            converted += 1
            main = 'OPEN'
        r['category'] = main or 'OPEN'
        for t in r.get('nri', '').split():
            mt = TAG.match(t)
            if mt and mt.group(1) == 'NRI':
                extra_tags['NRI'] += 1
                if r['sml_n'] is not None:
                    tagnums['NRI'].append(int(mt.group(2)))
            elif t:
                unknown_cat.append({'roll': r['roll'], 'nri_cell_shape': re.sub(r'\d', '9', t)})
        if r['sml_n'] is None:
            continue
        rk = num(r['rank'])
        printed_rank = int(rk) if rk is not None else None
        if kind == 'inservice':
            # The in-service 'rank' is CET Cell's equivalent rank of the WEIGHTED score (tie-split, e.g. 108331.2),
            # not the NEET AIR - so AIR is filled from NBEMS by roll; the printed rank is only compared in checks.
            ref = nb.get(r['roll'])
            air = int(ref['air']) if ref else None
            printed_vs.append((r['roll'], printed_rank, air, r.get('aghoshit')))
        else:
            air = printed_rank
        rows.append({'roll': r['roll'], 'air': air, 'state_rank': r['sml_n'], 'score': num(r['score']),
                     'category': r['category'], 'quota': 'In-service' if kind == 'inservice' else ''})
        neet.append({'roll': r['roll'], 'neet_score': num(r['score'])})

    kept = [r for r in recs if r['sml_n'] is not None]
    sr_check = None
    if sr_col:
        sr_check = {'sr_no_1_to_n_in_print_order': [r.get('sr_n') for r in recs] == list(range(1, len(recs) + 1)),
                    'sml_with_insertion_suffix': sum(1 for r in kept if r['sml_ins']),
                    'sml_equals_sr_no': sum(1 for r in kept if r['sml_n'] == r.get('sr_n'))}
    order_breaks_score = sum(1 for a, b in zip(rows, rows[1:]) if b['score'] > a['score'])
    sr_seq = [r['state_rank'] for r in rows]
    order_breaks_sml = sum(1 for a, b in zip(sr_seq, sr_seq[1:]) if b != a + 1)
    air_breaks = sum(1 for a, b in zip(rows, rows[1:]) if a['air'] and b['air'] and b['air'] < a['air'])
    ac = air_check(rows, nb, printed=(kind != 'inservice'))
    # printed decimal suffix on the in-service list rank (e.g. 108331.2)
    dec_ranks = [r['rank'] for r in kept if '.' in r['rank']]
    sc = score_check(neet, nb) if kind == 'common' else None
    roll_dup = [k for k, v in collections.Counter(r['roll'] for r in rows).items() if v > 1]
    checks = {
        'page_count': d.page_count, 'rows_read': len(recs), 'rows_kept': len(rows), 'rolls_in_pdf_text': text_rolls,
        'rows_without_merit_no_left_out': len(no_sml),
        'rows_without_merit_no_all_after_last_numbered': all(i > max((j for j, r in enumerate(recs) if r['sml_n'] is not None), default=-1)
                                                             for i, r in enumerate(recs) if r['sml_n'] is None),
        'rows_without_merit_no_remarks_approx': dict(collections.Counter(r['remark'] for r in recs if r['sml_n'] is None)),
        'rows_without_merit_no_note': 'printed with no SML number (Invalid / Not Eligible remarks); left out as they have no state rank' if no_sml else '',
        'unparsed': len(unparsed), 'unparsed_examples': unparsed[:20],
        'state_rank_source': "printed 'SML' (state merit list number) column" if kind == 'common' else "printed 'Prov Inser SML' column (in-service merit no.)",
        'state_rank_contiguity': contiguity(sr_seq),
        'state_rank_in_print_order_consecutive': order_breaks_sml == 0,
        'merit_order_breaks_score': order_breaks_score, 'merit_order_breaks_air': air_breaks,
        'duplicate_rolls': roll_dup[:20],
        'air': dict(ac, source="printed 'NEET PG 2026 Rank' column") if kind == 'common' else dict(ac,
            source='filled from NBEMS by roll: the printed rank column is CET Cell\'s equivalent rank of the weighted (in-service) score, not the AIR',
            filled_from_roll=sum(1 for r in rows if r['air'] is not None),
            printed_rank_eq_nbems_air=sum(1 for _, pr, a, _ag in printed_vs if pr == a),
            printed_rank_eq_nbems_air_aghoshit=sum(1 for _, pr, a, ag in printed_vs if ag and pr == a),
            aghoshit_total=sum(1 for *_x, ag in printed_vs if ag),
            printed_rank_lt_nbems_air=sum(1 for _, pr, a, _ag in printed_vs if pr is not None and a is not None and pr < a),
            printed_rank_gt_nbems_air=sum(1 for _, pr, a, _ag in printed_vs if pr is not None and a is not None and pr > a)),
        'neet_score_vs_nbems': sc if kind == 'common' else {'note': 'score = weighted score; see weighted_score_check'},
        'score_definition': "'NEET PG Score' as printed" if kind == 'common' else "printed 'NEET PG Score' = NEET score x (1 + in-service incentive %); equals the NEET score for Aghoshit (no incentive) rows",
        'categories': dict(collections.Counter(r['category'] for r in rows).most_common()),
        'category_note': ("'Category Merit No.' cell (e.g. 'OBC-123', 'EWS-12 Muslim-5'); category = first vertical tag; blank = OPEN; "
                          "'(converted)' = reserved claim converted to OPEN -> OPEN. Muslim/PWD/Orphan/NRI tags are not kept in category (counted below)")
                         if kind == 'common' else "printed 'Category'; 'OPEN (converted)' -> OPEN",
        'converted_to_open': converted,
        'extra_tag_counts': dict(extra_tags),
        'category_merit_contiguity': {k: {kk: vv for kk, vv in contiguity(v).items() if kk in ('n', 'min', 'max', 'n_duplicates', 'n_gaps', 'gaps')} for k, v in sorted(tagnums.items())},
        'unknown_category_tokens': unknown_cat[:20],
        'inservice_markers': dict(collections.Counter(r['marks'] for r in kept)),
        'marker_legend': ('@ = in-service, eligible for in-service quota; $ = in-service, not eligible; d = eligible for particular degree'
                          if kind == 'common' else '@ = eligible for in-service quota; @d = eligible for particular degree; ¥ (in rank column) = Aghoshit candidate'),
        'remarks_approx': dict(collections.Counter(r['remark'] for r in kept).most_common(25)),
        'remarks_note': 'remark cells wrap over 2-3 lines and can bleed into the neighbouring row band; counts are indicative only',
    }
    if sr_col:
        checks['sr_no_and_insertions'] = sr_check
        checks['state_rank_note'] = ("SML printed as n.k for candidates inserted after SML n (e.g. 3677.1); stored as n, "
                                     "so those state ranks repeat once - as published (README ties rule)")
    if not nb:
        checks['nbems_check'] = 'not done locally (NBEMS file not on this Mac) - the ingest counts air_mismatch by roll'
    if kind == 'common':
        checks['candidature_type'] = dict(collections.Counter(r['ctype'] for r in kept))
    else:
        checks['aghoshit_rows'] = sum(1 for r in kept if r.get('aghoshit'))
        checks['decimal_rank_rows'] = len(dec_ranks)
        pct = collections.Counter()
        arith_bad = []
        for r in rows:
            ref = nb.get(r['roll'])
            if not ref or not ref['score']:
                continue
            p = round((r['score'] / ref['score'] - 1) * 100, 2)
            pct[p] += 1
            if p != int(p) or abs(ref['score'] * (1 + int(p) / 100) - r['score']) > 0.011:
                arith_bad.append({'roll': r['roll'], 'nbems_score': ref['score'], 'printed': r['score']})
        checks['weighted_score_check'] = {'implied_incentive_pct_counts': {str(k): v for k, v in sorted(pct.items())},
                                          'rows_not_equal_nbems_x_whole_pct': len(arith_bad), 'examples': arith_bad[:10]}
    short = 'inservice_provisional' if kind == 'inservice' else 'common_provisional'
    name = 'PGM-CET In-Service Provisional State Merit List' if kind == 'inservice' else 'PGM-CET Common Provisional State Merit List'
    if round3:   # CAP Round 3 list is its own list (Round 1 list kept)
        short, name = 'r3_common_provisional', 'PGM-CET CAP Round 3 Common Provisional State Merit List'
    obj = {'authority_code': 'cetcell_mh', 'list_name': name, 'published_on': published,
           'source_file_name': os.path.basename(path), 'rows': rows, 'checks': checks}
    fp = os.path.join(out, f'cetcell_mh_{short}.json')
    with open(fp, 'w') as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)
    print(fp)
    # never print roll numbers: drop roll-bearing example lists from the console copy (kept in the JSON file)
    shown = json.loads(json.dumps(checks))
    for k in ('unparsed_examples', 'unknown_category_tokens', 'duplicate_rolls'):
        shown[k] = len(shown.get(k) or [])
    for k in ('not_found_rolls', 'mismatch_examples'):
        shown['air'][k] = len(shown['air'].get(k) or [])
    if isinstance(shown.get('neet_score_vs_nbems'), dict) and 'examples' in shown['neet_score_vs_nbems']:
        shown['neet_score_vs_nbems']['examples'] = len(shown['neet_score_vs_nbems']['examples'])
    if 'weighted_score_check' in shown:
        shown['weighted_score_check']['examples'] = len(shown['weighted_score_check']['examples'])
    print(json.dumps(shown, indent=1, ensure_ascii=False))


if __name__ == '__main__':
    main()
