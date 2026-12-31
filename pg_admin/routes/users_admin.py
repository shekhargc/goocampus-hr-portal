"""Registered Doctors admin — who has signed up on goocampus.in, and what they get.

pg_users fills up on its own (first WhatsApp-OTP login IS the signup) but until now
there was no screen to see any of it. This is that screen: search, filter by free vs
paid, open a profile, grant or extend a plan, and see exactly what they have used.

Granting a plan from here is deliberate and permanent-looking: it writes a real
pg_subscriptions row with source='admin_grant', so a comped account is visible in
the same reports as a paid one and can never be mistaken for revenue.
"""
import logging
from datetime import datetime, timedelta
from flask import render_template, request, redirect, url_for, flash, abort, session
from db import get_db
from core.auth import login_required
from core.users import get_user
from pg_admin.data import entitlements

_PER_PAGE = 50
_PERIOD_DAYS = {'monthly': 30, 'quarterly': 90, 'half_yearly': 182, 'yearly': 365}

# Canonical 28 states + 8 UTs — the SAME set the goocampus.in home-state dropdown uses,
# so the team picks from a fixed list (no free-typed / mis-spelt states). Mirrors
# app._CANONICAL_STATES; lazily imported with a local fallback so boot order can't break
# the page. (founder 2026-09-25 — make the admin state field a dropdown)
_STATES_FALLBACK = [
    'Andhra Pradesh', 'Arunachal Pradesh', 'Assam', 'Bihar', 'Chhattisgarh', 'Goa',
    'Gujarat', 'Haryana', 'Himachal Pradesh', 'Jharkhand', 'Karnataka', 'Kerala',
    'Madhya Pradesh', 'Maharashtra', 'Manipur', 'Meghalaya', 'Mizoram', 'Nagaland',
    'Odisha', 'Punjab', 'Rajasthan', 'Sikkim', 'Tamil Nadu', 'Telangana', 'Tripura',
    'Uttar Pradesh', 'Uttarakhand', 'West Bengal', 'Andaman and Nicobar Islands',
    'Chandigarh', 'Dadra and Nagar Haveli and Daman and Diu', 'Delhi',
    'Jammu and Kashmir', 'Ladakh', 'Lakshadweep', 'Puducherry',
]


def _canonical_states():
    try:
        from app import _CANONICAL_STATES
        return list(_CANONICAL_STATES) or list(_STATES_FALLBACK)
    except Exception:
        return list(_STATES_FALLBACK)


def _require_admin():
    user = get_user()
    if not user or not user.get('is_admin'):
        return None
    return user


def _require_users_section(action='view'):
    """Admin OR an employee granted goocampus.in → 'Registered Doctors'. Returns the
    user dict or None. This is what makes the Access Master grant actually take effect
    for this section; every OTHER pg_admin section keeps its admin-only _require_admin()
    so a granted employee still can't reach PGCP/plans/coupons. (founder 2026-09-28)"""
    user = get_user()
    if not user:
        return None
    if user.get('is_admin'):
        return user
    try:
        from app import has_section_permission
        if has_section_permission(user, 'goocampus_in', 'users', action):
            return user
    except Exception:
        pass
    return None


def _si_options():
    from pg_admin.data import speciality_interest as _SI
    return _SI.OPTIONS


def _int_or_none(raw):
    raw = (str(raw) if raw is not None else '').strip()
    if raw == '':
        return None
    try:
        return int(float(raw))
    except Exception:
        return None


def _m10_sql(col):
    """SQL: last-10 digits of a phone column (non-digits stripped). No % / ? so it is
    shim-safe. Last-10 is the only stable cross-table key for a doctor's mobile."""
    return f"RIGHT(regexp_replace(COALESCE({col},''),'[^0-9]','','g'),10)"


# Doctor category (mutually exclusive, priority team > internal > paid > free):
#   team     = mobile matches an ACTIVE employee — staff given a plan to use the product
#   internal = a non-cancelled PGCP invitation marked client_type='internal' (comped)
#   paid     = an active PAID subscription — a real paying/external client
#   free     = none of the above
# So a staff/comped account is never counted as paying revenue.
_CATEGORY_LABELS = {'team': 'Team', 'internal': 'Internal', 'paid': 'Paid', 'free': 'Free'}


def _allotted_sql(ualias='u'):
    """SQL: the doctor has at least one seat allotment matched on their All-India rank (MCC's rank; every state
    list's rank_ai) that nobody marked 'not me'. Param-less. Same rule as pg_admin.allotments.for_users."""
    notme = (f"NOT EXISTS (SELECT 1 FROM pg_allotment_marks m WHERE m.user_id = {ualias}.id "
             f"AND m.authority_code = r.authority_code AND m.academic_year = r.academic_year AND m.round = r.round "
             f"AND m.verdict = 'not_me')")
    live = ("JOIN pg_results_source s ON s.authority_code = r.authority_code AND s.academic_year = r.academic_year "
            "AND s.round = r.round AND COALESCE(s.is_hidden,0) = 0")
    return (f"EXISTS (SELECT 1 FROM pg_results r {live} WHERE {ualias}.neet_pg_rank > 0 AND "
            f"(CASE WHEN r.authority_code = 'mcc' THEN r.rank ELSE r.rank_ai END) = {ualias}.neet_pg_rank AND {notme})")


def _category_case(ualias='u'):
    um = _m10_sql(f"{ualias}.mobile")
    # Team = an EXPLICIT staff flag the founder sets via the "add employees" flow —
    # NOT an auto mobile match. Everyone else (self-signup, invited, internal client)
    # is a doctor and keeps 'Dr.'. Read the flag via to_jsonb so a not-yet-added
    # column returns NULL -> 0 (cold-start safe).
    is_team = f"COALESCE((to_jsonb({ualias})->>'is_team_member')::int, 0) = 1"
    is_internal = (
        f"({um} <> '' AND EXISTS (SELECT 1 FROM pg_pgcp_invitations i "
        f"WHERE i.status <> 'cancelled' AND i.client_type='internal' "
        f"AND {_m10_sql('i.mobile')}={um}))"
    )
    # Paid/external = an active priced plan they ACTUALLY paid for (price_paid > 0),
    # which excludes admin_grant comps (price_paid = 0). PGCP plans are plan_kind
    # 'counselling', normal paid plans are 'paid' — accept both.
    is_paid = (
        f"EXISTS (SELECT 1 FROM pg_subscriptions s JOIN pg_plans p ON p.id=s.plan_id "
        f"WHERE s.user_id={ualias}.id AND s.status='active' "
        f"AND p.plan_kind IN ('paid','counselling') AND COALESCE(s.price_paid,0) > 0 "
        f"AND (s.expires_at IS NULL OR s.expires_at > CURRENT_TIMESTAMP))"
    )
    return (f"CASE WHEN {is_team} THEN 'team' "
            f"WHEN {is_internal} THEN 'internal' "
            f"WHEN {is_paid} THEN 'paid' ELSE 'free' END")


_IST_DAY = "(u.created_at + INTERVAL '330 minutes')::date"
_IST_TODAY = "(NOW() AT TIME ZONE 'Asia/Kolkata')::date"
_REG_WINDOWS = {        # key → (label, SQL on the doctor's IST registration date)
    'this_week': ('This week', f"{_IST_DAY} >= date_trunc('week', {_IST_TODAY})::date"),
    'last_week': ('Last week', f"{_IST_DAY} >= date_trunc('week', {_IST_TODAY})::date - 7 "
                               f"AND {_IST_DAY} < date_trunc('week', {_IST_TODAY})::date"),
    'last_10': ('Last 10 days', f"{_IST_DAY} >= {_IST_TODAY} - 9"),
    'last_30': ('Last 30 days', f"{_IST_DAY} >= {_IST_TODAY} - 29"),
    'last_month': ('Last month', f"{_IST_DAY} >= (date_trunc('month', {_IST_TODAY}) - INTERVAL '1 month')::date "
                                 f"AND {_IST_DAY} < date_trunc('month', {_IST_TODAY})::date"),
}
_PROF_FILTERS = {       # key → (label, SQL). 'Incomplete' = domicile state (needed for the dashboard)
                        # or NEET-PG rank (needed for the College Predictor) missing. Name and score are
                        # optional. (founder 2026-10-20)
    'incomplete': ('Profile incomplete (state/rank)',
                   "(COALESCE(TRIM(u.state),'') = '' OR COALESCE(u.neet_pg_rank,0) <= 0)"),
    'no_name': ('Name missing', "COALESCE(TRIM(u.name),'') = ''"),
    'no_state': ('State missing', "COALESCE(TRIM(u.state),'') = ''"),
    'no_rank': ('Rank missing', "COALESCE(u.neet_pg_rank,0) <= 0"),
    'no_score': ('Score missing', "COALESCE(u.neet_pg_score,0) <= 0"),
    'no_rank_or_score': ('Rank or score missing',       # founder 2026-11-20: one-time profile reminder group
                         "(COALESCE(u.neet_pg_rank,0) <= 0 OR COALESCE(u.neet_pg_score,0) <= 0)"),
    'complete': ('Profile complete', "(COALESCE(TRIM(u.state),'') <> '' AND COALESCE(u.neet_pg_rank,0) > 0)"),
}


# NEET-PG qualifying score (founder 2026-11-09): 262 and above = qualified, below = not qualified.
# No score entered → the rank decides vs the result sheet's cut-off rank (2026-11-10; pg_admin/neet_qualify.py).
NEET_QUALIFY_SCORE = 262
from pg_admin import neet_qualify as _nq_mod   # revised cut-off score for the list column
# 2026-12-31: + 'revised' = 226-261, qualified under the revised cut-off (NBEMS 31-12-2026); 'no' = below 226.
_QUAL_LABELS = {'yes': 'Qualified (262+ / rank)', 'revised': 'Qualified under revised cut-off (226–261)',
                'no': 'Not qualified (below 226)', 'below_normal': 'Below 262 (revised + not qualified)',
                'unknown': 'No score or rank'}


@login_required
def users_admin():
    user = _require_users_section("view")
    if not user:
        flash('Admin access required', 'error')
        return redirect(url_for('dashboard'))

    q = (request.args.get('q') or '').strip()
    f_plan = (request.args.get('plan') or '').strip()      # 'free' | 'paid' | plan code
    f_status = (request.args.get('status') or '').strip()  # 'active' | 'blocked'
    f_type = (request.args.get('type') or '').strip()      # 'team'|'internal'|'paid'|'free'
    f_state = (request.args.get('state') or '').strip()    # home state filter (founder 2026-10-06)
    f_lead = (request.args.get('lead') or '').strip()      # lead/follow-up status filter (founder 2026-10-07)
    f_reg = (request.args.get('reg') or '').strip()        # registered-date window (founder 2026-10-19)
    f_prof = (request.args.get('prof') or '').strip()      # incomplete profile filter (founder 2026-10-19)
    f_allot = (request.args.get('allot') or '').strip()    # seat allotment matched by rank (founder 2026-10-26)
    f_qual = (request.args.get('qual') or '').strip()      # NEET qualified / not (founder 2026-11-09)
    page = max(1, _int_or_none(request.args.get('page')) or 1)

    session['pg_users_back'] = request.full_path   # profile's "← All doctors" returns here (same page + filters/tab) — founder 2026-10-07
    conn = get_db()
    users, plans, tab_counts, states = [], [], {}, []
    qual_cut = None
    qual_rcut = None
    allot_summary = []
    allot_overall = {}
    stats = {'total': 0, 'team': 0, 'internal': 0, 'paid': 0, 'free': 0,
             'blocked': 0, 'new_30d': 0}
    total_pages = 1
    total = 0
    try:
        plans = [dict(r) for r in conn.execute(
            "SELECT id, code, name, plan_kind, price, billing_period, duration_days "
            "FROM pg_plans WHERE COALESCE(is_active,1)=1 ORDER BY sort_order, id"
        ).fetchall()]
        # States that registered doctors actually have — for the "Filter by state" dropdown.
        try:
            states = [r['state'] for r in conn.execute(
                "SELECT DISTINCT state FROM pg_users WHERE COALESCE(state,'') <> '' "
                "ORDER BY state").fetchall()]
        except Exception:
            try: conn.rollback()
            except Exception: pass
            states = []

        # One LATERAL join gives every doctor their live plan without N+1 queries —
        # this list has to stay fast as signups grow.
        base = ("FROM pg_users u "
                "LEFT JOIN LATERAL ( "
                "  SELECT s.id, s.plan_id, s.status, s.expires_at, s.started_at, "
                "         s.source, p.name AS plan_name, p.code AS plan_code, "
                "         p.plan_kind "
                "  FROM pg_subscriptions s JOIN pg_plans p ON p.id = s.plan_id "
                "  WHERE s.user_id = u.id AND s.status = 'active' "
                "    AND (s.expires_at IS NULL OR s.expires_at > CURRENT_TIMESTAMP) "
                "  ORDER BY s.expires_at DESC NULLS FIRST, s.id DESC LIMIT 1 "
                ") sub ON TRUE ")
        conds, params = [], []
        if q:
            conds.append("(u.name ILIKE ? OR u.mobile ILIKE ? OR u.email ILIKE ? "
                         "OR u.college ILIKE ?)")
            params += [f'%{q}%'] * 4
        if f_plan == 'paid':
            conds.append("sub.id IS NOT NULL AND sub.plan_kind = 'paid'")
        elif f_plan == 'free':
            conds.append("(sub.id IS NULL OR sub.plan_kind = 'free')")
        elif f_plan:
            conds.append("sub.plan_code = ?")
            params.append(f_plan)
        if f_status == 'blocked':
            conds.append("COALESCE(u.is_blocked,0) = 1")
        elif f_status == 'active':
            conds.append("COALESCE(u.is_blocked,0) = 0")
        if f_type in ('team', 'internal', 'paid', 'free'):
            conds.append(f"({_category_case('u')}) = ?")
            params.append(f_type)
        if f_state:
            conds.append("u.state = ?")
            params.append(f_state)
        # Registered-date window, in IST calendar days (created_at is stored UTC). (2026-10-19)
        if f_reg in _REG_WINDOWS:
            conds.append(_REG_WINDOWS[f_reg][1])
        # Profile completeness on the doctor's OWN record (the list may show a name borrowed
        # from a matching lead for display — this filter ignores that). (2026-10-19)
        if f_prof in _PROF_FILTERS:
            conds.append(_PROF_FILTERS[f_prof][1])
        from pg_admin import neet_qualify as _nq
        qual_cut = _nq.cutoff_rank(conn)
        qual_rcut = _nq.revised_cutoff_rank(conn)
        if f_qual in _QUAL_LABELS:
            conds.append(_nq.qual_sql(conn)[f_qual])
        allot_summary = []
        try:
            from pg_admin import allotments as _al
            _al.ensure(conn)
            if f_allot in ('yes', 'no', 'norank'):
                has = _allotted_sql()
                norank = "(COALESCE(u.neet_pg_rank,0) <= 0 AND COALESCE(u.home_state_rank,0) <= 0)"
                conds.append({'yes': has, 'no': f"(NOT {norank} AND NOT {has})", 'norank': norank}[f_allot])
            allot_summary = _al.summary(conn, overall=allot_overall)
        except Exception as _ae:
            logging.error("users_admin allotments: %s", _ae)
            try: conn.rollback()
            except Exception: pass
        where = (' WHERE ' + ' AND '.join(conds)) if conds else ''

        # Lead-status filter: the Status column is derived (latest shared follow-up, else
        # the inquiry's status, else 'New'), so compute it for every doctor matching the other
        # filters with the SAME lookup the column uses, then keep the matching ids.
        lead_options = []
        try:
            from pg_admin import followups as _fuL
            lead_options = list(_fuL.STATUSES)
            if f_lead in lead_options:
                pre = [dict(r) for r in conn.execute(
                    f"SELECT u.id, u.mobile, u.email {base}{where}", tuple(params)).fetchall()]
                sts = _fuL.statuses_for(conn, pre)
                keep = [r['id'] for r, st in zip(pre, sts) if st == f_lead]
                if keep:
                    conds.append("u.id IN (" + ','.join(['?'] * len(keep)) + ")")
                    params += keep
                else:
                    conds.append("1 = 0")
                where = ' WHERE ' + ' AND '.join(conds)
        except Exception as _le:
            logging.error("users_admin lead filter: %s", _le)
            try: conn.rollback()
            except Exception: pass

        if request.args.get('export') == 'allotted':      # founder 2026-11-20: Excel of the filtered list's seats
            return _export_allotted(conn, base, where, params)
        if request.args.get('export') == 'list':          # founder 2026-12-03: Excel of exactly what the filter shows
            return _export_list(conn, base, where, params)

        row = conn.execute(f"SELECT COUNT(*) AS n {base}{where}", tuple(params)).fetchone()
        total = int((row or {}).get('n') or 0)
        total_pages = max(1, (total + _PER_PAGE - 1) // _PER_PAGE)
        page = min(page, total_pages)

        users = [dict(r) for r in conn.execute(
            f"SELECT u.*, sub.plan_name, sub.plan_code, sub.plan_kind, "
            f"       sub.expires_at AS plan_expires_at, sub.source AS plan_source, "
            f"       ({_category_case('u')}) AS client_category "
            f"{base}{where} ORDER BY u.id DESC LIMIT {_PER_PAGE} OFFSET {(page-1)*_PER_PAGE}",
            tuple(params)).fetchall()]

        # goocampus.in signup captures only the mobile (its OTP signup asks no
        # name), so many pg_users have a blank name → the list showed "Unnamed".
        # Fill the DISPLAYED name from a matching counselling-form lead
        # (sales_leads by last-10 of the mobile) — display only, we never write
        # back to the synced pg_users row.
        def _m10(s):
            d = ''.join(ch for ch in (s or '') if ch.isdigit())
            return d[-10:] if len(d) >= 10 else ''
        _need = [u for u in users if not (u.get('name') or '').strip()]
        want = {_m10(u.get('mobile')) for u in _need if _m10(u.get('mobile'))}
        if want:
            ph = ','.join(['?'] * len(want))
            lead_names = {}
            try:
                for r in conn.execute(
                    f"SELECT RIGHT(regexp_replace(COALESCE(phone,''),'[^0-9]','','g'),10) AS m10, "
                    f"       MAX(lead_name) AS lead_name FROM sales_leads "
                    f"WHERE COALESCE(lead_name,'')<>'' "
                    f"  AND RIGHT(regexp_replace(COALESCE(phone,''),'[^0-9]','','g'),10) IN ({ph}) "
                    f"GROUP BY 1", tuple(want)).fetchall():
                    if r['lead_name']:
                        lead_names[r['m10']] = r['lead_name']
            except Exception:
                lead_names = {}
            for u in _need:
                u['name'] = lead_names.get(_m10(u.get('mobile')), '')

        # Which shown doctors have ALSO booked a free call? (match a website inquiry by last-10 mobile)
        try:
            _m10s = {_m10(u.get('mobile')) for u in users if _m10(u.get('mobile'))}
            _booked = {}
            if _m10s:
                _bph = ','.join(['?'] * len(_m10s))
                for r in conn.execute(
                    f"SELECT id, RIGHT(regexp_replace(COALESCE(phone,''),'[^0-9]','','g'),10) AS m10 "
                    f"FROM sales_leads WHERE COALESCE(is_inquiry,0)=1 "
                    f"AND RIGHT(regexp_replace(COALESCE(phone,''),'[^0-9]','','g'),10) IN ({_bph}) "
                    f"ORDER BY id DESC", tuple(_m10s)).fetchall():
                    _booked.setdefault(r['m10'], r['id'])
            for u in users:
                u['inquiry_id'] = _booked.get(_m10(u.get('mobile')))
        except Exception:
            conn.rollback()

        # Latest seat allotment matched by rank — list column with a hover card (founder 2026-10-26)
        try:
            from pg_admin import allotments as _al2
            _alls = _al2.for_users(conn, users, include_not_me=True)
            for u in users:
                live = [a for a in _alls.get(u['id'], []) if a['verdict'] != 'not_me']
                u['allot'] = _al2.latest(_alls.get(u['id'], []))
                u['allot_n'] = len(live)
                # compact tag per authority: "MCC MD/MS", "MCC DNB", "MCC MD/MS / DNB" (founder 2026-10-26)
                progs = {}
                for a in live:
                    progs.setdefault('MCC' if a['authority_code'] == 'mcc' else a['authority_name'], set()).add(
                        'DNB' if a['program'] == 'dnb' else 'MD/MS')
                u['allot_tag'] = ' · '.join(f"{k} {' / '.join(sorted(v, key=lambda x: x != 'MD/MS'))}"
                                            for k, v in sorted(progs.items(), key=lambda kv: kv[0] != 'MCC'))
                # one capsule per authority ("MCC", "KEA"), hover = that authority's seats (founder 2026-11-09)
                caps = {}
                for a in sorted(live, key=lambda a: -int(a['round_order'] or 0)):
                    c = caps.setdefault(a['authority_code'], {'tag': _al2.short_tag(a['authority_code']),
                                                              'name': a['authority_name'], 'lines': [],
                                                              'progs': set(), 'confirmed': False})
                    c['progs'].add('DNB' if a['program'] == 'dnb' else 'MD/MS')
                    c['confirmed'] = c['confirmed'] or a['verdict'] == 'confirmed'
                    c['lines'].append(f"{a['round']} ({a['status']}): {a['course']} — {a['college_short']} "
                                      f"({a['quota']} · {a['allotted_category']})"
                                      + (' ✔ confirmed' if a['verdict'] == 'confirmed' else ''))
                u['allot_caps'] = [dict(c, tip=c['name'] + ' · ' + ' / '.join(sorted(c['progs'], key=lambda x: x != 'MD/MS'))
                                        + '\n' + '\n'.join(c['lines']))
                                   for k, c in sorted(caps.items(), key=lambda kv: (kv[0] != 'mcc', kv[1]['tag']))]
                u['allot_tip'] = '\n'.join(
                    f"{'MCC' if a['authority_code'] == 'mcc' else a['authority_name']} {a['round']} ({a['status']}): "
                    f"{a['course']} — {a['college_short']} ({a['quota']} · {a['allotted_category']})"
                    + (' ✔ confirmed' if a['verdict'] == 'confirmed' else '')
                    for a in sorted(live, key=lambda a: -int(a['round_order'] or 0)))
        except Exception as _ae2:
            logging.error("users_admin allot column: %s", _ae2)
            conn.rollback()

        # Follow-up status per doctor (shared thread / inquiry, else New) — shown in the
        # list column in place of plan-ends. (founder 2026-10-05)
        try:
            from pg_admin import followups as _fu
            _st = _fu.statuses_for(conn, users)
            for i, u in enumerate(users):
                u['fu_status'] = _st[i]
        except Exception as _se:
            logging.error("users_admin fu_status: %s", _se)
            conn.rollback()
            for u in users:
                u['fu_status'] = 'New'

        s = conn.execute(
            "SELECT COUNT(*) AS total, "
            "  COALESCE(SUM(CASE WHEN COALESCE(is_blocked,0)=1 THEN 1 ELSE 0 END),0) AS blocked, "
            "  COALESCE(SUM(CASE WHEN created_at > CURRENT_TIMESTAMP - INTERVAL '30 days' "
            "                    THEN 1 ELSE 0 END),0) AS new_30d "
            "FROM pg_users").fetchone()
        # Mutually-exclusive category counts (team/internal/paid/free) so the numbers
        # add up to total and comped/staff never inflate 'paid'.
        cat_counts = {'team': 0, 'internal': 0, 'paid': 0, 'free': 0}
        for r in conn.execute(
                f"SELECT ({_category_case('u')}) AS cat, COUNT(*) AS n "
                f"FROM pg_users u GROUP BY 1").fetchall():
            if r['cat'] in cat_counts:
                cat_counts[r['cat']] = int(r['n'] or 0)
        stats = {
            'total': int(s['total'] or 0), 'blocked': int(s['blocked'] or 0),
            'new_30d': int(s['new_30d'] or 0),
            'team': cat_counts['team'], 'internal': cat_counts['internal'],
            'paid': cat_counts['paid'], 'free': cat_counts['free'],
        }
        try:                                   # CRM tab badge counts
            from pg_admin import followups as _fu2
            tab_counts = _fu2.crm_counts(_fu2.crm_rows(conn))
        except Exception:
            conn.rollback(); tab_counts = {}
    except Exception as e:
        conn.rollback()
        logging.error("users_admin: %s", e)
        flash('Could not load the doctor list.', 'error')
    finally:
        try:
            conn.close()
        except Exception:
            pass

    return render_template('pg_admin/users.html', user=user, users=users,
                           plans=plans, stats=stats, q=q, f_plan=f_plan,
                           f_status=f_status, f_type=f_type,
                           cat_labels=_CATEGORY_LABELS, counts=tab_counts,
                           states=states, f_state=f_state,
                           f_lead=f_lead, lead_options=lead_options,
                           total_found=total,
                           f_reg=f_reg, reg_options=[(k, v[0]) for k, v in _REG_WINDOWS.items()],
                           f_prof=f_prof, prof_options=[(k, v[0]) for k, v in _PROF_FILTERS.items()],
                           f_allot=f_allot, allot_summary=allot_summary, allot_overall=allot_overall,
                           f_qual=f_qual, qual_options=list(_QUAL_LABELS.items()),
                           qualify_score=NEET_QUALIFY_SCORE, qual_cut=qual_cut, qual_rcut=qual_rcut, revised_score=_nq_mod.REVISED_SCORE,
                           page=page, total_pages=total_pages, page_offset=(page - 1) * _PER_PAGE,
                           active_section='goocampus_in')


def _export_list(conn, base, where, params):
    """Excel of EVERY doctor in the current filter / search (all pages, same order as the list: newest first) —
    profile, NEET details, speciality interest, follow-up status and latest seat. Built on request only.
    (founder 2026-12-03: "whatever filter I do, that Excel I should be able to download")"""
    import io
    from flask import send_file
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    from core.helpers import format_dr_name
    from pg_admin.data import speciality_interest as _SI
    _SI.ensure_cols(conn)
    docs = [dict(r) for r in conn.execute(
        f"SELECT u.*, sub.plan_name, sub.expires_at AS plan_expires_at, ({_category_case('u')}) AS client_category "
        f"{base}{where} ORDER BY u.id DESC", tuple(params)).fetchall()]

    def m10(v):
        d = ''.join(ch for ch in (v or '') if ch.isdigit())
        return d[-10:] if len(d) >= 10 else ''
    want = {m10(d.get('mobile')) for d in docs if not (d.get('name') or '').strip() and m10(d.get('mobile'))}
    if want:                                  # blank names: the counselling-form lead's name, as the list shows it
        try:
            ph = ','.join(['?'] * len(want))
            names = {r['m10']: r['lead_name'] for r in conn.execute(
                f"SELECT RIGHT(regexp_replace(COALESCE(phone,''),'[^0-9]','','g'),10) AS m10, MAX(lead_name) AS lead_name "
                f"FROM sales_leads WHERE COALESCE(lead_name,'') <> '' AND "
                f"RIGHT(regexp_replace(COALESCE(phone,''),'[^0-9]','','g'),10) IN ({ph}) GROUP BY 1", tuple(want)).fetchall()}
            for d in docs:
                if not (d.get('name') or '').strip():
                    d['name'] = names.get(m10(d.get('mobile')), '')
        except Exception:
            conn.rollback()
    try:
        from pg_admin import followups as _fu
        sts = _fu.statuses_for(conn, docs) if docs else []
    except Exception:
        conn.rollback(); sts = []
    try:
        from pg_admin import allotments as _al
        alls = _al.for_users(conn, docs, include_not_me=False) if docs else {}
    except Exception:
        conn.rollback(); alls, _al = {}, None

    def clean(v):
        return ILLEGAL_CHARACTERS_RE.sub('', v) if isinstance(v, str) else v

    def ist(dt):
        try:
            return (dt + timedelta(hours=5, minutes=30)).strftime('%d-%b-%Y %H:%M') if dt else ''
        except Exception:
            return str(dt or '')

    head = ['S.No', 'Doctor', 'Mobile', 'Email', 'Type', 'Plan', 'Home state', 'City', 'NEET-PG year', 'Score',
            'NEET-PG AIR', 'Home-state rank', 'MBBS college', 'MBBS year', 'Course preference',
            'Speciality 1', 'Fees/yr 1 (₹)', 'Speciality 2', 'Fees/yr 2 (₹)', 'Speciality 3', 'Fees/yr 3 (₹)',
            'Target speciality (typed)', 'Follow-up status', 'Latest seat', 'Registered (IST)', 'Blocked']
    wb = Workbook()
    ws = wb.active
    ws.title = 'Doctors'
    ws.append(head)
    bold, fill = Font(bold=True, color='FFFFFF'), PatternFill('solid', fgColor='1E3A5F')
    for c in ws[1]:
        c.font, c.fill = bold, fill
    ws.freeze_panes = 'C2'
    for i, d in enumerate(docs):
        seat = ''
        if _al and alls.get(d['id']):
            a = _al.latest(alls[d['id']])
            seat = (f"{'MCC' if a['authority_code'] == 'mcc' else a['authority_name']} {a['round']}: "
                    f"{a['course']} — {a['college']} ({a['quota']} · {a['allotted_category']})")
        ws.append([clean(x) for x in [
            i + 1, format_dr_name(d.get('name')) if (d.get('name') or '').strip() else '', d.get('mobile') or '',
            d.get('email') or '', _CATEGORY_LABELS.get(d.get('client_category'), d.get('client_category') or ''),
            d.get('plan_name') or 'Free', d.get('state') or '', d.get('city') or '', d.get('neet_pg_year') or '',
            d.get('neet_pg_score') or '', d.get('neet_pg_rank') or '', d.get('home_state_rank') or '',
            d.get('college') or '', d.get('mbbs_year') or '', d.get('target_course_pref') or '',
            d.get('target_spec_1') or '', d.get('target_fee_1') or '', d.get('target_spec_2') or '',
            d.get('target_fee_2') or '', d.get('target_spec_3') or '', d.get('target_fee_3') or '',
            d.get('target_speciality') or '', sts[i] if i < len(sts) else '', seat, ist(d.get('created_at')),
            'Yes' if d.get('is_blocked') else '']])
    for c in ('Q', 'S', 'U'):                    # fees as ₹ numbers
        for cell in ws[c][1:]:
            cell.number_format = '#,##0'
    for i, wdt in enumerate((6, 26, 15, 26, 10, 14, 16, 14, 10, 8, 11, 11, 34, 9, 12,
                             26, 12, 26, 12, 26, 12, 26, 16, 60, 17, 8)):
        ws.column_dimensions[get_column_letter(i + 1)].width = wdt
    bio = io.BytesIO()
    wb.save(bio)
    bio.seek(0)
    stamp = (datetime.utcnow() + timedelta(hours=5, minutes=30)).strftime('%Y-%m-%d_%H%M')
    logging.info("pg users list export: %s doctors", len(docs))
    return send_file(bio, as_attachment=True, download_name=f'registered_doctors_{stamp}.xlsx',
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


def _export_allotted(conn, base, where, params):
    """Excel of the doctors in the CURRENT filter who hold a seat (matched on their rank, 'not me' marks left out).
    Sheet 1 = one row per doctor (latest seat), sheet 2 = every seat by authority + round. Name, mobile, email,
    type (Internal / Paid / Free / Team). Built only on request — nothing is stored. (founder 2026-11-20)"""
    import io
    from flask import send_file
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font, PatternFill
    from core.helpers import format_dr_name
    from pg_admin import allotments as _al
    has = _allotted_sql()
    w2 = (where + ' AND ' if where else ' WHERE ') + has
    docs = [dict(r) for r in conn.execute(
        f"SELECT u.id, u.name, u.mobile, u.email, u.state, u.neet_pg_rank, u.home_state_rank, u.neet_pg_score, "
        f"({_category_case('u')}) AS client_category {base}{w2} ORDER BY u.id", tuple(params)).fetchall()]
    # blank names: the counselling-form lead's name, same as the list does (display only)
    def m10(v):
        d = ''.join(ch for ch in (v or '') if ch.isdigit())
        return d[-10:] if len(d) >= 10 else ''
    want = {m10(d['mobile']) for d in docs if not (d.get('name') or '').strip() and m10(d['mobile'])}
    if want:
        try:
            ph = ','.join(['?'] * len(want))
            names = {r['m10']: r['lead_name'] for r in conn.execute(
                f"SELECT RIGHT(regexp_replace(COALESCE(phone,''),'[^0-9]','','g'),10) AS m10, MAX(lead_name) AS lead_name "
                f"FROM sales_leads WHERE COALESCE(lead_name,'') <> '' AND "
                f"RIGHT(regexp_replace(COALESCE(phone,''),'[^0-9]','','g'),10) IN ({ph}) GROUP BY 1", tuple(want)).fetchall()}
            for d in docs:
                if not (d.get('name') or '').strip():
                    d['name'] = names.get(m10(d['mobile']), '')
        except Exception:
            conn.rollback()
    alls = _al.for_users(conn, docs, include_not_me=False) if docs else {}

    def clean(v):
        return ILLEGAL_CHARACTERS_RE.sub('', v) if isinstance(v, str) else v

    def auth_name(a):
        return 'MCC (All India)' if a['authority_code'] == 'mcc' else a['authority_name']

    def round_label(a):
        return a['round'] + (' (final)' if a['status'] == 'final' else ' (provisional)' if a['status'] else '')

    st_lbl = {'fresh': 'Fresh allotment', 'upgraded': 'Upgraded', 'retained': 'Retained earlier seat'}
    wb = Workbook()
    ws = wb.active
    ws.title = 'Allotted doctors'
    ws2 = wb.create_sheet('All seats by round')
    h1 = ['S.No', 'Doctor', 'Mobile', 'Email', 'Type', 'Home state', 'NEET-PG AIR', 'Score', 'Seats (all rounds)',
          'Latest authority', 'Latest round', 'Course', 'MD/MS or DNB', 'College', 'College state', 'Quota',
          'Allotted category', 'Confirmed by team']
    h2 = ['S.No', 'Doctor', 'Mobile', 'Type', 'NEET-PG AIR', 'Authority', 'Round', 'Result', 'Round change',
          'Course', 'MD/MS or DNB', 'College', 'College state', 'Quota', 'Allotted category', 'Rank in this list',
          'Earlier seat (if upgraded)', 'Confirmed by team']
    bold, fill = Font(bold=True, color='FFFFFF'), PatternFill('solid', fgColor='1E3A5F')
    for sh, h in ((ws, h1), (ws2, h2)):
        sh.append(h)
        for c in sh[1]:
            c.font, c.fill = bold, fill
        sh.freeze_panes = 'C2'
    n1 = n2 = 0
    for d in docs:
        seats = alls.get(d['id']) or []
        if not seats:
            continue
        cat = _CATEGORY_LABELS.get(d['client_category'], d['client_category'] or '')
        name = format_dr_name(d.get('name')) if (d.get('name') or '').strip() else ''
        a = _al.latest(seats)
        n1 += 1
        ws.append([clean(x) for x in [
            n1, name, d.get('mobile') or '', d.get('email') or '', cat, d.get('state') or '',
            d.get('neet_pg_rank') or '', d.get('neet_pg_score') or '', len(seats),
            auth_name(a), round_label(a), a['course'], 'DNB' if a['program'] == 'dnb' else 'MD/MS', a['college'],
            a['state'], a['quota'], a['allotted_category'], 'Yes' if a['verdict'] == 'confirmed' else '']])
        for a in sorted(seats, key=lambda a: (a['authority_code'] != 'mcc', a['authority_name'], -int(a['round_order'] or 0))):
            n2 += 1
            prev = ' — '.join(x for x in (a.get('prev_course'), a.get('prev_college')) if x)
            ws2.append([clean(x) for x in [
                n2, name, d.get('mobile') or '', cat, d.get('neet_pg_rank') or '', auth_name(a), a['round'],
                (a['status'] or '').capitalize(), st_lbl.get(a.get('round_status') or '', ''), a['course'],
                'DNB' if a['program'] == 'dnb' else 'MD/MS', a['college'], a['state'], a['quota'],
                a['allotted_category'], a['rank'] or '', prev, 'Yes' if a['verdict'] == 'confirmed' else '']])
    for sh, widths in ((ws, (6, 26, 15, 26, 10, 16, 11, 8, 9, 22, 22, 30, 10, 44, 16, 22, 14, 10)),
                       (ws2, (6, 26, 15, 10, 11, 22, 12, 12, 18, 30, 10, 44, 16, 22, 14, 11, 40, 10))):
        for i, wdt in enumerate(widths):
            sh.column_dimensions[chr(65 + i)].width = wdt
    bio = io.BytesIO()
    wb.save(bio)
    bio.seek(0)
    ist = (datetime.utcnow() + timedelta(hours=5, minutes=30)).strftime('%Y-%m-%d_%H%M')
    logging.info("pg users allotted export: %s doctors, %s seats", n1, n2)
    return send_file(bio, as_attachment=True, download_name=f'allotted_doctors_{ist}.xlsx',
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


# ── CRM tabs (pipeline stages) off the shared follow-up thread. (founder 2026-10-06) ──
def _crm_week_groups(rows, date_key, bucket_order, labels):
    """Group CRM rows into week buckets by a date field; closest date first within each."""
    from pg_admin import followups as _fu
    today = _fu.ist_today()
    by = {}
    for r in rows:
        dstr = (r.get(date_key) or '')[:10]
        b = _fu.week_bucket(dstr, today) if dstr else ''
        by.setdefault(b, []).append(r)
    groups = []
    for b in bucket_order:
        lst = by.get(b, [])
        lst.sort(key=lambda r: (r.get(date_key) or '9999-99-99'))
        if lst:
            groups.append({'key': b, 'label': labels.get(b, b), 'rows': lst})
    return groups


# stage key → (status match set, tab label, active key)
_CRM_STAGES = {
    'did-not-pick-up': (('Did not pick up',), 'Did not pick up', 'did'),
    'contacted':       (('Contacted',),        'Contacted',      'contacted'),
    'converted':       (('Converted',),        'Converted',      'converted'),
}


@login_required
def users_followups(which='followups'):
    """Follow-up work queue (status Follow-up) or the Interested tab (status Interested — own tab
    since 2026-11-09, founder), grouped by next follow-up week, soonest first (Overdue pinned top).
    Reads the SHARED thread, so inquiry follow-ups show too."""
    admin = _require_users_section("view")
    if not admin:
        flash('Admin access required', 'error'); return redirect(url_for('dashboard'))
    session['pg_users_back'] = request.full_path   # profile's "← All doctors" returns here (same page + filters/tab) — founder 2026-10-07
    conn = get_db()
    groups, total, counts = [], 0, {}
    try:
        from pg_admin import followups as _fu
        allrows = _fu.crm_rows(conn)
        counts = _fu.crm_counts(allrows)
        want = ('Interested',) if which == 'interested' else ('Follow-up',)
        rows = [r for r in allrows if r.get('status') in want]
        total = len(rows)
        groups = _crm_week_groups(
            rows, 'next_followup_date', ['overdue', 'this', 'next', 'later', ''],
            {'overdue': '⚠ Overdue', 'this': 'This week', 'next': 'Next week',
             'later': 'Later', '': 'No follow-up date set'})
    except Exception as e:
        logging.error("users_followups: %s", e)
        try: conn.rollback()
        except Exception: pass
    finally:
        conn.close()
    return render_template('pg_admin/users_crm.html', mode='followups',
                           active='interested' if which == 'interested' else 'followups',
                           stage_label='Interested' if which == 'interested' else 'Follow-ups',
                           groups=groups, total=total, counts=counts, active_section='goocampus_in')


@login_required
def users_visits():
    """Office-visits queue: everyone marked willing-to-visit with a date, grouped by visit week."""
    admin = _require_users_section("view")
    if not admin:
        flash('Admin access required', 'error'); return redirect(url_for('dashboard'))
    session['pg_users_back'] = request.full_path   # profile's "← All doctors" returns here (same page + filters/tab) — founder 2026-10-07
    conn = get_db()
    groups, total, counts = [], 0, {}
    try:
        from pg_admin import followups as _fu
        allrows = _fu.crm_rows(conn)
        counts = _fu.crm_counts(allrows)
        rows = [r for r in allrows if r.get('visit_office') == 'yes' and (r.get('visit_date') or '')]
        total = len(rows)
        groups = _crm_week_groups(
            rows, 'visit_date', ['overdue', 'this', 'next', 'later'],
            {'overdue': 'Past', 'this': 'This week', 'next': 'Next week', 'later': 'Later'})
    except Exception as e:
        logging.error("users_visits: %s", e)
        try: conn.rollback()
        except Exception: pass
    finally:
        conn.close()
    return render_template('pg_admin/users_crm.html', mode='visits', active='visits',
                           groups=groups, total=total, counts=counts, active_section='goocampus_in')


@login_required
def users_stage(stage):
    """Flat stage lists: Did-not-pick-up / Contacted / Converted (most-recent activity first)."""
    admin = _require_users_section("view")
    if not admin:
        flash('Admin access required', 'error'); return redirect(url_for('dashboard'))
    cfg = _CRM_STAGES.get(stage)
    if not cfg:
        return redirect(url_for('pg_users_admin'))
    want, label, active = cfg
    session['pg_users_back'] = request.full_path   # profile's "← All doctors" returns here (same page + filters/tab) — founder 2026-10-07
    conn = get_db()
    groups, total, counts = [], 0, {}
    try:
        from pg_admin import followups as _fu
        allrows = _fu.crm_rows(conn)
        counts = _fu.crm_counts(allrows)
        rows = [r for r in allrows if r.get('status') in want]
        rows.sort(key=lambda r: str(r.get('last_at') or ''), reverse=True)   # recent first
        total = len(rows)
        if rows:
            groups = [{'key': '', 'label': '', 'rows': rows}]
    except Exception as e:
        logging.error("users_stage(%s): %s", stage, e)
        try: conn.rollback()
        except Exception: pass
    finally:
        conn.close()
    return render_template('pg_admin/users_crm.html', mode='stage', active=active, stage_label=label,
                           groups=groups, total=total, counts=counts, active_section='goocampus_in')


def _paid_sessions_for(doctor):
    """₹4,999 paid counselling-session bookings of this doctor (profile panel). Never raises."""
    try:
        from pg_admin.routes.session_api import for_user
        return for_user((doctor or {}).get('id'))
    except Exception:
        return []


@login_required
def user_detail(user_id):
    """One doctor: profile, plan history, and what they've actually used."""
    admin = _require_users_section("view")
    if not admin:
        flash('Admin access required', 'error')
        return redirect(url_for('dashboard'))

    back_url = session.get('pg_users_back') or '/admin/pg/users'
    if not str(back_url).startswith('/admin/pg/users'):
        back_url = '/admin/pg/users'
    conn = get_db()
    try:
        from pg_admin.data import speciality_interest as _SI
        _SI.ensure_cols(conn)
        row = conn.execute("SELECT * FROM pg_users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            abort(404)
        doctor = dict(row)
        subs = [dict(r) for r in conn.execute(
            "SELECT s.*, p.name AS plan_name, p.code AS plan_code, p.plan_kind "
            "FROM pg_subscriptions s LEFT JOIN pg_plans p ON p.id = s.plan_id "
            "WHERE s.user_id = ? ORDER BY s.id DESC", (user_id,)).fetchall()]
        plans = [dict(r) for r in conn.execute(
            "SELECT id, code, name, plan_kind, price, billing_period, duration_days "
            "FROM pg_plans WHERE COALESCE(is_active,1)=1 ORDER BY sort_order, id"
        ).fetchall()]
        ent = entitlements.summary(conn, user_id)
        # Seat allotments matched by this doctor's rank + their rank confirmation status (2026-10-26)
        allots, rank_st, rank_log = [], None, []
        try:
            from pg_admin import allotments as _al
            _al.ensure(conn)
            doctor = dict(conn.execute("SELECT * FROM pg_users WHERE id = ?", (user_id,)).fetchone())
            allots = _al.for_users(conn, [doctor], include_not_me=True).get(user_id, [])
            rank_st = _al.rank_state(conn, user_id)
            rank_log = [dict(r) for r in conn.execute(
                "SELECT field, old_value, new_value, changed_by, source, changed_at FROM pg_profile_edit_log "
                "WHERE user_id = ? AND field IN ('neet_pg_rank','neet_pg_score','home_state_rank') "
                "ORDER BY id DESC LIMIT 20", (user_id,)).fetchall()]
        except Exception as _ae:
            logging.error("user_detail allotments: %s", _ae)
            conn.rollback()
        recent = [dict(r) for r in conn.execute(
            "SELECT feature_code, period_key, item_key, hits, first_used_at, last_used_at "
            "FROM pg_usage_items WHERE user_id = ? ORDER BY last_used_at DESC LIMIT 50",
            (user_id,)).fetchall()]
        # Saved colleges (star) for this doctor — keyed to the unified college master.
        try:
            favorites = [dict(r) for r in conn.execute(
                "SELECT m.id, m.college_name, m.kind, m.city, m.state, m.college_type, f.added_at "
                "FROM pg_college_favorites f JOIN pg_college_master m ON m.id = f.master_id "
                "WHERE f.user_id = ? ORDER BY f.added_at DESC", (user_id,)).fetchall()]
        except Exception:
            conn.rollback(); favorites = []

        # Counselling states the doctor has locked (home + plan-allowed extras).
        try:
            states = [dict(r) for r in conn.execute(
                "SELECT state, role, locked, created_at FROM pg_doctor_states "
                "WHERE user_id = ? ORDER BY (role='home') DESC, created_at", (user_id,)).fetchall()]
        except Exception:
            conn.rollback(); states = []

        # How many EXTRA (non-home) states this doctor's plan allows — for the team
        # "Add state" control on the build panel.
        try:
            from pg_admin.routes.api_choice import _state_limits
            _home_ok, _max_other = _state_limits(conn, user_id)
            state_max_other = ('any' if _max_other is None else _max_other)
        except Exception:
            conn.rollback(); state_max_other = 0

        # News state subscriptions (dashboard news feed) — saved to the profile.
        try:
            news_follows = [r['state'] for r in conn.execute(
                "SELECT state FROM pg_news_follows WHERE user_id = ? ORDER BY state",
                (user_id,)).fetchall()]
        except Exception:
            conn.rollback(); news_follows = []

        # Choice sheets the doctor has built — each set carries its 3 round sheets.
        choice_sets = []
        try:
            _sets = [dict(r) for r in conn.execute(
                "SELECT * FROM pg_choice_sets WHERE user_id = ? ORDER BY created_at DESC",
                (user_id,)).fetchall()]
            _items = [dict(r) for r in conn.execute(
                "SELECT i.* FROM pg_choice_items i JOIN pg_choice_sets s ON s.id = i.set_id "
                "WHERE s.user_id = ? ORDER BY i.set_id, i.round, i.position, i.id",
                (user_id,)).fetchall()]
            import json as _json
            def _parse(v, dflt):
                try: return _json.loads(v) if v else dflt
                except Exception: return dflt
            for s in _sets:
                s['specialties'] = _parse(s.get('specialties'), [])
                s['quota_categories'] = _parse(s.get('quota_categories'), [])
                s['rounds'] = {1: [], 2: [], 3: []}
                s['total'] = 0
                choice_sets.append(s)
            _by_id = {s['id']: s for s in choice_sets}
            for it in _items:
                s = _by_id.get(it['set_id'])
                if not s:
                    continue
                s['rounds'].setdefault(it['round'], []).append(it)
                s['total'] += 1
        except Exception:
            conn.rollback(); choice_sets = []

        # JSON-safe copy for the editable in-page UI (renders + re-renders from JS).
        def _item_json(it):
            return {'id': it['id'], 'position': it['position'], 'master_id': it.get('master_id'),
                    'institute': it.get('institute') or '', 'course': it.get('course') or '',
                    'quota': it.get('quota') or '', 'category': it.get('category') or '',
                    'closing_rank': it.get('closing_rank'), 'chance': it.get('chance') or '',
                    'added_by': it.get('added_by') or 'client',
                    'added_by_name': it.get('added_by_name') or ''}
        choice_json = []
        for s in choice_sets:
            choice_json.append({
                'id': s['id'], 'label': s.get('label') or '', 'scope': s.get('scope') or 'mcc',
                'owner': s.get('owner') or 'client',
                'client_ack_at': str(s['client_ack_at'])[:16] if s.get('client_ack_at') else '',
                'client_edited_at': str(s['client_edited_at'])[:16] if s.get('client_edited_at') else '',
                'state': s.get('state') or '', 'authority': s.get('authority') or '',
                'rank': s.get('rank'), 'degree_group': s.get('degree_group') or 'mdms',
                'specialties': s.get('specialties') or [], 'total': s.get('total') or 0,
                'team_edited_at': str(s['team_edited_at'])[:16] if s.get('team_edited_at') else '',
                'team_edited_by': s.get('team_edited_by') or '',
                'rounds': {str(r): [_item_json(it) for it in s['rounds'].get(r, [])] for r in (1, 2, 3)},
            })

        # If this doctor was invited into Indian PGCP, surface the invitation + onboarding.
        pgcp_inv = None
        try:
            digits = ''.join(ch for ch in (doctor.get('mobile') or '') if ch.isdigit())[-10:]
            if digits:
                r = conn.execute(
                    "SELECT i.id, i.client_name, i.client_type, i.status, i.invited_amount, i.discount, "
                    "o.step AS onb_step, o.status AS onb_status, o.submitted_at AS onb_submitted "
                    "FROM pg_pgcp_invitations i "
                    "LEFT JOIN pg_pgcp_onboarding o ON o.invitation_id = i.id "
                    "WHERE RIGHT(regexp_replace(COALESCE(i.mobile,''),'\\D','','g'),10) = ? "
                    "ORDER BY i.created_at DESC LIMIT 1", (digits,)).fetchone()
                pgcp_inv = dict(r) if r else None
        except Exception:
            conn.rollback(); pgcp_inv = None

        # Dashboard activity (goocampus.in usage tracking) for THIS doctor.
        activity = {'total': 0, 'last_seen': None, 'sections': [], 'searches': [],
                    'specialities': [], 'colleges': [], 'events': []}
        try:
            def _act(sql):
                return [dict(r) for r in conn.execute(sql, (user_id,)).fetchall()]
            activity['total'] = conn.execute(
                "SELECT COUNT(*) AS c FROM pg_user_events WHERE user_id = ?", (user_id,)).fetchone()['c']
            activity['last_seen'] = conn.execute(
                "SELECT MAX(created_at) AS c FROM pg_user_events WHERE user_id = ?", (user_id,)).fetchone()['c']
            activity['sections'] = _act(
                "SELECT section AS v, COUNT(*) AS c FROM pg_user_events WHERE user_id = ? "
                "AND COALESCE(TRIM(section),'')<>'' GROUP BY section ORDER BY c DESC LIMIT 8")
            activity['searches'] = _act(
                "SELECT q AS v, COUNT(*) AS c FROM pg_user_events WHERE user_id = ? "
                "AND COALESCE(TRIM(q),'')<>'' GROUP BY q ORDER BY c DESC LIMIT 10")
            activity['specialities'] = _act(
                "SELECT speciality AS v, COUNT(*) AS c FROM pg_user_events WHERE user_id = ? "
                "AND COALESCE(TRIM(speciality),'')<>'' GROUP BY speciality ORDER BY c DESC LIMIT 10")
            activity['colleges'] = _act(
                "SELECT college_name AS v, COUNT(*) AS c FROM pg_user_events WHERE user_id = ? "
                "AND COALESCE(TRIM(college_name),'')<>'' GROUP BY college_name ORDER BY c DESC LIMIT 10")
            activity['events'] = _act(
                "SELECT created_at, section, event_type, q, college_name, speciality, quota, category, "
                "state, fee_min, fee_max, rank FROM pg_user_events WHERE user_id = ? ORDER BY id DESC LIMIT 40")
        except Exception:
            conn.rollback()

        # Profile history (founder 2026-12-03): logins / logouts / active days / every profile change, IST
        try:
            from pg_admin.data import profile_history as _PH
            history, hist_sum = _PH.timeline(conn, user_id), _PH.summary(conn, user_id)
        except Exception:
            conn.rollback(); history, hist_sum = [], {}

        # Did this doctor ALSO book a free call? (match a website inquiry by last-10 mobile)
        enquiry = None
        try:
            _dg = ''.join(ch for ch in (doctor.get('mobile') or '') if ch.isdigit())[-10:]
            if _dg:
                r = conn.execute(
                    "SELECT id, created_at, COALESCE(inquiry_status,'New') AS inquiry_status "
                    "FROM sales_leads WHERE RIGHT(regexp_replace(COALESCE(phone,''),'\\D','','g'),10) = ? "
                    "AND COALESCE(is_inquiry,0)=1 ORDER BY id DESC LIMIT 1", (_dg,)).fetchone()
                enquiry = dict(r) if r else None
        except Exception:
            conn.rollback()
        # Shared follow-up thread (synced with Sales → Inquiries by mobile/email)
        try:
            from pg_admin import followups as _fu
            _fu.ensure_followups_schema(conn)
            fu_thread = _fu.get_thread(conn, doctor.get('mobile'), doctor.get('email'))
            fu_state = _fu.current_state(conn, doctor.get('mobile'), doctor.get('email'))
            fu_statuses = _fu.PICK_STATUSES
            fu_time_slots = _fu.TIME_SLOTS
        except Exception as _fe:
            logging.error("user_detail followups: %s", _fe)
            try: conn.rollback()
            except Exception: pass
            fu_thread, fu_state, fu_statuses, fu_time_slots = [], {}, [], []
    except Exception as e:
        conn.rollback()
        logging.error("user_detail: %s", e)
        flash('Could not load that doctor.', 'error')
        return redirect(url_for('pg_users_admin'))
    finally:
        try:
            conn.close()
        except Exception:
            pass

    import json as _json2
    # Free-tier clients own their home-state list — the team is view-only on it.
    try:
        choice_team_editable = bool((ent.get('features') or {}).get('dash_choice_list', {}).get('allowed'))
    except Exception:
        choice_team_editable = False
    try:
        from college.data.neetpg_lists import NEETPG_COURSES as _MDMS, DNB_COURSES as _DNB
        specialty_mdms, specialty_dnb = list(_MDMS), list(_DNB)
    except Exception:
        specialty_mdms, specialty_dnb = [], []
    return render_template('pg_admin/user_detail.html', user=admin, d=doctor, allots=allots, rank_st=rank_st,
                           rank_log=rank_log,
                           subs=subs, plans=plans, ent=ent, recent=recent,
                           favorites=favorites, states=states, news_follows=news_follows,
                           choice_sets=choice_sets,
                           choice_json=_json2.dumps(choice_json), pgcp_inv=pgcp_inv,
                           choice_team_editable=choice_team_editable, activity=activity,
                           history=history, hist_sum=hist_sum,
                           enquiry=enquiry, state_options=_canonical_states(),
                           state_max_other=state_max_other,
                           specialty_mdms=_json2.dumps(specialty_mdms),
                           specialty_dnb=_json2.dumps(specialty_dnb),
                           si_options=_si_options(), si_priorities=(1, 2, 3), si_course_options=['MD/MS', 'DNB', 'Both'],
                           back_url=back_url,
                           fu_thread=fu_thread, fu_state=fu_state, fu_statuses=fu_statuses,
                           fu_time_slots=fu_time_slots,
                           paid_sessions=_paid_sessions_for(doctor),
                           active_section='goocampus_in')


@login_required
def user_allotment_mark(user_id):
    """Admin marks a rank-matched allotment Confirmed / Not this doctor (or clears the mark)."""
    admin = _require_users_section("edit")
    if not admin:
        flash('Admin access required', 'error')
        return redirect(url_for('dashboard'))
    f = request.form
    try:
        from pg_admin import allotments as _al
        conn = get_db()
        try:
            _al.ensure(conn)
            u = conn.execute("SELECT neet_pg_rank, home_state_rank FROM pg_users WHERE id = ?", (user_id,)).fetchone()
            auth = (f.get('authority') or '').strip()
            rank = (u['neet_pg_rank'] if auth == 'mcc' else u['home_state_rank']) if u else None
            _al.mark(conn, user_id, auth, (f.get('year') or '2026-27').strip(), (f.get('round') or '').strip(),
                     (f.get('verdict') or '').strip(), admin.get('name') or 'admin', 'admin', rank_used=rank)
            conn.commit()
            flash({'confirmed': 'Allotment confirmed.', 'not_me': 'Marked as not this doctor — hidden from them.',
                   '': 'Mark cleared.'}.get((f.get('verdict') or '').strip(), 'Saved.'), 'success')
        finally:
            conn.close()
    except Exception as e:
        logging.error("user_allotment_mark: %s", e)
        flash('Could not save.', 'error')
    return redirect(url_for('pg_user_detail', user_id=user_id) + '#allotments')


@login_required
def user_followup_add(user_id):
    """Add a follow-up (note + status + optional next-follow-up date) to a registered
    doctor, into the SHARED thread so it also shows on their Sales → Inquiry (by mobile/
    email) and the status syncs. Team-editable (Registered Doctors 'edit'). (founder 2026-10-05)"""
    admin = _require_users_section("edit")
    if not admin:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    note = (request.form.get('note') or '').strip()
    status = (request.form.get('status') or '').strip()
    _nd = (request.form.get('next_followup_date') or '').strip()      # YYYY-MM-DD (calendar)
    _nt = (request.form.get('next_followup_time') or '').strip()      # e.g. "10:30 AM" (dropdown)
    next_date = (_nd + (' ' + _nt if _nt else '')).strip() if _nd else ''
    if status not in ('Follow-up', 'Interested'):
        next_date = ''                      # a next-date only applies to Follow-up / Interested
    visit_office = (request.form.get('visit_office') or '').strip()      # '' | yes | no
    visit_date = (request.form.get('visit_date') or '').strip()
    convert_plan = (request.form.get('convert_plan') or '').strip()      # plan this lead converted to
    if not note and not status and not visit_office:
        flash('Add a note, a status, or an office-visit.', 'error')
        return redirect(url_for('pg_user_detail', user_id=user_id))
    conn = get_db()
    try:
        from pg_admin import followups as _fu
        _fu.ensure_followups_schema(conn)
        d = conn.execute("SELECT mobile, email FROM pg_users WHERE id = ?", (user_id,)).fetchone()
        if d:
            d = dict(d)
            _fu.add_followup(conn, d.get('mobile'), d.get('email'), note, status, next_date,
                             dict(admin), src='doctor', visit_office=visit_office, visit_date=visit_date,
                             convert_plan=convert_plan)
            flash('Follow-up saved.', 'success')
        else:
            flash('Doctor not found.', 'error')
    except Exception as e:
        conn.rollback(); logging.error("user_followup_add: %s", e)
        flash('Could not save the follow-up.', 'error')
    finally:
        conn.close()
    return redirect(url_for('pg_user_detail', user_id=user_id))


@login_required
def user_followup_delete(user_id, fu_id):
    """Remove one follow-up entry (a mistaken note) from the shared thread."""
    admin = _require_users_section("edit")
    if not admin:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    conn = get_db()
    try:
        conn.execute("DELETE FROM pg_followups WHERE id = ?", (fu_id,))
        conn.commit()
    except Exception as e:
        conn.rollback(); logging.error("user_followup_delete: %s", e)
    finally:
        conn.close()
    return redirect(url_for('pg_user_detail', user_id=user_id))


@login_required
def user_save(user_id):
    """Edit the profile fields the team maintains (never the mobile — that is the
    login identity and the OTP is bound to it)."""
    admin = _require_users_section("edit")
    if not admin:
        flash('Admin access required', 'error')
        return redirect(url_for('dashboard'))
    form = request.form
    fields = {
        'name': (form.get('name') or '').strip(),
        'email': (form.get('email') or '').strip(),
        'neet_pg_year': (form.get('neet_pg_year') or '').strip(),
        'neet_pg_rank': _int_or_none(form.get('neet_pg_rank')),
        'neet_pg_score': _int_or_none(form.get('neet_pg_score')),
        'home_state_rank': _int_or_none(form.get('home_state_rank')),
        'city': (form.get('city') or '').strip(),
        'state': (form.get('state') or '').strip(),
        'college': (form.get('college') or '').strip(),
        'source': (form.get('source') or '').strip(),
        'tags': (form.get('tags') or '').strip(),
        'admin_notes': (form.get('admin_notes') or '').strip(),
        'updated_by': admin.get('name') or '',
    }
    # Defensive: an empty state submit (e.g. left on "— Select state —") must not wipe a
    # doctor's set home state — the dropdown defaults to their current value, so blank
    # means "no change". Only touch state when a value is chosen.
    if not fields['state']:
        fields.pop('state')
    from pg_admin.data import speciality_interest as _SI
    si_form = 'target_spec_1' in form          # the Speciality interest section was on the submitted form
    if si_form:
        for k in _SI.SPEC_KEYS:
            fields[k] = _SI.clean_spec(form.get(k))
        for k in _SI.FEE_KEYS:
            fields[k] = _SI.clean_fee(form.get(k))
        fields[_SI.COURSE_KEY] = _SI.clean_course(form.get(_SI.COURSE_KEY))
    conn = get_db()
    try:
        _SI.ensure_cols(conn)
        if si_form:      # "Spec 1, Spec 2, Spec 3" into the old field — unless it is old free text nothing replaced
            cur = dict(conn.execute("SELECT target_speciality, target_spec_1, target_spec_2, target_spec_3 "
                                    "FROM pg_users WHERE id = ?", (user_id,)).fetchone() or {})
            new = _SI.joined(fields)
            if new or (cur.get('target_speciality') or '').strip() == _SI.joined(cur):
                fields['target_speciality'] = new
        try:
            conn.execute("ALTER TABLE pg_users ADD COLUMN IF NOT EXISTS neet_pg_score INTEGER")
            conn.commit()
        except Exception:
            conn.rollback()
        try:
            from pg_admin import allotments as _al
            _al.ensure(conn)
            before = dict(conn.execute("SELECT * FROM pg_users WHERE id = ?", (user_id,)).fetchone() or {})
        except Exception:
            conn.rollback(); before = {}
        sets = ', '.join(f"{k} = ?" for k in fields)
        conn.execute(f"UPDATE pg_users SET {sets}, updated_at = CURRENT_TIMESTAMP "
                     "WHERE id = ?", tuple(fields.values()) + (user_id,))
        if before:   # every field the team changed is logged (ranks since 2026-10-26, all fields since 2026-12-03)
            from pg_admin.data import profile_history as _PH
            _PH.log_changes(conn, user_id, before, fields, admin.get('name') or 'admin', 'admin')
        # The Home/Domicile State is LOCKED for the doctor and mirrored into
        # pg_doctor_states (role='home'), which drives the counselling home-state
        # choice list. The team can correct it here → keep both in sync so the
        # choice list follows. (founder 2026-09-25 — admin can fix a wrong state)
        st = fields.get('state')
        if st:
            home = conn.execute("SELECT id FROM pg_doctor_states WHERE user_id = ? "
                                "AND role = 'home'", (user_id,)).fetchone()
            if home:
                conn.execute("UPDATE pg_doctor_states SET state = ? WHERE user_id = ? "
                             "AND role = 'home'", (st, user_id))
            else:
                conn.execute("INSERT INTO pg_doctor_states (user_id, state, role, locked) "
                             "VALUES (?, ?, 'home', 1)", (user_id, st))
        conn.commit()
        flash('Profile saved.' + (' Home state updated.' if st else ''), 'success')
    except Exception as e:
        conn.rollback()
        logging.error("user_save: %s", e)
        flash('Could not save the profile.', 'error')
    finally:
        try:
            conn.close()
        except Exception:
            pass
    return redirect(url_for('pg_user_detail', user_id=user_id))


@login_required
def user_block(user_id):
    admin = _require_users_section("edit")
    if not admin:
        flash('Admin access required', 'error')
        return redirect(url_for('dashboard'))
    conn = get_db()
    try:
        conn.execute("UPDATE pg_users SET is_blocked = CASE WHEN COALESCE(is_blocked,0)=1 "
                     "THEN 0 ELSE 1 END, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                     (user_id,))
        conn.commit()
        flash('Access updated.', 'success')
    except Exception as e:
        conn.rollback()
        logging.error("user_block: %s", e)
        flash('Could not update access.', 'error')
    finally:
        try:
            conn.close()
        except Exception:
            pass
    return redirect(url_for('pg_user_detail', user_id=user_id))


@login_required
def user_grant_plan(user_id):
    """Put a doctor on a plan by hand — for a comp, a refund fix, or a sale closed
    over the phone before online payment exists."""
    admin = _require_users_section("edit")
    if not admin:
        flash('Admin access required', 'error')
        return redirect(url_for('dashboard'))

    plan_id = _int_or_none(request.form.get('plan_id'))
    if not plan_id:
        flash('Choose a plan first.', 'error')
        return redirect(url_for('pg_user_detail', user_id=user_id))

    conn = get_db()
    try:
        plan = conn.execute("SELECT * FROM pg_plans WHERE id = ?", (plan_id,)).fetchone()
        if not plan:
            flash('Plan not found.', 'error')
            return redirect(url_for('pg_user_detail', user_id=user_id))
        plan = dict(plan)

        days = _int_or_none(request.form.get('duration_days'))
        if days is None:
            days = plan.get('duration_days') or _PERIOD_DAYS.get(plan.get('billing_period'))
        expires = (datetime.utcnow() + timedelta(days=int(days))) if days else None

        # Only one plan can be live at a time, or entitlements become ambiguous.
        conn.execute("UPDATE pg_subscriptions SET status = 'cancelled', "
                     "cancelled_at = CURRENT_TIMESTAMP WHERE user_id = ? "
                     "AND status = 'active'", (user_id,))
        conn.execute(
            "INSERT INTO pg_subscriptions (user_id, plan_id, status, expires_at, "
            "price_paid, source, notes, granted_by) VALUES (?,?,?,?,?,?,?,?)",
            (user_id, plan_id, 'active', expires, 0, 'admin_grant',
             (request.form.get('notes') or '').strip(), admin.get('name') or ''))
        conn.commit()
        # For a counselling plan (Starter/Standard/Premium), also open the PGCP
        # onboarding form on the doctor's dashboard — the SAME bridge a paid self-upgrade
        # uses — so an admin upgrade doesn't leave them stuck on the old (free) profile.
        # (founder 2026-09-29)
        _onb = ''
        try:
            if (plan.get('plan_kind') == 'counselling'
                    and (plan.get('code') or '') not in ('pgcp_free', 'free')):
                from pg_admin.routes.api_pgcp import ensure_paid_invitation
                _du = conn.execute("SELECT id, mobile, name, email, "
                                   "COALESCE(is_team_member,0) AS is_team_member "
                                   "FROM pg_users WHERE id = ?", (user_id,)).fetchone()
                # Only REAL candidates get the onboarding form. A team member (staff) uses
                # the dashboard to counsel — they get Premium access but NO onboarding
                # form and NO PGCP invitation. (founder 2026-09-29)
                if _du and not (_du.get('is_team_member') or 0):
                    # comp=True: open the onboarding form but record NO payment (was
                    # mislabelled paid_online=1 / paid_amount=list price). (2026-10-16)
                    ensure_paid_invitation(conn, dict(_du), plan, None,
                                           '', source='admin-grant',
                                           client_type='internal', comp=True)
                    _onb = ' — they will now see the Premium onboarding form on their dashboard'
                elif _du and (_du.get('is_team_member') or 0):
                    _onb = ' — team member: Premium access granted, no onboarding form'
        except Exception as _e:
            try: conn.rollback()
            except Exception: pass
            logging.error("user_grant_plan onboarding bridge: %s", _e)
        when = expires.strftime('%d %b %Y') if expires else 'no expiry'
        flash(f"{plan['name']} granted ({when}).{_onb}", 'success')
    except Exception as e:
        conn.rollback()
        logging.error("user_grant_plan: %s", e)
        flash('Could not grant the plan.', 'error')
    finally:
        try:
            conn.close()
        except Exception:
            pass
    return redirect(url_for('pg_user_detail', user_id=user_id))


# ── Team members (staff) ──────────────────────────────────────────────────────
# 'Dr.' is the default for every doctor. Only accounts flagged here (via the
# add-employee picker or the convert button) are staff → shown without 'Dr.' and
# counted as Team, not clients. (founder 2026-09-28)
def _ensure_team_col(conn):
    try:
        conn.execute("ALTER TABLE pg_users ADD COLUMN IF NOT EXISTS is_team_member INTEGER DEFAULT 0")
        conn.commit()
    except Exception:
        try: conn.rollback()
        except Exception: pass


def _norm10(s):
    d = ''.join(ch for ch in str(s or '') if ch.isdigit())
    return d[-10:] if len(d) >= 10 else ''


@login_required
def user_set_team(user_id):
    """Mark / unmark a doctor account as a TEAM MEMBER (staff) — 'convert to employee'
    for an already-registered account (and undo)."""
    admin = _require_users_section("edit")
    if not admin:
        flash('Admin access required', 'error'); return redirect(url_for('dashboard'))
    val = 1 if (request.form.get('team') or '').strip() in ('1', 'on', 'true') else 0
    conn = get_db()
    try:
        _ensure_team_col(conn)
        conn.execute("UPDATE pg_users SET is_team_member = ?, updated_at = CURRENT_TIMESTAMP "
                     "WHERE id = ?", (val, user_id))
        if not val:   # no longer staff → no Counselling Desk either
            try:
                conn.execute("UPDATE pg_users SET desk_access = 0 WHERE id = ?", (user_id,))
            except Exception as _e:
                logging.warning("user_set_team desk reset: %s", _e)
        conn.commit()
        flash('Marked as a team member (staff) — shown without “Dr.”' if val
              else 'Unmarked — back to a regular doctor account (shows “Dr.”).', 'success')
    except Exception as e:
        conn.rollback(); logging.error("user_set_team: %s", e)
        flash('Could not update the team flag.', 'error')
    finally:
        try: conn.close()
        except Exception: pass
    return redirect(url_for('pg_user_detail', user_id=user_id))


@login_required
def user_set_desk(user_id):
    """Switch Counselling Desk access on/off for a TEAM MEMBER account. With it on, she
    sees the Desk on goocampus.in (Internal + Paid doctors, build choice lists, PDF +
    email). Founder/admins only. (founder 2026-10-15)"""
    admin = get_user()
    if not (admin and admin.get('is_admin')):
        flash('Only an admin can change Counselling Desk access.', 'error')
        return redirect(url_for('pg_user_detail', user_id=user_id))
    val = 1 if (request.form.get('desk') or '').strip() in ('1', 'on', 'true') else 0
    conn = get_db()
    try:
        from pg_admin.routes.desk_api import ensure_desk_columns
        ensure_desk_columns(conn, force=True)
        row = conn.execute("SELECT COALESCE(is_team_member,0) AS t FROM pg_users WHERE id = ?",
                           (user_id,)).fetchone()
        if val and not (row and row['t']):
            flash('Mark this account as a team member first — the Desk is for GooCampus staff only.', 'error')
        else:
            conn.execute("UPDATE pg_users SET desk_access = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                         (val, user_id))
            conn.commit()
            flash('Counselling Desk switched ON — they will see it on goocampus.in after their next page load.'
                  if val else 'Counselling Desk access removed.', 'success')
    except Exception as e:
        conn.rollback(); logging.error("user_set_desk: %s", e)
        flash('Could not update Counselling Desk access.', 'error')
    finally:
        try: conn.close()
        except Exception: pass
    return redirect(url_for('pg_user_detail', user_id=user_id))


@login_required
def employee_search():
    """GET /admin/pg/users/employee-search?q= → active employees for the add-employee
    picker. Reads phone fields via dict.get so a missing column can't error the query."""
    from flask import jsonify
    admin = _require_users_section("view")
    if not admin:
        return jsonify([]), 403
    q = (request.args.get('q') or '').strip()
    if len(q) < 2:
        return jsonify([])
    conn = get_db()
    out = []
    try:
        like = f"%{q}%"
        rows = conn.execute(
            "SELECT * FROM employees WHERE COALESCE(is_active,1)=1 "
            "AND (COALESCE(name,'') ILIKE ? OR COALESCE(emp_code,'') ILIKE ?) "
            "ORDER BY name LIMIT 20", (like, like)).fetchall()
        for r in rows:
            d = dict(r)
            mob = (_norm10(d.get('official_number')) or _norm10(d.get('phone'))
                   or _norm10(d.get('personal_phone')))
            if not mob:
                continue
            out.append({'name': d.get('name') or '', 'emp_code': d.get('emp_code') or '',
                        'mobile': mob, 'email': d.get('email') or d.get('personal_email') or ''})
    except Exception as e:
        logging.error("employee_search: %s", e)
    finally:
        try: conn.close()
        except Exception: pass
    return jsonify(out)


@login_required
def add_employee():
    """POST /admin/pg/users/add-employee — add a staff member as a Team account:
    find-or-create their pg_users row by last-10 mobile (so their OTP login links up),
    flag is_team_member=1, backfill name/email, and grant the chosen plan."""
    admin = _require_users_section("edit")
    if not admin:
        flash('Admin access required', 'error'); return redirect(url_for('dashboard'))
    mob = _norm10(request.form.get('mobile'))
    name = (request.form.get('name') or '').strip()[:120]
    email = (request.form.get('email') or '').strip()[:200]
    plan_id = _int_or_none(request.form.get('plan_id'))
    if not mob:
        flash('Pick a staff member with a valid mobile number.', 'error')
        return redirect(url_for('pg_users_admin'))
    conn = get_db()
    uid = None
    try:
        _ensure_team_col(conn)
        row = conn.execute(
            "SELECT id FROM pg_users WHERE "
            "RIGHT(regexp_replace(COALESCE(mobile,''),'[^0-9]','','g'),10) = ? "
            "ORDER BY id ASC LIMIT 1", (mob,)).fetchone()
        if row:
            uid = row['id']
            conn.execute("UPDATE pg_users SET is_team_member = 1, "
                         "name = COALESCE(NULLIF(name,''), ?), "
                         "email = COALESCE(NULLIF(email,''), ?), "
                         "updated_at = CURRENT_TIMESTAMP WHERE id = ?", (name, email, uid))
        else:
            uid = conn.execute(
                "INSERT INTO pg_users (mobile, name, email, is_team_member, created_at) "
                "VALUES (?, ?, ?, 1, CURRENT_TIMESTAMP) RETURNING id",
                (mob, name, email)).fetchone()['id']
        conn.commit()
        # Grant the chosen plan via the same admin_grant path as a manual grant.
        if plan_id:
            plan = conn.execute("SELECT * FROM pg_plans WHERE id = ?", (plan_id,)).fetchone()
            if plan:
                plan = dict(plan)
                days = plan.get('duration_days') or _PERIOD_DAYS.get(plan.get('billing_period'))
                expires = (datetime.utcnow() + timedelta(days=int(days))) if days else None
                conn.execute("UPDATE pg_subscriptions SET status='cancelled', "
                             "cancelled_at=CURRENT_TIMESTAMP WHERE user_id = ? AND status='active'",
                             (uid,))
                conn.execute("INSERT INTO pg_subscriptions (user_id, plan_id, status, expires_at, "
                             "price_paid, source, notes, granted_by) VALUES (?,?,?,?,?,?,?,?)",
                             (uid, plan_id, 'active', expires, 0, 'admin_grant', 'team member',
                              admin.get('name') or ''))
                conn.commit()
                # NOTE: no PGCP onboarding bridge here — this flow is only ever a TEAM
                # MEMBER (staff), who gets Premium access to USE the product, not an
                # onboarding form. (founder 2026-09-29)
        flash(f'{name or "Team member"} added as staff (no “Dr.”).', 'success')
    except Exception as e:
        conn.rollback(); logging.error("add_employee: %s", e)
        flash('Could not add the team member.', 'error')
    finally:
        try: conn.close()
        except Exception: pass
    return redirect(url_for('pg_user_detail', user_id=uid) if uid else url_for('pg_users_admin'))


@login_required
def subscription_cancel(sub_id):
    admin = _require_users_section("edit")
    if not admin:
        flash('Admin access required', 'error')
        return redirect(url_for('dashboard'))
    conn = get_db()
    uid = None
    try:
        row = conn.execute("SELECT user_id FROM pg_subscriptions WHERE id = ?",
                           (sub_id,)).fetchone()
        uid = (row or {}).get('user_id')
        conn.execute("UPDATE pg_subscriptions SET status = 'cancelled', "
                     "cancelled_at = CURRENT_TIMESTAMP WHERE id = ?", (sub_id,))
        conn.commit()
        flash('Subscription cancelled — the doctor drops back to the free plan.',
              'success')
    except Exception as e:
        conn.rollback()
        logging.error("subscription_cancel: %s", e)
        flash('Could not cancel that subscription.', 'error')
    finally:
        try:
            conn.close()
        except Exception:
            pass
    return redirect(url_for('pg_user_detail', user_id=uid) if uid
                    else url_for('pg_users_admin'))


@login_required
def user_reset_usage(user_id):
    """Clear a doctor's counters — the support fix for "it says I've used my 3 PDFs
    but I only opened one"."""
    admin = _require_users_section("edit")
    if not admin:
        flash('Admin access required', 'error')
        return redirect(url_for('dashboard'))
    code = (request.form.get('feature_code') or '').strip()
    conn = get_db()
    try:
        if code:
            conn.execute("DELETE FROM pg_usage_items WHERE user_id = ? AND "
                         "feature_code = ?", (user_id, code))
        else:
            conn.execute("DELETE FROM pg_usage_items WHERE user_id = ?", (user_id,))
        conn.commit()
        flash('Usage reset.', 'success')
    except Exception as e:
        conn.rollback()
        logging.error("user_reset_usage: %s", e)
        flash('Could not reset usage.', 'error')
    finally:
        try:
            conn.close()
        except Exception:
            pass
    return redirect(url_for('pg_user_detail', user_id=user_id))


def plan_diag():
    """GET /admin/pg/diag/plan?mobile=… — every pg_users row for a mobile + each one's
    active plan. Reveals duplicate accounts / which record got the grant. (founder 2026-09-22)"""
    import re as _re
    admin = _require_admin()
    if not admin:
        flash('Admin access required', 'error'); return redirect(url_for('dashboard'))
    from flask import Response
    # ── Token lookup: what user + plan does the goocampus.in session token resolve to? ──
    token = (request.args.get('token') or '').strip()
    if token:
        from pg_admin.routes.api import _pg_user_by_token
        conn = get_db()
        out = [f"Token lookup: …{token[-8:]}"]
        try:
            u = _pg_user_by_token(conn, token)
            if not u:
                out.append("→ TOKEN INVALID/EXPIRED. The API would return 401 → the frontend falls "
                           "back to Free. Re-login on goocampus.in to mint a fresh token.")
            else:
                u = dict(u)
                out.append(f"→ resolves to user_id={u.get('id')}  name={u.get('name')!r}  "
                           f"mobile={u.get('mobile')!r}")
                sub = conn.execute(
                    "SELECT s.status, p.name AS plan_name, p.code AS plan_code, p.plan_kind "
                    "FROM pg_subscriptions s JOIN pg_plans p ON p.id = s.plan_id "
                    "WHERE s.user_id = ? AND s.status='active' "
                    "AND (s.expires_at IS NULL OR s.expires_at > CURRENT_TIMESTAMP) "
                    "ORDER BY s.id DESC LIMIT 1", [u['id']]).fetchone()
                if sub:
                    sub = dict(sub)
                    out.append(f"→ THIS TOKEN'S PLAN: {sub['plan_name']} ({sub['plan_code']}, "
                               f"kind={sub['plan_kind']})  ← what /api/pg/entitlements returns for it")
                else:
                    out.append("→ THIS TOKEN'S PLAN: Free (no active paid subscription on this user)."
                               "  If this user_id is NOT the one you granted Starter to, that's the bug.")
        finally:
            conn.close()
        return Response("\n".join(out), mimetype='text/plain')
    mobile = (request.args.get('mobile') or '').strip()
    digits = _re.sub(r'\D', '', mobile)[-10:]
    conn = get_db()
    rows = []
    try:
        users = conn.execute(
            "SELECT id, name, mobile, email, created_at FROM pg_users "
            "WHERE RIGHT(regexp_replace(COALESCE(mobile,''),'\\D','','g'),10) = ? ORDER BY id",
            [digits]).fetchall() if digits else []
        for u in users:
            subs = [dict(s) for s in conn.execute(
                "SELECT s.id, s.status, s.expires_at, s.source, s.created_at, p.name AS plan_name, "
                "p.code AS plan_code FROM pg_subscriptions s LEFT JOIN pg_plans p ON p.id = s.plan_id "
                "WHERE s.user_id = ? ORDER BY s.id DESC", [u['id']]).fetchall()]
            active = next((x for x in subs if x['status'] == 'active'
                           and (x['expires_at'] is None or True)), None)
            rows.append({'user': dict(u), 'active': active, 'subs': subs})
    finally:
        conn.close()
    # plain-text so it's readable without a template
    out = [f"Mobile query: {mobile}  (matching last-10: {digits})",
           f"pg_users records found: {len(rows)}", ""]
    for r in rows:
        u = r['user']
        out.append(f"• user_id={u['id']}  name={u.get('name')!r}  mobile={u.get('mobile')!r}  "
                   f"created={u.get('created_at')}")
        if r['active']:
            a = r['active']
            out.append(f"    ACTIVE PLAN: {a.get('plan_name')} ({a.get('plan_code')})  "
                       f"source={a.get('source')}  expires={a.get('expires_at')}")
        else:
            out.append("    ACTIVE PLAN: (none → free tier)")
        for s in r['subs']:
            out.append(f"    sub#{s['id']} {s['status']} {s.get('plan_name')} "
                       f"src={s.get('source')} created={s.get('created_at')}")
        out.append("")
    if not rows:
        out.append("→ No pg_users record for this mobile. The doctor must log in on goocampus.in "
                   "with this exact number first (OTP), which creates the account.")
    from flask import Response
    return Response("\n".join(out), mimetype='text/plain')


@login_required
def team_link_check():
    """Which team members (staff) are properly linked to an ACTIVE employee — by MOBILE
    (last-10), not name. Green = their account mobile matches an active employee; red =
    no match (flagged staff but not an active employee, or their goocampus.in number
    differs from HR). Read-only audit — nothing is changed. (founder 2026-09-29)"""
    admin = _require_admin()
    if not admin:
        flash('Admin access required', 'error'); return redirect(url_for('dashboard'))
    conn = get_db()
    matched, unmatched = [], []
    try:
        team = [dict(r) for r in conn.execute(
            "SELECT id, name, mobile FROM pg_users WHERE COALESCE(is_team_member,0)=1 "
            "ORDER BY LOWER(COALESCE(name,''))").fetchall()]
        emp_by_m10 = {}
        for e in conn.execute("SELECT * FROM employees WHERE COALESCE(is_active,1)=1").fetchall():
            d = dict(e)
            for f in ('official_number', 'phone', 'personal_phone'):
                m = _norm10(d.get(f))
                if m and m not in emp_by_m10:
                    emp_by_m10[m] = (d.get('name') or '', d.get('emp_code') or '')
        for tm in team:
            m10 = _norm10(tm.get('mobile'))
            hit = emp_by_m10.get(m10)
            row = {'name': tm.get('name') or '(no name)', 'mobile': m10 or '(none)',
                   'id': tm['id'], 'emp': hit}
            (matched if hit else unmatched).append(row)
    finally:
        try: conn.close()
        except Exception: pass
    import html as _h

    def _tr(r, ok):
        emp = (f"{_h.escape(r['emp'][0])} ({_h.escape(r['emp'][1])})" if r['emp'] else '—')
        badge = ("<span style='color:#166534;font-weight:700'>&#10003; linked</span>" if ok
                 else "<span style='color:#b91c1c;font-weight:700'>&#9888; no match</span>")
        return (f"<tr><td style='padding:8px 12px;border-top:1px solid #eee'>"
                f"<a href='/admin/pg/users/{r['id']}' style='color:#1e3a5f;font-weight:600;text-decoration:none'>{_h.escape(r['name'])}</a></td>"
                f"<td style='padding:8px 12px;border-top:1px solid #eee'>{_h.escape(r['mobile'])}</td>"
                f"<td style='padding:8px 12px;border-top:1px solid #eee'>{emp}</td>"
                f"<td style='padding:8px 12px;border-top:1px solid #eee'>{badge}</td></tr>")
    hdr = ("<tr style='background:#f8fafc'><th style='text-align:left;padding:8px 12px'>Name</th>"
           "<th style='text-align:left;padding:8px 12px'>Mobile</th>"
           "<th style='text-align:left;padding:8px 12px'>Matched employee</th>"
           "<th style='text-align:left;padding:8px 12px'>Status</th></tr>")
    body = [
        "<div style='font-family:system-ui,sans-serif;max-width:840px;margin:32px auto;padding:0 16px;color:#1e293b'>",
        "<h2>Team members &#8596; employee link</h2>",
        "<p style='color:#64748b;font-size:.9rem'>Team members link to your active-employee list by <b>mobile number</b> (not name), "
        "so a name mismatch doesn't matter. Green = the account's mobile matches an active employee. "
        "Red = no match — either they were flagged staff but aren't an active employee, or their goocampus.in number differs from HR.</p>",
        f"<p><b>{len(matched)}</b> linked &middot; <b style='color:#b91c1c'>{len(unmatched)}</b> not matched &middot; "
        f"{len(matched)+len(unmatched)} total team members.</p>",
    ]
    if unmatched:
        body.append("<h3 style='color:#b91c1c'>Not matched to an active employee</h3>"
                    "<table style='width:100%;border-collapse:collapse;border:1px solid #eee;border-radius:8px;overflow:hidden'>" + hdr)
        body += [_tr(r, False) for r in unmatched]
        body.append("</table>")
    body.append("<h3 style='color:#166534;margin-top:1.4rem'>Linked</h3>"
                "<table style='width:100%;border-collapse:collapse;border:1px solid #eee;border-radius:8px;overflow:hidden'>" + hdr)
    body += [_tr(r, True) for r in matched] or ["<tr><td colspan='4' style='padding:12px;color:#94a3b8'>None yet.</td></tr>"]
    body.append("</table></div>")
    return "\n".join(body)


# ── Speciality interest: match what doctors typed earlier to the new dropdown (founder 2026-12-03) ──
@login_required
def speciality_match():
    """GET: preview — every distinct old 'Target speciality' text, how many doctors typed it and the dropdown
    speciality(ies) it would become. POST (admin): fill target_spec_1..3 ONLY for doctors whose three new fields
    are still empty; the old typed text is never changed. Nothing is saved on GET."""
    from html import escape
    from pg_admin.data import speciality_interest as _SI
    admin = _require_admin()
    if not admin:
        flash('Admin access required', 'error')
        return redirect(url_for('dashboard'))
    conn = get_db()
    try:
        _SI.ensure_cols(conn)
        rows = [dict(r) for r in conn.execute(
            "SELECT id, target_speciality FROM pg_users WHERE COALESCE(TRIM(target_speciality),'') <> '' "
            "AND COALESCE(target_spec_1,'') = '' AND COALESCE(target_spec_2,'') = '' AND COALESCE(target_spec_3,'') = ''"
        ).fetchall()]
        groups = {}
        for r in rows:
            t = ' '.join((r['target_speciality'] or '').split())
            g = groups.setdefault(t.lower(), {'text': t, 'ids': [], 'match': _SI.guess(t)})
            g['ids'].append(r['id'])
        if request.method == 'POST' and request.form.get('action') == 'clear_unmatched':
            # founder 2026-12-03: entries with no speciality ('Any', 'Yet not decided') are cleared; the typed text is
            # kept in target_speciality_typed (never shown), so nothing is lost
            n = 0
            for g in groups.values():
                if g['match']:
                    continue
                for uid in g['ids']:
                    conn.execute("UPDATE pg_users SET target_speciality_typed = target_speciality, target_speciality = '', "
                                 "updated_by = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? "
                                 "AND COALESCE(target_spec_1,'') = '' AND COALESCE(target_spec_2,'') = '' "
                                 "AND COALESCE(target_spec_3,'') = '' AND COALESCE(target_speciality_typed,'') = ''",
                                 ((admin.get('name') or 'admin') + ' (speciality clear)', uid))
                    n += 1
            conn.commit()
            flash(f'Cleared the typed speciality of {n} doctors that matched no speciality.', 'success')
            return redirect('/admin/pg/users/speciality-match')
        if request.method == 'POST':
            n = 0
            for g in groups.values():
                if not g['match']:
                    continue
                specs = (g['match'] + ['', '', ''])[:3]
                for uid in g['ids']:
                    conn.execute("UPDATE pg_users SET target_spec_1 = ?, target_spec_2 = ?, target_spec_3 = ?, "
                                 "updated_by = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? "
                                 "AND COALESCE(target_spec_1,'') = '' AND COALESCE(target_spec_2,'') = '' "
                                 "AND COALESCE(target_spec_3,'') = ''",
                                 (specs[0], specs[1], specs[2], (admin.get('name') or 'admin') + ' (speciality match)', uid))
                    n += 1
            conn.commit()
            flash(f'Filled the speciality priorities for {n} doctors from what they typed earlier. '
                  'Their typed text is unchanged.', 'success')
            return redirect('/admin/pg/users/speciality-match')
        items = sorted(groups.values(), key=lambda g: (not g['match'], -len(g['ids']), g['text'].lower()))
        matched = sum(len(g['ids']) for g in items if g['match'])
        unmatched = sum(len(g['ids']) for g in items if not g['match'])
    except Exception as e:
        conn.rollback()
        logging.error("speciality_match: %s", e)
        flash('Could not load the speciality list.', 'error')
        return redirect('/admin/pg/users')
    finally:
        conn.close()
    trs = ''.join(
        f"<tr><td>{len(g['ids'])}</td><td>{escape(g['text'])}</td>"
        f"<td>{'<br>'.join(f'{i + 1}. ' + escape(m) for i, m in enumerate(g['match'])) or '<span style=color:#b45309>No match — stays as typed; the team can pick it on the profile</span>'}</td></tr>"
        for g in items)
    return (f"""<!doctype html><html><head><meta charset="utf-8"><title>Speciality matching</title>
<style>body{{font-family:system-ui,sans-serif;max-width:1000px;margin:24px auto;padding:0 16px;color:#1f2937}}
table{{border-collapse:collapse;width:100%;font-size:14px}}td,th{{border-bottom:1px solid #e5e7eb;padding:6px 8px;text-align:left;vertical-align:top}}
th{{background:#1e3a5f;color:#fff}}.btn{{background:#F58220;color:#fff;border:0;padding:10px 16px;border-radius:6px;font-size:15px;cursor:pointer}}</style></head><body>
<p><a href="/admin/pg/users">← Registered Doctors</a></p>
<h2>Speciality matching — preview</h2>
<p>Doctors who typed a target speciality earlier but have no priorities set yet: <b>{matched + unmatched}</b>.
<b>{matched}</b> can be matched to the dropdown (first speciality typed = priority 1); <b>{unmatched}</b> have no match and stay as typed.
Applying fills only the three new fields of these doctors; the text they typed is not changed. Fees stay empty.</p>
<form method="POST" onsubmit="return confirm('Fill the speciality priorities for {matched} doctors?')"><button class="btn" {'disabled' if not matched else ''}>Apply the {matched} matches</button></form>
<form method="POST" style="margin-top:8px" onsubmit="return confirm('Clear what {unmatched} doctors typed (no speciality matched)?')"><input type="hidden" name="action" value="clear_unmatched"><button class="btn" style="background:#6b7280" {'disabled' if not unmatched else ''}>Clear the {unmatched} unmatched entries</button></form>
<table style="margin-top:16px"><tr><th>Doctors</th><th>They typed</th><th>Becomes</th></tr>{trs}</table></body></html>""")
