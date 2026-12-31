"""NEET-PG qualification from the official result sheet (founder 2026-11-09/10).

Qualified = score 262 or above. Many doctors entered only their All-India rank, so the
cut-off is also expressed as a RANK: the worst AIR in the NBEMS master result
(pg_neet_result) that scored 262+. A doctor with no score but a rank at or better than
that rank is qualified ("by rank"); a worse rank is not qualified.

Also looks up the official score for a rank (score_for_ranks) — used by the
"Check scores vs result" admin tool (routes/diag_neet_scores.py).
"""
import time
import logging

NEET_YEAR = 2026
QUALIFY_SCORE = 262          # normal cut-off (information bulletin, General/EWS 50th percentile)

# Revised cut-off (founder 2026-12-31): NBEMS notice 31-12-2026 (MoHFW letter 30.12.2026) lowered the qualifying
# percentile by 10 for every category. General/EWS 40th percentile = 226 (was 262); General PwBD 209 (was 244);
# SC/ST/OBC incl. their PwBD 191 (was 226). Doctors scoring 226-261 = "Qualified under revised cut-off".
# We do not store a doctor's reservation category, so the General score (226) decides; a reserved-category doctor
# at 191-225 still shows "Not qualified" (the label says so). A further revision → change REVISED_SCORE / LABEL.
REVISED_SCORE = 226
REVISED_LABEL = 'Qualified under revised cut-off (1st revision, 31 Dec 2026)'
REVISED_SHORT = 'Qualified (revised cut-off)'

_cache = {}


def cutoff_rank(conn, score=QUALIFY_SCORE):
    """Worst All-India rank with score >= `score` in the NEET-PG result (cached 1 h); None if not loaded."""
    hit = _cache.get(score)
    if hit and time.time() - hit[0] < 3600 and hit[1]:
        return hit[1]
    try:
        r = conn.execute("SELECT MAX(air) AS r FROM pg_neet_result WHERE exam_year = ? AND score >= ? "
                         "AND air IS NOT NULL", (NEET_YEAR, score)).fetchone()
        rank = int(r['r']) if r and r['r'] else None
    except Exception as e:
        logging.error("neet_qualify.cutoff_rank: %s", e)
        try: conn.rollback()
        except Exception: pass
        rank = None
    _cache[score] = (time.time(), rank)
    return rank


def revised_cutoff_rank(conn):
    """Worst All-India rank with score >= the revised cut-off (226)."""
    return cutoff_rank(conn, REVISED_SCORE)


def qual_sql(conn, ualias='u'):
    """{'yes'|'revised'|'no'|'unknown'|'below_normal': SQL condition}. A doctor's own score decides; with no score,
    the rank vs the cut-off ranks. yes = 262+; revised = 226-261 (qualified under the revised cut-off); no = below 226;
    below_normal = revised OR no (everyone under the normal 262 — the old "not qualified" group)."""
    s, k = f"COALESCE({ualias}.neet_pg_score,0)", f"COALESCE({ualias}.neet_pg_rank,0)"
    cut, rcut = cutoff_rank(conn), revised_cutoff_rank(conn)
    if not cut or not rcut:                       # result not loaded → score only
        out = {'yes': f"{s} >= {QUALIFY_SCORE}",
               'revised': f"({s} >= {REVISED_SCORE} AND {s} < {QUALIFY_SCORE})",
               'no': f"({s} > 0 AND {s} < {REVISED_SCORE})",
               'unknown': f"{s} <= 0"}
    else:
        out = {'yes': f"({s} >= {QUALIFY_SCORE} OR ({s} <= 0 AND {k} > 0 AND {k} <= {cut}))",
               'revised': f"(({s} >= {REVISED_SCORE} AND {s} < {QUALIFY_SCORE}) "
                          f"OR ({s} <= 0 AND {k} > {cut} AND {k} <= {rcut}))",
               'no': f"(({s} > 0 AND {s} < {REVISED_SCORE}) OR ({s} <= 0 AND {k} > {rcut}))",
               'unknown': f"({s} <= 0 AND {k} <= 0)"}
    out['below_normal'] = f"({out['revised']} OR {out['no']})"
    return out


def status(score, rank, cut, rcut=None):
    """'yes' | 'revised' | 'no' | 'yes_rank' | 'revised_rank' | 'no_rank' | '' for one doctor (list column).
    `rcut` = revised cut-off rank (None → a rank past `cut` is 'no_rank', as before)."""
    if score and score > 0:
        if score >= QUALIFY_SCORE:
            return 'yes'
        return 'revised' if score >= REVISED_SCORE else 'no'
    if rank and rank > 0 and cut:
        if rank <= cut:
            return 'yes_rank'
        return 'revised_rank' if (rcut and rank <= rcut) else 'no_rank'
    return ''


STATUS_TEXT = {'yes': 'Qualified', 'yes_rank': 'Qualified (by rank)',
               'revised': REVISED_SHORT, 'revised_rank': REVISED_SHORT + ' (by rank)',
               'no': 'Not qualified', 'no_rank': 'Not qualified (by rank)'}


def status_text(conn, score, rank):
    """Team-facing label for one doctor."""
    return STATUS_TEXT.get(status(score or 0, rank or 0, cutoff_rank(conn), revised_cutoff_rank(conn)),
                           'No score or rank')


def score_for_ranks(conn, ranks):
    """{air: (min_score, max_score, rows)} from the result sheet for the given ranks."""
    ranks = sorted({int(r) for r in ranks if r and int(r) > 0})
    if not ranks:
        return {}
    out = {}
    for r in conn.execute("SELECT air, MIN(score) AS lo, MAX(score) AS hi, COUNT(*) AS n FROM pg_neet_result "
                          "WHERE exam_year = ? AND air = ANY(?) GROUP BY air", (NEET_YEAR, ranks)).fetchall():
        out[int(r['air'])] = (r['lo'], r['hi'], int(r['n']))
    return out


def ranks_for_scores(conn, scores):
    """{score: (best_air, worst_air)} — the rank band that a score falls in."""
    scores = sorted({int(s) for s in scores if s is not None})
    if not scores:
        return {}
    return {int(r['score']): (r['lo'], r['hi']) for r in conn.execute(
        "SELECT score, MIN(air) AS lo, MAX(air) AS hi FROM pg_neet_result WHERE exam_year = ? AND score = ANY(?) "
        "AND air IS NOT NULL GROUP BY score", (NEET_YEAR, scores)).fetchall()}
