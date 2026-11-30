"""Cutoff Explorer + Choice-List builder API for goocampus.in.
X-PG-Key for the explorer (read-only); + doctor Bearer token for choice lists.
(founder 2026-09-21)
"""
import re
import json
import logging
from flask import request, jsonify
from db import get_db
from pg_admin.routes.api import (_authorized, _bearer_token, _pg_user_by_token, smart_name_clause,
                                 HIDE_DNB, no_dnb_sql)
from pg_admin.data import entitlements
from pg_admin.data import fees as _FEES     # 2026-27 fees where verified, else 2025 (2026-11-11)

_PER_PAGE = 100
_NORMSQL = "btrim(regexp_replace(lower(c.institute), '[^a-z0-9]+', ' ', 'g'))"


def _page():
    try:
        return max(1, int(request.args.get('page', 1)))
    except Exception:
        return 1


def _fee_arg(name):
    """Integer rupee bound from the query string, or None."""
    try:
        v = request.args.get(name)
        return int(float(v)) if v not in (None, '') else None
    except (TypeError, ValueError):
        return None


def _deg_clause(dg):
    # DNB rows carry the signal in the COURSE name ("(NBEMS) …") as well as (sometimes) the
    # degree code, and degree_group was mislabeled 'other' for 2025 — so match NBEMS in the
    # course too, or degree_group=dnb, so the DNB filter isn't dead. The '%DNB%' stays the
    # bound param; NBEMS is a fixed literal (escaped by the ?->%s shim). (2026-09-25)
    # '%DNB%' stays a BOUND param (safe); NBEMS uses POSITION (no literal % — the db shim
    # doesn't escape %, which errored the cut-off explorer).
    if dg == 'dnb' and HIDE_DNB:              # DNB hidden from doctors (2026-10-08) → nothing
        return ("(UPPER(COALESCE(c.degree,'')) LIKE ? AND 1 = 0)", '%DNB%')
    if dg == 'dnb':
        return ("(UPPER(COALESCE(c.degree,'')) LIKE ? OR POSITION('NBEMS' IN UPPER(COALESCE(c.course,''))) > 0 "
                "OR LOWER(COALESCE(c.degree_group,'')) = 'dnb')", '%DNB%')
    if dg == 'mdms' or HIDE_DNB:              # no / unknown degree_group → still never DNB
        return ("(UPPER(COALESCE(c.degree,'')) NOT LIKE ? AND POSITION('NBEMS' IN UPPER(COALESCE(c.course,''))) = 0)", '%DNB%')
    return None, None


def _chance(rank, cr):
    """5-level banding. Reachable when the candidate's rank <= the seat's closing rank."""
    if not cr or not rank:
        return 'unknown'
    if rank <= cr * 0.5:
        return 'strong'
    if rank <= cr * 0.77:
        return 'high'
    if rank <= cr:
        return 'good'
    if rank <= cr * 1.18:
        return 'borderline'
    return 'verylow'


_DEG_PREFIX = re.compile(
    r'^\s*(MD|MS|M\.?Ch|DM|DNB|PG[- ]?Diploma(?:\s+in)?|Diploma(?:\s+in)?)\s*[-–:]?\s*', re.I)


def _spec_core(s):
    """'MD - Dermatology' -> 'Dermatology' for prefix-tolerant course matching."""
    return _DEG_PREFIX.sub('', s or '').strip()


# ── Cutoff Explorer (browse cut-offs by filter, NOT by rank) ─────────────────
def api_pg_cutoff_explorer():
    """GET /api/pg/cutoff-explorer?authority=&quota=&category=&state=&degree_group=&course=&q=&page=
    &branch=clinical|non_clinical (OPTIONAL, 2026-10-08 — absent → exactly as before)"""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    authority = (request.args.get('authority') or '').strip()
    quota = (request.args.get('quota') or '').strip()
    category = (request.args.get('category') or '').strip()
    state = (request.args.get('state') or '').strip()
    college_type = (request.args.get('college_type') or '').strip()
    course = (request.args.get('course') or '').strip()
    q = (request.args.get('q') or '').strip()
    dg = (request.args.get('degree_group') or '').strip()
    branch = (request.args.get('branch') or '').strip().lower()
    fee_min = _fee_arg('fee_min')
    fee_max = _fee_arg('fee_max')
    page = _page()
    conn = get_db()
    try:
        from pg_admin.data import specialty_groups as _SG
        from pg_admin.data import rank_bridge as _RB
        _RB.ensure_cols(conn)
        _sg_ctx = _SG.context(conn)
        where, params = ["COALESCE(c.is_reference,0)=0"], []
        dgc, dgp = _deg_clause(dg)
        if dgc:
            where.append(dgc); params.append(dgp)
        if branch in _SG.BRANCH_PARAMS:
            _bc = _SG.courses_in_branch(conn, None, branch, _sg_ctx) or []
            if _bc:
                where.append("c.course IN (" + ','.join(['?'] * len(_bc)) + ")"); params.extend(_bc)
            else:
                where.append("1 = 0")
        if authority:
            where.append("c.authority ILIKE ?"); params.append('%' + authority + '%')
        if quota:
            where.append("LOWER(TRIM(c.quota)) = LOWER(TRIM(?))"); params.append(quota)
        if category:
            where.append("LOWER(TRIM(c.category)) = LOWER(TRIM(?))"); params.append(category)
        if state:
            where.append("c.state ILIKE ?"); params.append('%' + state + '%')
        if college_type:
            where.append("c.institute_type ILIKE ?"); params.append('%' + college_type + '%')
        if course:
            frag, fp = smart_name_clause("c.course", course); where.append(frag); params.extend(fp)
        if q:
            frag, fp = smart_name_clause("c.institute", q)
            from pg_admin.data.clean_names import search_clause as _clean_search
            cf, cp = _clean_search(conn, "c.institute", q)   # + rows printed differently from the clean name (2026-11-30)
            where.append(f"({frag} OR {cf})" if cf else frag); params.extend(fp + cp)
        wsql = " WHERE " + " AND ".join(where)
        grp = (" GROUP BY c.institute, c.course, c.authority, c.quota, c.category, c.degree, "
               "c.state, c.institute_type, c.r1, c.r2, c.r3, c.r4, c.stray, c.closing_rank, "
               "c.r1_ai, c.r2_ai, c.r3_ai, c.r4_ai, c.stray_ai, c.closing_ai, c.rank_basis ")
        # Annual-fee bound — same fee source (pg_cutoffs.fee) and "real fee > 1" rule as
        # /api/pg/fees. Applied per grouped row via HAVING so total + pagination reflect it;
        # when a bound is set, rows with no real fee are dropped.
        eff, effy, fj = _FEES.eff_fee(conn), _FEES.eff_year(conn), _FEES.join_sql(conn)
        having, hparams = [], []
        if fee_min is not None or fee_max is not None:
            having.append(f"MAX({eff}) > 1")
            if fee_min is not None:
                having.append(f"MAX({eff}) >= ?"); hparams.append(fee_min)
            if fee_max is not None:
                having.append(f"MAX({eff}) <= ?"); hparams.append(fee_max)
        hsql = (" HAVING " + " AND ".join(having)) if having else ""
        if having:
            total = conn.execute(
                "SELECT COUNT(*) AS n FROM (SELECT 1 FROM pg_cutoffs c" + fj + wsql + grp + hsql + ") t",
                params + hparams).fetchone()['n']
        else:
            total = conn.execute("SELECT COUNT(*) AS n FROM pg_cutoffs c" + wsql, params).fetchone()['n']
        offset = (page - 1) * _PER_PAGE
        rows = conn.execute(
            "SELECT c.institute, c.course, c.authority, c.quota, c.category, c.degree, c.state, "
            "c.institute_type, "
            "c.r1, c.r2, c.r3, c.r4, c.stray, c.closing_rank, "
            "c.r1_ai, c.r2_ai, c.r3_ai, c.r4_ai, c.stray_ai, c.closing_ai, c.rank_basis, "
            f"MAX({eff}) AS fee, MAX({effy}) AS fee_year, MAX(a.master_id) AS pg_college_id"
            + _FEES.detail_sql(conn) + " "
            "FROM pg_cutoffs c "
            f"LEFT JOIN pg_college_alias a ON a.alias_key = {_NORMSQL}" + fj
            + wsql + grp + hsql +
            f" ORDER BY {_RB.ai_sql('closing_rank', 'c')} ASC NULLS LAST, c.institute ASC LIMIT ? OFFSET ?",
            params + hparams + [_PER_PAGE, offset]).fetchall()
        out = []
        _sg_cache = {}
        for r in rows:
            d = _RB.present(dict(r))           # All-India first + state rank for state-rank authorities
            _FEES.present(d)                   # fee float + fee_label (2026-27 / 2025) + fee_info breakup
            d['fee_period'] = 'year'                 # college fee is annual tuition (founder 2026-10-06)
            _c = d.get('course') or ''
            if _c not in _sg_cache:
                _sg_cache[_c] = _SG.public_group(_SG.group_of(_c, _sg_ctx))
            d['speciality_group'] = _sg_cache[_c]    # clinical | non_clinical | '' (2026-10-08)
            out.append(d)
        from pg_admin.data.clean_names import annotate as _clean_annotate
        _clean_annotate(conn, out, field='institute')   # college_id + college_clean (founder 2026-11-29)
    except Exception as e:
        logging.error("api_pg_cutoff_explorer: %s", e)
        conn.close()
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        try: conn.close()
        except Exception: pass
    pages = max(1, (total + _PER_PAGE - 1) // _PER_PAGE)
    return jsonify({'ok': True, 'rows': out, 'count': len(out), 'total': total,
                    'page': page, 'pages': pages, 'per_page': _PER_PAGE,
                    'branch': branch if branch in _SG.BRANCH_PARAMS else ''})


def api_pg_cutoff_summary():
    """GET /api/pg/cutoff-explorer/summary — one call per public cut-off page instead of ~26
    (speed audit 2026-10-09). Same rules as /api/pg/cutoff-explorer (closing rank as
    stored, no re-classification, DNB never returned, reference rows excluded).
      ?authority=<name>  → per COURSE   [{course, best_closing_rank, max_closing_rank, records}]
      ?course=<exact>    → per AUTHORITY [{authority, best_closing_rank, max_closing_rank, records}]
    Optional: degree_group (default mdms), state, quota, category, branch. best = lowest
    (most competitive) closing rank; max = highest (last admitted). Cached per worker."""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    authority = (request.args.get('authority') or '').strip()
    course = (request.args.get('course') or '').strip()
    if not authority and not course:
        return jsonify({'ok': False, 'error': 'authority or course is required'}), 400
    dg = (request.args.get('degree_group') or 'mdms').strip()
    state = (request.args.get('state') or '').strip()
    quota = (request.args.get('quota') or '').strip()
    category = (request.args.get('category') or '').strip()
    branch = (request.args.get('branch') or '').strip().lower()
    from pg_admin import perf
    conn = get_db()
    try:
        ck = ('cutsum', perf.cutoffs_version(conn), authority, course, dg, state, quota, category, branch)
        hit = perf.cache_get(ck)
        if hit is not None:
            return jsonify(hit)
        where, params = ["COALESCE(c.is_reference,0)=0"], []
        dgc, dgp = _deg_clause(dg)
        if dgc:
            where.append(dgc); params.append(dgp)
        if authority:
            where.append("c.authority ILIKE ?"); params.append('%' + authority + '%')
        if course:
            where.append("LOWER(TRIM(c.course)) = LOWER(TRIM(?))"); params.append(course)
        if state:
            where.append("c.state ILIKE ?"); params.append('%' + state + '%')
        if quota:
            where.append("LOWER(TRIM(c.quota)) = LOWER(TRIM(?))"); params.append(quota)
        if category:
            where.append("LOWER(TRIM(c.category)) = LOWER(TRIM(?))"); params.append(category)
        if branch:
            from pg_admin.data import specialty_groups as _SG
            if branch in _SG.BRANCH_PARAMS:
                _bc = _SG.courses_in_branch(conn, None, branch, _SG.context(conn)) or []
                if _bc:
                    where.append("c.course IN (" + ','.join(['?'] * len(_bc)) + ")"); params.extend(_bc)
                else:
                    where.append("1 = 0")
        by = 'c.course' if authority and not course else 'c.authority'
        label = 'course' if by == 'c.course' else 'authority'
        from pg_admin.data import rank_bridge as _RB
        _RB.ensure_cols(conn)
        _cl = _RB.ai_sql('closing_rank', 'c')    # All-India, so states compare like with like (2026-11-01)
        rows = conn.execute(
            f"SELECT {by} AS k, MIN({_cl}) AS best, MAX({_cl}) AS worst, COUNT(*) AS n "
            f"FROM pg_cutoffs c WHERE {' AND '.join(where)} AND COALESCE({by},'') <> '' "
            f"GROUP BY {by} ORDER BY MIN({_cl}) ASC NULLS LAST, {by} ASC", params).fetchall()
        out = {'ok': True, 'by': label, 'authority': authority, 'course': course, 'degree_group': dg,
               'rows': [{label: r['k'], 'best_closing_rank': r['best'], 'max_closing_rank': r['worst'],
                         'records': r['n']} for r in rows]}
        out['count'] = len(out['rows'])
        perf.cache_set(ck, out, ttl=1800)
        return jsonify(out)
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_pg_cutoff_summary: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def api_pg_cutoff_facets():
    """GET /api/pg/cutoff-explorer/facets → distinct authorities/quotas/categories/states."""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    conn = get_db()
    out = {'ok': True, 'authorities': [], 'quotas': [], 'categories': [], 'states': [],
           'college_types': [],
           'branches': [{'value': 'clinical', 'label': 'Clinical'},
                        {'value': 'non_clinical', 'label': 'Non-clinical'}]}
    nodnb = (" AND " + no_dnb_sql()) if HIDE_DNB else ""
    try:
        def distinct(col):
            return [r[col] for r in conn.execute(
                f"SELECT DISTINCT {col} FROM pg_cutoffs WHERE COALESCE({col},'')<>'' "
                f"AND COALESCE(is_reference,0)=0{nodnb} ORDER BY {col}").fetchall()]
        out['authorities'] = distinct('authority')
        out['quotas'] = distinct('quota')
        out['categories'] = distinct('category')
        out['states'] = distinct('state')
        out['college_types'] = distinct('institute_type')
    except Exception as e:
        logging.error("api_pg_cutoff_facets: %s", e)
    finally:
        conn.close()
    return jsonify(out)


# ── Choice-List builder (doctor Bearer required) ─────────────────────────────
def _user(conn):
    tok = _bearer_token()
    if not tok:
        return None
    try:
        return _pg_user_by_token(conn, tok)
    except Exception:
        return None


def _plan_has(conn, user_id, feature_code):
    """True if the doctor's effective plan includes this feature. Reads the editable
    Plan Features matrix (pg_plan_features); if the matrix has NO entry for this
    feature (e.g. the one-time seed didn't run), falls back to a sensible default by
    plan tier so a paid plan still unlocks the right things."""
    try:
        plan, _sub = entitlements.effective_plan(conn, user_id)
        if not plan:
            return False
        fm = entitlements.plan_feature_map(conn, plan['id'])
        v = fm.get(feature_code)
        if v is not None:                       # explicit matrix value wins (on OR off)
            return (v.get('value_type') or 'off') != 'off'
        # no explicit mapping → default by plan tier
        code = (plan.get('code') or '').lower()
        paid = any(t in code for t in ('starter', 'standard', 'premium'))
        premium = 'premium' in code
        if feature_code == 'dash_all_states':
            return premium
        if feature_code == 'dash_choice_list':
            return paid
        if feature_code == 'dash_news_follow':
            return paid
        if feature_code == 'dash_cutoff_explorer':
            return True
        return False
    except Exception:
        return False


def _plan_label(conn, user_id):
    try:
        plan, _sub = entitlements.effective_plan(conn, user_id)
        return (plan or {}).get('name') or 'Free'
    except Exception:
        return 'Free'


def _choice_gate(conn, uid, scope, state='', owner='client'):
    """Return an error message if this doctor can't create this set, else None.
    FREE tier: ONE home-state list only — self-build (predictor + manual), no auto-generate,
    no All-India/MCC, and the GooCampus team can't edit it.
    PAID (dash_choice_list): MCC + any LOCKED state (home / plan-allowed other), auto-built."""
    paid = _plan_has(conn, uid, 'dash_choice_list')
    # Only count lists of the same owner — a GooCampus-team list never uses up the
    # doctor's own MCC / home-state slot (and vice versa).
    counts = {r['scope']: r['n'] for r in conn.execute(
        "SELECT scope, COUNT(*) AS n FROM pg_choice_sets WHERE user_id = ? "
        "AND COALESCE(owner,'client') = ? AND COALESCE(list_kind,'') = '' GROUP BY scope",
        [uid, owner]).fetchall()}
    states = _doctor_states(conn, uid)
    home = next((s['state'] for s in states if s['role'] == 'home'), None)
    locked = {s['state'].strip().lower() for s in states}
    if scope == 'mcc':
        if not paid:
            return 'The All-India / MCC choice list is a paid feature. On the Free plan you can build a choice list for your home state.'
        if counts.get('mcc', 0) >= 1:
            return 'You already have an MCC (All-India) choice set.'
        return None
    if scope == 'state':
        if not state or state.strip().lower() not in locked:
            return 'Set this state as your home/other state before building its choice list.'
        if not paid:
            if not home or state.strip().lower() != home.strip().lower():
                return 'On the Free plan you can build a choice list for your home state only.'
            if counts.get('state', 0) >= 1:
                return 'You already have your home-state choice list. Upgrade to add more states or the All-India list.'
        return None
    return None


def _entitlement_ctx(conn, uid):
    """The doctor's current choice-list entitlement, cached for out-of-plan checks."""
    _home_ok, max_other = _state_limits(conn, uid)
    home = next((s['state'] for s in _doctor_states(conn, uid) if s['role'] == 'home'), None)
    return {'paid': _plan_has(conn, uid, 'dash_choice_list'),
            'max_other': max_other, 'home_l': (home or '').strip().lower()}


def _set_out_of_plan(conn, uid, s, ctx=None):
    """Is this set outside what the doctor's CURRENT plan covers? (downgrade lock — the set
    is kept but becomes view-only; never deleted). MCC needs paid; a non-home state needs an
    allowed 'other' slot; home-state + in-limit sets stay in-plan."""
    ctx = ctx or _entitlement_ctx(conn, uid)
    scope = (s.get('scope') or '').strip().lower()
    st = (s.get('state') or '').strip().lower()
    if scope == 'mcc':
        return not ctx['paid']
    if scope == 'state':
        if st and st == ctx['home_l']:
            return False
        if ctx['max_other'] is None:       # premium: any state
            return False
        if ctx['max_other'] == 0:          # free / starter: home only
            return True
        # standard etc.: the earliest N non-home state sets stay in-plan, the rest lock
        others = [r['id'] for r in conn.execute(
            "SELECT id FROM pg_choice_sets WHERE user_id = ? AND LOWER(scope) = 'state' "
            "AND COALESCE(owner,'client') = 'client' "
            "AND LOWER(COALESCE(state,'')) <> ? ORDER BY id", [uid, ctx['home_l']]).fetchall()]
        try:
            rank = others.index(s['id'])
        except ValueError:
            rank = len(others)
        return rank >= ctx['max_other']
    return False


def api_pg_choice_entitlement():
    """GET /api/pg/choice-entitlement → what the doctor's plan unlocks for choice lists."""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    conn = get_db()
    try:
        user = _user(conn)
        if not user:
            return jsonify({'ok': False, 'error': 'no_token'}), 401
        paid = _plan_has(conn, user['id'], 'dash_choice_list')
        home_ok, max_other = _state_limits(conn, user['id'])
        states = _doctor_states(conn, user['id'])
        home = next((s['state'] for s in states if s['role'] == 'home'), None)
        return jsonify({'ok': True, 'plan': _plan_label(conn, user['id']),
                        'tier': ('paid' if paid else 'free'),
                        'can_build': True,               # everyone can build at least a home-state list
                        'manual_build': True,            # everyone can add colleges manually (predictor/cut-off)
                        'auto_generate': paid,           # FREE self-builds (predictor + manual); no auto-build
                        'auto_build': paid,              # alias for the website: false=manual-only (Free), true=auto (Starter+)
                        'team_editable': paid,           # FREE list is theirs — team is view-only
                        'mcc': paid,
                        'home_only': (not paid),
                        'state': ('any' if max_other is None else 'home'),
                        'home_state': home,
                        'locked_states': [s['state'] for s in states],
                        'allowed_other_states': ('any' if max_other is None else max_other),
                        'cutoff_explorer': _plan_has(conn, user['id'], 'dash_cutoff_explorer'),
                        'message': ('' if paid else 'Free plan: build a home-state choice list yourself (add from the predictor or manually). Upgrade for auto-build, more states and GooCampus team support.')})
    finally:
        conn.close()


_ROUND_CAP = 200   # max colleges auto-seeded per round sheet


def _generate_round(conn, set_id, rnd, authority, dg, specialties, quota_cats, rank, floor=True):
    """Fill one round sheet from the cut-offs, honouring specialties[] + quota_categories[].
    Reach is filtered IN SQL (HAVING) so the cap keeps reachable colleges, not the most
    competitive unreachable ones. Ordered by specialty preference, then closing rank."""
    from pg_admin.data import rank_bridge as _RB
    _RB.ensure_cols(conn)
    col = {1: 'r1', 2: 'r2', 3: 'r3'}[rnd]
    # the ALL-INDIA closing rank of that round (Tamil Nadu's state ranks converted — founder 2026-11-01)
    ai = _RB.ai_sql(col, 'c')
    where, params = [f"{ai} IS NOT NULL", "COALESCE(c.is_reference,0)=0"], []
    dgc, dgp = _deg_clause(dg)
    if dgc:
        where.append(dgc); params.append(dgp)
    if authority:
        where.append("c.authority ILIKE ?"); params.append('%' + authority + '%')
    # specialties[] → OR of (exact course OR contains the core keyword)
    if specialties:
        ors = []
        for sp in specialties:
            ors.append("(LOWER(TRIM(c.course)) = LOWER(TRIM(?)) OR c.course ILIKE ?)")
            params.extend([sp, '%' + _spec_core(sp) + '%'])
        where.append("(" + " OR ".join(ors) + ")")
    # quota_categories[] → OR of (quota match AND category IN (...))
    if quota_cats:
        qors = []
        for pair in quota_cats:
            qv = (pair.get('quota') or '').strip()
            cats = [c for c in (pair.get('categories') or []) if (c or '').strip()]
            if not qv or not cats:
                continue
            ph = ','.join(['LOWER(TRIM(?))'] * len(cats))
            qors.append(f"(LOWER(TRIM(c.quota)) = LOWER(TRIM(?)) AND LOWER(TRIM(c.category)) IN ({ph}))")
            params.append(qv); params.extend(cats)
        if qors:
            where.append("(" + " OR ".join(qors) + ")")
    # reach floor IN SQL: keep seats the candidate can plausibly enter (down to a try-luck stretch)
    having = ""
    if rank and floor:      # floor=False → full list: every college, even ones above the doctor's rank
        having = f" HAVING MIN({ai}) >= ?"
        floor_val = int(rank * 0.7)
    rows = conn.execute(
        f"SELECT c.institute, c.course, c.quota, c.category, MIN({ai}) AS cr, "
        f"MAX(a.master_id) AS master_id, MAX({_FEES.eff_fee(conn)}) AS fee "
        "FROM pg_cutoffs c "
        f"LEFT JOIN pg_college_alias a ON a.alias_key = {_NORMSQL} " + _FEES.join_sql(conn) +
        "WHERE " + " AND ".join(where) +
        " GROUP BY c.institute, c.course, c.quota, c.category" + having,
        params + ([floor_val] if (rank and floor) else [])).fetchall()
    # specialty preference index for ordering
    cores = [(_spec_core(sp).lower(), i) for i, sp in enumerate(specialties or [])]

    def _spec_idx(course):
        cl = (course or '').lower()
        for core, i in cores:
            if core and core in cl:
                return i
        return len(cores)
    ordered = sorted([dict(r) for r in rows],
                     key=lambda r: (_spec_idx(r['course']), r['cr'] if r['cr'] is not None else 10**9))
    items = []
    for pos, r in enumerate(ordered[:(_ROUND_CAP if floor else 1000)], start=1):
        items.append([set_id, rnd, pos, r['master_id'], r['institute'], r['course'],
                      r['quota'], r['category'], r['cr'], _chance(rank, r['cr']),
                      r['fee'], 'INR', 'predicted'])
    if items:
        conn.execute_batch(
            "INSERT INTO pg_choice_items (set_id, round, position, master_id, institute, course, "
            "quota, category, closing_rank, chance, fee, currency, source) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", items, page_size=500)


def api_pg_choice_sets():
    """GET → the doctor's choice sets;  POST {label,scope,authority,degree_group,state,quota,category,rank}
    → create + auto-generate the 3 round sheets."""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    conn = get_db()
    try:
        user = _user(conn)
        if not user:
            return jsonify({'ok': False, 'error': 'no_token'}), 401
        uid = user['id']
        if request.method == 'GET':
            sets = [dict(r) for r in conn.execute(
                "SELECT s.*, (SELECT COUNT(*) FROM pg_choice_items i WHERE i.set_id=s.id) AS n_items "
                "FROM pg_choice_sets s WHERE s.user_id = ? ORDER BY s.id DESC", [uid]).fetchall()]
            # Downgrade lock: mark sets the CURRENT plan no longer covers as view-only.
            ctx = _entitlement_ctx(conn, uid)
            from pg_admin.data import choice_log as _clog
            for s in sets:
                s['out_of_plan'] = _set_out_of_plan(conn, uid, s, ctx)
                if (s.get('owner') or 'client') == 'team':
                    s['needs_ack'] = _clog.ack_state(s)
                    s['disclaimer'] = _clog.DISCLAIMER
            return jsonify({'ok': True, 'sets': sets})
        body = request.get_json(silent=True) or {}
        scope = (body.get('scope') or 'mcc').strip()
        gate = _choice_gate(conn, uid, scope, (body.get('state') or '').strip())
        if gate:
            return jsonify({'ok': False, 'error': 'not_entitled', 'message': gate}), 403
        try:
            rank = int(body.get('rank'))
        except (TypeError, ValueError):
            rank = None
        authority = (body.get('authority') or '').strip()
        dg = (body.get('degree_group') or 'mdms').strip()
        quota = (body.get('quota') or '').strip()
        category = (body.get('category') or '').strip()
        specialties = [s for s in (body.get('specialties') or []) if (s or '').strip()]
        quota_cats = body.get('quota_categories') or []
        if not quota_cats and quota:                       # legacy fallback → one pair
            quota_cats = [{'quota': quota, 'categories': [category] if category else []}]
        sid = conn.execute(
            "INSERT INTO pg_choice_sets (user_id, label, scope, authority, degree_group, state, "
            "quota, category, rank, specialties, quota_categories) VALUES (?,?,?,?,?,?,?,?,?,?,?) RETURNING id",
            [uid, (body.get('label') or '').strip(), scope, authority, dg,
             (body.get('state') or '').strip(), quota, category, rank,
             json.dumps(specialties), json.dumps(quota_cats)]).fetchone()['id']
        # PAID tiers auto-build the round sheets — UNLESS the client asked for a manual
        # (empty) set via body auto:false. FREE is always manual (add from predictor /
        # manually), so its rounds stay empty regardless.
        if (body.get('auto') is not False) and _plan_has(conn, uid, 'dash_choice_list'):
            for rnd in (1, 2, 3):
                _generate_round(conn, sid, rnd, authority, dg, specialties, quota_cats, rank)
        conn.commit()
        return jsonify({'ok': True, 'set_id': sid})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_pg_choice_sets: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def api_pg_choice_set(set_id):
    """GET → set + its 3 round sheets;  DELETE → remove the whole set."""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    conn = get_db()
    try:
        user = _user(conn)
        if not user:
            return jsonify({'ok': False, 'error': 'no_token'}), 401
        s = conn.execute("SELECT * FROM pg_choice_sets WHERE id = ? AND user_id = ?",
                         [set_id, user['id']]).fetchone()
        if not s:
            return jsonify({'ok': False, 'error': 'not_found'}), 404
        if request.method == 'DELETE':
            if (dict(s).get('owner') or 'client') == 'team':
                return jsonify({'ok': False, 'error': 'team_list',
                                'message': 'A list prepared by the GooCampus team cannot be deleted — '
                                           'you can still edit it, or build your own list.'}), 403
            conn.execute("DELETE FROM pg_choice_items WHERE set_id = ?", [set_id])
            conn.execute("DELETE FROM pg_choice_sets WHERE id = ?", [set_id])
            conn.commit()
            return jsonify({'ok': True, 'deleted': True})
        items = [dict(r) for r in conn.execute(
            "SELECT * FROM pg_choice_items WHERE set_id = ? ORDER BY round, position, id",
            [set_id]).fetchall()]
        live_fees(conn, items)
        from pg_admin.data.clean_names import annotate as _clean_annotate
        _clean_annotate(conn, items, field='institute')  # college_id + college_clean (founder 2026-11-29)
        rounds = {1: [], 2: [], 3: []}
        for it in items:
            rounds.setdefault(it['round'], []).append(it)
        sset = dict(s)
        for k, default in (('specialties', []), ('quota_categories', [])):
            try:
                sset[k] = json.loads(sset.get(k) or '[]')
            except Exception:
                sset[k] = default
        if (sset.get('owner') or 'client') == 'team':
            from pg_admin.data import choice_log as _clog
            sset['needs_ack'] = _clog.ack_state(sset)
            sset['disclaimer'] = _clog.DISCLAIMER
            for k in ('client_ack_at', 'team_edited_at', 'client_edited_at'):
                if sset.get(k):
                    sset[k] = str(sset[k])[:16]
        return jsonify({'ok': True, 'set': sset, 'rounds': rounds})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_pg_choice_set: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def _seat_key(institute, course, quota, category):
    n = lambda v: ' '.join(str(v or '').lower().split())
    return (n(institute), n(course), n(quota), n(category))


def live_fees(conn, items):
    """Overlay each saved choice item's fee with the CURRENT fee from the cut-off data
    (founder 2026-10-08), so a corrected fee upload shows on every saved list at once.
    Read-time only — the stored snapshot is never rewritten. A seat no longer in the data
    keeps its saved fee. Sets item['fee_period'] = 'year'."""
    if not items:
        return items
    insts = sorted({(it.get('institute') or '').strip() for it in items if it.get('institute')})
    live = {}
    if insts:
        try:
            ph = ','.join(['?'] * len(insts))
            eff, effy = _FEES.eff_fee(conn), _FEES.eff_year(conn)
            for r in conn.execute(
                    f"SELECT c.institute, c.course, c.quota, c.category, MAX({eff}) AS fee, MAX({effy}) AS fee_year"
                    + _FEES.detail_sql(conn) + " FROM pg_cutoffs c" + _FEES.join_sql(conn) +
                    f" WHERE COALESCE(c.is_reference,0)=0 AND TRIM(c.institute) IN ({ph}) "
                    "GROUP BY c.institute, c.course, c.quota, c.category", insts).fetchall():
                live[_seat_key(r['institute'], r['course'], r['quota'], r['category'])] = dict(r)
        except Exception as e:
            logging.warning("live_fees: %s", e)
            try: conn.rollback()
            except Exception: pass
            live = {}
    for it in items:
        k = _seat_key(it.get('institute'), it.get('course'), it.get('quota'), it.get('category'))
        if k in live:
            lv = live[k]
            it['fee'], it['fee_year'] = lv['fee'], lv['fee_year']
            for c in _FEES.DETAIL:
                it['fee_' + c] = lv.get('fee_' + c)
        _FEES.present(it)                       # fee float + fee_label + fee_info (2026-27 breakup)
        it['fee_period'] = 'year'
    return items


def api_pg_choice_items(set_id):
    """POST {round, institute, course, quota, category, master_id, closing_rank} → manual add."""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    conn = get_db()
    try:
        user = _user(conn)
        if not user:
            return jsonify({'ok': False, 'error': 'no_token'}), 401
        s = conn.execute("SELECT id, rank, scope, state, COALESCE(owner,'client') AS owner "
                         "FROM pg_choice_sets WHERE id = ? AND user_id = ?",
                         [set_id, user['id']]).fetchone()
        if not s:
            return jsonify({'ok': False, 'error': 'not_found'}), 404
        if _set_out_of_plan(conn, user['id'], dict(s)):
            return jsonify({'ok': False, 'error': 'not_entitled',
                            'message': 'This choice list is view-only on your current plan. Upgrade to edit it.'}), 403
        body = request.get_json(silent=True) or {}
        try:
            rnd = int(body.get('round'))
            assert rnd in (1, 2, 3)
        except Exception:
            return jsonify({'ok': False, 'error': 'round 1|2|3 required'}), 400
        cr = body.get('closing_rank')
        try: cr = int(cr) if cr not in (None, '') else None
        except (TypeError, ValueError): cr = None
        nextpos = (conn.execute("SELECT COALESCE(MAX(position),0)+1 AS p FROM pg_choice_items "
                                "WHERE set_id=? AND round=?", [set_id, rnd]).fetchone()['p'])
        conn.execute(
            "INSERT INTO pg_choice_items (set_id, round, position, master_id, institute, course, "
            "quota, category, closing_rank, chance, source) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            [set_id, rnd, nextpos, body.get('master_id'), (body.get('institute') or '').strip(),
             (body.get('course') or '').strip(), (body.get('quota') or '').strip(),
             (body.get('category') or '').strip(), cr,
             'new' if body.get('is_new') else _chance(s['rank'], cr),
             'seatmatrix' if body.get('is_new') else 'manual'])
        if s['owner'] == 'team':   # doctor changed a GooCampus-team list → record exactly what
            _team_list_edit(conn, set_id, user, 'add', rnd=rnd, to_pos=nextpos, item={
                'institute': (body.get('institute') or '').strip(), 'course': (body.get('course') or '').strip(),
                'quota': (body.get('quota') or '').strip(), 'category': (body.get('category') or '').strip()})
        conn.commit()
        return jsonify({'ok': True})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_pg_choice_items: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def api_pg_choice_item_delete(item_id):
    """DELETE /api/pg/choice-items/<item_id> (must belong to the doctor's set)."""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    conn = get_db()
    try:
        user = _user(conn)
        if not user:
            return jsonify({'ok': False, 'error': 'no_token'}), 401
        # Find the owning set (must be the doctor's) and block edits on a view-only set.
        srow = conn.execute(
            "SELECT s.id, s.scope, s.state, COALESCE(s.owner,'client') AS owner, i.round, i.position, "
            "i.institute, i.course, i.quota, i.category FROM pg_choice_sets s "
            "JOIN pg_choice_items i ON i.set_id = s.id "
            "WHERE i.id = ? AND s.user_id = ?", [item_id, user['id']]).fetchone()
        if not srow:
            return jsonify({'ok': False, 'error': 'not_found'}), 404
        if _set_out_of_plan(conn, user['id'], dict(srow)):
            return jsonify({'ok': False, 'error': 'not_entitled',
                            'message': 'This choice list is view-only on your current plan. Upgrade to edit it.'}), 403
        if srow['owner'] == 'team':
            _team_list_edit(conn, srow['id'], user, 'remove', item=dict(srow), from_pos=srow['position'])
        conn.execute("DELETE FROM pg_choice_items WHERE id = ? AND set_id = ?",
                     [item_id, srow['id']])
        conn.commit()
        return jsonify({'ok': True})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_pg_choice_item_delete: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def api_pg_choice_reorder(set_id):
    """POST {round, ordered_item_ids:[...]} → set positions for a round sheet."""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    conn = get_db()
    try:
        user = _user(conn)
        if not user:
            return jsonify({'ok': False, 'error': 'no_token'}), 401
        s = conn.execute("SELECT id, scope, state, COALESCE(owner,'client') AS owner "
                         "FROM pg_choice_sets WHERE id=? AND user_id=?",
                         [set_id, user['id']]).fetchone()
        if not s:
            return jsonify({'ok': False, 'error': 'not_found'}), 404
        if _set_out_of_plan(conn, user['id'], dict(s)):
            return jsonify({'ok': False, 'error': 'not_entitled',
                            'message': 'This choice list is view-only on your current plan. Upgrade to edit it.'}), 403
        body = request.get_json(silent=True) or {}
        ids = body.get('ordered_item_ids') or []
        _rounds_before = {}
        if s['owner'] == 'team':
            from pg_admin.data import choice_log as _clog
            _ids = [int(i) for i in ids if str(i).isdigit()]
            if _ids:
                _ph = ','.join(['?'] * len(_ids))
                for r in conn.execute(f"SELECT DISTINCT round FROM pg_choice_items WHERE set_id = ? "
                                      f"AND id IN ({_ph})", [set_id] + _ids).fetchall():
                    _rounds_before[r['round']] = _clog.round_order(conn, set_id, r['round'])
        pos = 0
        for iid in ids:
            pos += 1
            conn.execute("UPDATE pg_choice_items SET position = ? WHERE id = ? AND set_id = ?",
                         [pos, iid, set_id])
        for rnd, before in _rounds_before.items():
            from pg_admin.data import choice_log as _clog
            after = _clog.round_order(conn, set_id, rnd)
            if [r['id'] for r in before] != [r['id'] for r in after]:
                _team_list_edit(conn, set_id, user, 'reorder', rnd=rnd, detail=_clog.order_detail(before, after))
        conn.commit()
        return jsonify({'ok': True})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_pg_choice_reorder: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


# ── Doctor's locked states (home + plan-allowed extras) ──────────────────────
def _state_limits(conn, uid):
    """home_ok = may set a HOME state (everyone, incl. Free — for the home-state list).
    max_other = extra states beyond home: None (unlimited) | 1 | 0, from dash_all_states /
    dash_extra_state (paid tiers only)."""
    home_ok = True
    if _plan_has(conn, uid, 'dash_all_states'):
        max_other = None
    elif _plan_has(conn, uid, 'dash_extra_state'):
        max_other = 1
    else:
        max_other = 0
    return home_ok, max_other


def _doctor_states(conn, uid):
    return [dict(r) for r in conn.execute(
        "SELECT state, role, locked FROM pg_doctor_states WHERE user_id = ? ORDER BY "
        "CASE role WHEN 'home' THEN 0 ELSE 1 END, id", [uid]).fetchall()]


def api_pg_my_states():
    """/api/pg/my-states  (X-PG-Key + doctor Bearer)
       GET → { states:[{state,role,locked}], home, allowed_other, can_add_other }
       POST { state, role:'home'|'other' } → set + lock (home once; 'other' up to plan limit)."""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    conn = get_db()
    try:
        user = _user(conn)
        if not user:
            return jsonify({'ok': False, 'error': 'no_token'}), 401
        uid = user['id']
        home_ok, max_other = _state_limits(conn, uid)

        def _payload():
            states = _doctor_states(conn, uid)
            home = next((s['state'] for s in states if s['role'] == 'home'), None)
            others = [s for s in states if s['role'] == 'other']
            can_add_other = home_ok and (max_other is None or len(others) < max_other)
            return {'ok': True, 'states': states, 'home': home,
                    'allowed_other': ('any' if max_other is None else max_other),
                    'can_add_other': can_add_other, 'can_set_home': home_ok and not home}

        if request.method == 'GET':
            return jsonify(_payload())

        if request.method == 'DELETE':
            # Remove a NON-home state (add/remove at will — Premium etc.). The home/domicile
            # state is fixed and can never be removed. (founder 2026-09-25)
            dstate = (request.args.get('state')
                      or (request.get_json(silent=True) or {}).get('state') or '').strip()
            if not dstate:
                return jsonify({'ok': False, 'error': 'state required'}), 400
            row = conn.execute("SELECT id, role FROM pg_doctor_states WHERE user_id = ? "
                               "AND LOWER(state) = LOWER(?) ORDER BY id LIMIT 1",
                               [uid, dstate]).fetchone()
            if not row:
                return jsonify(_payload())          # already gone — idempotent
            if (row['role'] or '') == 'home':
                return jsonify({'ok': False, 'error': 'home_fixed',
                                'message': 'Your home / domicile state is fixed and cannot be removed.'}), 403
            conn.execute("DELETE FROM pg_doctor_states WHERE id = ?", [row['id']])
            conn.commit()
            return jsonify(_payload())

        body = request.get_json(silent=True) or {}
        state = (body.get('state') or '').strip()
        role = (body.get('role') or 'other').strip()
        if not state:
            return jsonify({'ok': False, 'error': 'state required'}), 400
        if not home_ok:
            return jsonify({'ok': False, 'error': 'not_entitled',
                            'message': 'Upgrade to set your counselling states.'}), 403
        existing = _doctor_states(conn, uid)
        if role == 'home':
            if any(s['role'] == 'home' for s in existing):
                return jsonify({'ok': False, 'error': 'home_locked',
                                'message': 'Home state is already set and locked.'}), 409
        else:
            others = [s for s in existing if s['role'] == 'other']
            if max_other is not None and len(others) >= max_other:
                msg = ('Your plan does not include extra states.' if max_other == 0
                       else 'You have used your extra-state allowance. Upgrade for more.')
                return jsonify({'ok': False, 'error': 'limit', 'message': msg}), 403
        if any(s['state'].strip().lower() == state.lower() for s in existing):
            return jsonify({'ok': True, 'already': True})   # idempotent
        # Home is locked (fixed domicile); 'other' states are removable at will.
        _is_home = (role == 'home')
        conn.execute("INSERT INTO pg_doctor_states (user_id, state, role, locked) VALUES (?,?,?,?)",
                     [uid, state, 'home' if _is_home else 'other', 1 if _is_home else 0])
        conn.commit()
        return jsonify(_payload())
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_pg_my_states: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def _team_list_edit(conn, set_id, user, action, **kw):
    """The doctor changed a GooCampus-team list: log exactly what + stamp client_edited_at."""
    from pg_admin.data import choice_log as _clog
    _clog.ensure_choice_log(conn)
    _clog.log(conn, set_id, action, 'client', (user.get('name') or '').strip(), user_id=user['id'], **kw)
    conn.execute("UPDATE pg_choice_sets SET client_edited_at = CURRENT_TIMESTAMP WHERE id = ?", [set_id])


def api_pg_choice_acknowledge(set_id):
    """POST /api/pg/choice-sets/<id>/acknowledge — the doctor confirms they have read the
    'suggestion only — final decision is yours' note on a GooCampus-team list."""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    from pg_admin.data import choice_log as _clog
    conn = get_db()
    try:
        user = _user(conn)
        if not user:
            return jsonify({'ok': False, 'error': 'no_token'}), 401
        _clog.ensure_choice_log(conn)
        s = conn.execute("SELECT id, COALESCE(owner,'client') AS owner FROM pg_choice_sets "
                         "WHERE id = ? AND user_id = ?", [set_id, user['id']]).fetchone()
        if not s:
            return jsonify({'ok': False, 'error': 'not_found'}), 404
        if s['owner'] != 'team':
            return jsonify({'ok': True, 'not_needed': True})
        conn.execute("UPDATE pg_choice_sets SET client_ack_at = CURRENT_TIMESTAMP, client_ack_version = ? "
                     "WHERE id = ?", [_clog.DISCLAIMER_VERSION, set_id])
        _clog.log(conn, set_id, 'acknowledge', 'client', (user.get('name') or '').strip(),
                  user_id=user['id'], detail=_clog.DISCLAIMER)
        conn.commit()
        return jsonify({'ok': True, 'acknowledged': True})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_pg_choice_acknowledge: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()
