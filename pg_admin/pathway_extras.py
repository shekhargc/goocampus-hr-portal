"""International pathways: Level 2 extras (founder 2026-12-17).

1. PATHWAY COST: what a doctor typically pays from India to licence + job, per country and route. Every cost item
   (official fees and clearly marked industry estimates) lives in the back end (admin → International Pathways →
   Pathway Costs). The doctor sees only ONE approximate overall range ("about ₹4.5 – 6 lakh"), plus what it covers
   and what it doesn't (GooCampus services are never included: "ask us"). Items are imported from the Mac research
   files (X-News-Key) and can be corrected in admin; an admin correction is never overwritten by a re-import.
2. DISCLAIMER: one editable text (pg_kv intl_disclaimer) shown on every pathway screen.
3. "IS SOMETHING WRONG?" REPORTS: doctors flag information they think is wrong → admin → Info Corrections queue.
4. FOREIGN MBBS UNIVERSITIES: a dropdown list for FMGs (pg_foreign_colleges), imported from sourced research.
5. PORTFOLIO SEED: what the doctor tells the planner (MBBS college / year, PG) fills an empty Portfolio Education.

Tables (created once per process): pg_pathway_cost_items, pg_pathway_cost_routes, pg_pathway_reports,
pg_foreign_colleges.
"""
import json
import logging
import re
from datetime import datetime, timedelta

from flask import request, jsonify, render_template, redirect, url_for, flash

from db import get_db

logger = logging.getLogger(__name__)
_READY = {'done': False}

CATEGORIES = [('exam', 'Licensing exams'), ('registration', 'Registration & licence applications'),
              ('verification', 'Document verification (PSV)'), ('documents', 'Certificates, attestation & translation'),
              ('english_test', 'Language tests'), ('training', 'Courses (BLS / ACLS etc.)'),
              ('prep', 'Exam preparation'), ('travel', 'Travel for exams / interviews'), ('visa', 'Visa'),
              ('relocation', 'Relocation'), ('other', 'Other')]
CAT_LABEL = dict(CATEGORIES)
KINDS = {'official': 'Official fee', 'industry_estimate': 'Industry estimate'}
PAYERS = ('doctor', 'employer', 'varies')
REPORT_STATUSES = ['New', 'Checking', 'Fixed', 'Not an error', 'Closed']
REPORT_OPEN = ('New', 'Checking')
DEFAULT_DISCLAIMER = (
    "This information is researched by GooCampus from official sources and is checked regularly, but rules, fees "
    "and timelines change. Always confirm on the official website of the regulator or exam body before you make a "
    "decision or pay any fee. Costs shown are approximate and do not include GooCampus services. "
    "If you think something here is wrong, please tell us using “Report an error”.")
COUNTRY_LABELS = {'uae': 'UAE', 'saudi': 'Saudi Arabia', 'australia': 'Australia', 'qatar': 'Qatar',
                  'germany': 'Germany', 'canada': 'Canada', 'usmle': 'USA (USMLE)', 'usa': 'USA (USMLE)'}


def ensure(conn):
    if _READY['done']:
        return
    conn.execute("SET LOCAL lock_timeout = '3s'")
    conn.execute('''CREATE TABLE IF NOT EXISTS pg_pathway_cost_routes (
        country TEXT NOT NULL, route TEXT NOT NULL, label TEXT DEFAULT '', verified_on TEXT DEFAULT '',
        fx TEXT DEFAULT '{}', total_note TEXT DEFAULT '', excludes TEXT DEFAULT '[]',
        updated_by TEXT DEFAULT '', updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (country, route))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS pg_pathway_cost_items (
        id SERIAL PRIMARY KEY, country TEXT NOT NULL, route TEXT NOT NULL, key TEXT NOT NULL, label TEXT DEFAULT '',
        category TEXT DEFAULT 'other', kind TEXT DEFAULT 'official', amount_min NUMERIC(14,2), amount_max NUMERIC(14,2),
        currency TEXT DEFAULT 'INR', inr_min NUMERIC(14,0), inr_max NUMERIC(14,0), required TEXT DEFAULT 'true',
        payer TEXT DEFAULT 'doctor', in_min BOOLEAN DEFAULT TRUE, in_max BOOLEAN DEFAULT TRUE, source TEXT DEFAULT '', note TEXT DEFAULT '',
        sort_order INTEGER DEFAULT 0, is_active BOOLEAN DEFAULT TRUE, admin_edited BOOLEAN DEFAULT FALSE,
        updated_by TEXT DEFAULT '', updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, UNIQUE (country, route, key))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS pg_pathway_reports (
        id SERIAL PRIMARY KEY, user_id INTEGER, name TEXT DEFAULT '', mobile TEXT DEFAULT '', country TEXT DEFAULT '',
        stage_id INTEGER, stage_title TEXT DEFAULT '', section TEXT DEFAULT '', message TEXT DEFAULT '',
        status TEXT DEFAULT 'New', notes TEXT DEFAULT '[]', created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_by TEXT DEFAULT '', updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS pg_foreign_colleges (
        id SERIAL PRIMARY KEY, country TEXT NOT NULL, city TEXT DEFAULT '', name TEXT NOT NULL,
        aliases TEXT DEFAULT '[]', source TEXT DEFAULT '', is_active BOOLEAN DEFAULT TRUE,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, UNIQUE (country, name))''')
    conn.commit()
    _READY['done'] = True


def _s(v, n=300):
    return re.sub(r'\s+', ' ', str(v or '')).strip()[:n]


def _num(v):
    try:
        return float(v) if v not in (None, '') else None
    except (TypeError, ValueError):
        return None


def _jl(v):
    try:
        x = json.loads(v or '[]')
        return x if isinstance(x, list) else []
    except Exception:
        return []


def _jd(v):
    try:
        x = json.loads(v or '{}')
        return x if isinstance(x, dict) else {}
    except Exception:
        return {}


def _req(v):
    """required → 'true' | 'conditional' | 'false' (stored as text)."""
    s = str(v).strip().lower()
    return 'true' if s in ('true', '1', 'yes') else 'conditional' if s == 'conditional' else 'false'


def _default_counts(required, payer):
    """(in the lower figure, in the upper figure). Lower = what every doctor must pay themselves; upper adds the
    'sometimes needed' items and those whose payer varies. Employer-paid items count in neither."""
    return (required == 'true' and payer == 'doctor',
            required in ('true', 'conditional') and payer != 'employer')


def _inr(amount, cur, fx):
    if amount is None:
        return None
    cur = (cur or 'INR').upper()
    if cur == 'INR':
        return round(amount)
    rate = _num((fx.get('rates_to_inr') or {}).get(cur))
    return round(amount * rate) if rate else None


# ── pathway cost ──────────────────────────────────────────────────────────────
def _lakh(n):
    """₹ amount → doctor-friendly text: 85,000 → '₹85,000'; 4,62,000 → '₹4.6 lakh'."""
    if n is None:
        return ''
    if n >= 100000:
        v = round(n / 100000, 1)
        return f"₹{v:g} lakh"
    return '₹{:,}'.format(int(round(n / 1000.0) * 1000))


def route_totals(conn, country, route):
    rows = conn.execute("SELECT * FROM pg_pathway_cost_items WHERE country = ? AND route = ? AND is_active "
                        "ORDER BY sort_order, id", (country, route)).fetchall()
    lo = hi = 0
    cats, missing = [], 0
    for r in rows:
        if not (r['in_min'] or r['in_max']):
            continue
        a, b = r['inr_min'], r['inr_max']
        if a is None and b is None:
            missing += 1
            continue
        if r['in_min']:
            lo += float(a if a is not None else b)
        if r['in_max']:
            hi += float(b if b is not None else a)
        if r['category'] not in cats:
            cats.append(r['category'])
    return {'inr_min': round(lo), 'inr_max': round(hi), 'categories': cats, 'unpriced': missing, 'items': len(rows)}


def _cost_route_key(conn, country, route, reg):
    keys = [k for k in (f"{reg}_{route}" if reg and route else '', route, reg, 'all') if k]
    for k in keys:
        if conn.execute("SELECT 1 FROM pg_pathway_cost_items WHERE country = ? AND route = ? AND is_active LIMIT 1",
                        (country, k)).fetchone():
            return k
    return None


def cost_estimate(conn, country, route, reg=''):
    """The ONE figure the doctor sees: approximate overall cost of this pathway (rounded), what it covers, what not."""
    try:
        ensure(conn)
        key = _cost_route_key(conn, country, route, reg)
        if key:
            t = route_totals(conn, country, key)
        else:
            # no authority chosen yet (UAE: dha_gp / doh_gp …): the range across every authority for this route
            keys = [r['route'] for r in conn.execute(
                "SELECT DISTINCT route FROM pg_pathway_cost_items WHERE country = ? AND is_active AND route LIKE ?",
                (country, '%\\_' + route)).fetchall()] if route else []
            ts = [route_totals(conn, country, k) for k in keys]
            ts = [x for x in ts if x['inr_max']]
            if not ts:
                return None
            key = keys[0]
            cats = []
            for x in ts:
                cats += [c for c in x['categories'] if c not in cats]
            t = {'inr_min': min(x['inr_min'] for x in ts), 'inr_max': max(x['inr_max'] for x in ts), 'categories': cats}
        if not t['inr_max']:
            return None
        meta = conn.execute("SELECT * FROM pg_pathway_cost_routes WHERE country = ? AND route = ?",
                            (country, key)).fetchone()
        lo, hi = (int(round(t['inr_min'] / 5000.0) * 5000), int(round(t['inr_max'] / 5000.0) * 5000))
        excl = _jl(meta['excludes']) if meta else []
        if not any('GooCampus' in str(x) for x in excl):
            excl = ['GooCampus services (talk to us for our support packages)'] + excl
        return {'route_key': key, 'inr_min': lo, 'inr_max': hi,
                'text': (f"About {_lakh(lo)} – {_lakh(hi)}" if lo != hi else f"About {_lakh(hi)}"),
                'covers': [CAT_LABEL.get(c, c) for c in t['categories']], 'not_included': excl,
                'verified_on': (meta['verified_on'] if meta else '') or '',
                'note': 'Approximate. Official fees where published, otherwise typical market prices. '
                        'Fees change and depend on your choices; confirm on the official websites.'}
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logger.error("cost estimate: %s", e)
        return None


def disclaimer(conn):
    from pg_admin.ebooks import _kv
    return _kv(conn, 'intl_disclaimer', '') or DEFAULT_DISCLAIMER


def api_costs_import():
    """POST /api/pg/pathway/costs/import (X-News-Key) {country, verified_on, fx:{rates_to_inr}, routes:{route:{label?,
    items:[{key,label,category,kind,amount_min,amount_max,currency,inr_min,inr_max,required,payer,source,note,
    in_total?}], total_note, excludes:[]}}} → upserts every item by (country, route, key). Items the team corrected in
    admin are never overwritten. Returns the recomputed totals per route next to the file's own totals."""
    from pg_admin.routes.api_news_ingest import _ok
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    d = request.get_json(silent=True) or {}
    country = _s(d.get('country'), 20).lower()
    routes = d.get('routes') or {}
    if not country or not isinstance(routes, dict) or not routes:
        return jsonify({'ok': False, 'error': 'need country + routes'}), 400
    fx = d.get('fx') if isinstance(d.get('fx'), dict) else {}
    conn = get_db()
    try:
        ensure(conn)
        out = {}
        for route, rd in routes.items():
            route = _s(route, 40).lower()
            if not route or not isinstance(rd, dict):
                continue
            conn.execute("INSERT INTO pg_pathway_cost_routes (country, route, label, verified_on, fx, total_note, "
                         "excludes, updated_by) VALUES (?, ?, ?, ?, ?, ?, ?, 'import') ON CONFLICT (country, route) DO "
                         "UPDATE SET label = EXCLUDED.label, verified_on = EXCLUDED.verified_on, fx = EXCLUDED.fx, "
                         "total_note = EXCLUDED.total_note, excludes = EXCLUDED.excludes, updated_by = 'import', "
                         "updated_at = CURRENT_TIMESTAMP",
                         (country, route, _s(rd.get('label'), 120), _s(d.get('verified_on'), 20),
                          json.dumps(fx, ensure_ascii=False), str(rd.get('total_note') or '')[:2000],
                          json.dumps([str(x)[:200] for x in (rd.get('excludes') or [])], ensure_ascii=False)))
            for i, it in enumerate(rd.get('items') or []):
                key = _s(it.get('key'), 60).lower()
                if not key:
                    continue
                req = _req(it.get('required', True))
                payer = it.get('payer') if it.get('payer') in PAYERS else 'doctor'
                cat = it.get('category') if it.get('category') in CAT_LABEL else 'other'
                kind = it.get('kind') if it.get('kind') in KINDS else 'industry_estimate'
                amin, amax = _num(it.get('amount_min', it.get('amount'))), _num(it.get('amount_max', it.get('amount')))
                cur = _s(it.get('currency'), 5).upper() or 'INR'
                imin = _num(it.get('inr_min'))
                imax = _num(it.get('inr_max'))
                imin = imin if imin is not None else _inr(amin, cur, fx)
                imax = imax if imax is not None else _inr(amax, cur, fx)
                dmin, dmax = _default_counts(req, payer)
                cmin = bool(it['in_min']) if 'in_min' in it else dmin
                cmax = bool(it['in_max']) if 'in_max' in it else (bool(it['in_total']) if 'in_total' in it else dmax)
                conn.execute(
                    "INSERT INTO pg_pathway_cost_items (country, route, key, label, category, kind, amount_min, amount_max, "
                    "currency, inr_min, inr_max, required, payer, in_min, in_max, source, note, sort_order, updated_by) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'import') ON CONFLICT (country, route, key) DO UPDATE SET "
                    "label = EXCLUDED.label, category = EXCLUDED.category, kind = EXCLUDED.kind, "
                    "amount_min = EXCLUDED.amount_min, amount_max = EXCLUDED.amount_max, currency = EXCLUDED.currency, "
                    "inr_min = EXCLUDED.inr_min, inr_max = EXCLUDED.inr_max, required = EXCLUDED.required, "
                    "payer = EXCLUDED.payer, in_min = EXCLUDED.in_min, in_max = EXCLUDED.in_max, source = EXCLUDED.source, "
                    "note = EXCLUDED.note, "
                    "sort_order = EXCLUDED.sort_order, is_active = TRUE, updated_by = 'import', "
                    "updated_at = CURRENT_TIMESTAMP WHERE NOT pg_pathway_cost_items.admin_edited",
                    (country, route, key, _s(it.get('label'), 200), cat, kind, amin, amax, cur, imin, imax, req, payer,
                     cmin, cmax, str(it.get('source') or '')[:1500], str(it.get('note') or '')[:1000], i + 1))
            t = route_totals(conn, country, route)
            out[route] = {'items': t['items'], 'portal_total': [t['inr_min'], t['inr_max']],
                          'file_total': [rd.get('total_inr_min'), rd.get('total_inr_max')], 'unpriced': t['unpriced']}
        conn.commit()
        return jsonify({'ok': True, 'country': country, 'routes': out})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logger.error("pathway costs import: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


# ── doctor: "Report an error" ─────────────────────────────────────────────────
def api_report():
    """POST /api/pg/pathway/report {country, stage_id?, section?, message} (doctor, International gate) → saved for the
    team (admin → International Pathways → Info Corrections). At most 20 a day per doctor."""
    from pg_admin import ebooks as EB
    d = request.get_json(silent=True) or {}
    country = _s(d.get('country'), 20).lower()
    msg = str(d.get('message') or '').strip()[:1500]
    if len(msg) < 5:
        return jsonify({'ok': False, 'error': 'message_too_short'}), 400
    conn = get_db()
    try:
        EB.ensure(conn)
        ensure(conn)
        u, err = EB._doctor(conn)
        if err:
            return err
        if not EB.gate(conn, u)[0]:
            return jsonify({'ok': False, 'error': 'not_found'}), 404
        n = conn.execute("SELECT COUNT(*) AS n FROM pg_pathway_reports WHERE user_id = ? AND created_at > "
                         "CURRENT_TIMESTAMP - INTERVAL '1 day'", (u['id'],)).fetchone()['n']
        if n >= 20:
            return jsonify({'ok': False, 'error': 'too_many'}), 429
        sid, stitle = None, ''
        try:
            sid = int(d.get('stage_id')) if d.get('stage_id') not in (None, '') else None
        except (TypeError, ValueError):
            sid = None
        if sid:
            r = conn.execute("SELECT title FROM pg_pathway_stages WHERE id = ?", (sid,)).fetchone()
            stitle = r['title'] if r else ''
            if not r:
                sid = None
        conn.execute("INSERT INTO pg_pathway_reports (user_id, name, mobile, country, stage_id, stage_title, section, "
                     "message) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (u['id'], _s(u.get('name'), 120), str(u.get('mobile') or '')[:20], country, sid, stitle[:200],
                      _s(d.get('section'), 120), msg))
        conn.commit()
        return jsonify({'ok': True, 'message': 'Thank you. Our team will check this and correct it if needed.'})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logger.error("pathway report: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


# ── foreign MBBS universities (FMG dropdown) ──────────────────────────────────
def api_foreign_colleges():
    """GET /api/pg/foreign-colleges (X-PG-Key) → {countries:[{country, count}]};
    ?country=Russia → that country's universities; &q=kazan → search (name / alias / city), max 50."""
    from pg_admin.routes.api import _authorized
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    country = _s(request.args.get('country'), 80)
    q = _s(request.args.get('q'), 80)
    conn = get_db()
    try:
        ensure(conn)
        if not country and not q:
            rows = conn.execute("SELECT country, COUNT(*) AS n FROM pg_foreign_colleges WHERE is_active "
                                "GROUP BY country ORDER BY country").fetchall()
            return jsonify({'ok': True, 'countries': [{'country': r['country'], 'count': r['n']} for r in rows]})
        conds, params = ['is_active'], []
        if country:
            conds.append('country = ?'); params.append(country)
        if q:
            conds.append('(name ILIKE ? OR aliases ILIKE ? OR city ILIKE ?)'); params += [f'%{q}%'] * 3
        rows = conn.execute("SELECT id, country, city, name FROM pg_foreign_colleges WHERE " + ' AND '.join(conds) +
                            " ORDER BY country, name LIMIT 300", tuple(params)).fetchall()
        return jsonify({'ok': True, 'colleges': [dict(r) for r in rows]})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logger.error("foreign colleges: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def api_foreign_colleges_import():
    """POST /api/pg/foreign-colleges/import (X-News-Key) {colleges:[{country, city, name, aliases[], source}]}."""
    from pg_admin.routes.api_news_ingest import _ok
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    rows = (request.get_json(silent=True) or {}).get('colleges') or []
    conn = get_db()
    try:
        ensure(conn)
        n = 0
        for r in rows:
            c, nm = _s(r.get('country'), 80), _s(r.get('name'), 250)
            if not c or not nm:
                continue
            conn.execute("INSERT INTO pg_foreign_colleges (country, city, name, aliases, source) VALUES (?, ?, ?, ?, ?) "
                         "ON CONFLICT (country, name) DO UPDATE SET city = EXCLUDED.city, aliases = EXCLUDED.aliases, "
                         "source = EXCLUDED.source, updated_at = CURRENT_TIMESTAMP",
                         (c, _s(r.get('city'), 80), nm, json.dumps([_s(a, 120) for a in (r.get('aliases') or [])],
                                                                   ensure_ascii=False), str(r.get('source') or '')[:600]))
            n += 1
        conn.commit()
        return jsonify({'ok': True, 'imported': n})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logger.error("foreign colleges import: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def foreign_college(conn, fid):
    ensure(conn)
    r = conn.execute("SELECT * FROM pg_foreign_colleges WHERE id = ?", (fid,)).fetchone()
    return dict(r) if r else None


# ── portfolio seed from the planner answers ───────────────────────────────────
def seed_portfolio(conn, uid, mbbs_college='', mbbs_year=None, pg=None):
    """Fill the doctor's Portfolio → Education from what they told the planner, ONLY when Education is still empty
    (never overwrites or duplicates what the doctor typed)."""
    try:
        if conn.execute("SELECT 1 FROM pg_portfolio WHERE user_id = ? AND section = 'education' AND deleted_at IS NULL "
                        "LIMIT 1", (uid,)).fetchone():
            return 0
        rows = []
        if mbbs_college:
            rows.append({'degree': 'MBBS', 'institution': mbbs_college[:200],
                         'to': f"{int(mbbs_year)}-01" if mbbs_year else ''})
        if pg and pg.get('degree'):
            rows.append({'degree': pg['degree'], 'speciality': _s(pg.get('speciality'), 120),
                         'institution': _s(pg.get('institution'), 200), 'to': ''})
        for i, data in enumerate(rows):
            conn.execute("INSERT INTO pg_portfolio (user_id, section, data, sort_order) VALUES (?, 'education', ?, ?)",
                         (uid, json.dumps({k: v for k, v in data.items() if v}, ensure_ascii=False), i))
        return len(rows)
    except Exception as e:
        logger.error("portfolio seed: %s", e)
        return 0


# ── admin: International Pathways → Pathway Costs / Info Corrections ──────────
def _admin_user():
    from pg_admin.ebooks import _admin
    return _admin()


def _team(action='view'):
    """Info Corrections: admins, or whoever holds the Pathway Support Requests grant."""
    from pg_admin.pathway_support import _require
    return _require(action)


def _route_label(country, code):
    """'dha_gp' → 'DHA · General practitioner (MBBS)'; 'kp' → Germany's route name."""
    from pg_admin.pathway_planner import REG_SHORT, ROUTE_INFO, ROUTES
    reg, _, rt = code.partition('_') if '_' in code and code.split('_', 1)[0] in REG_SHORT else ('', '', code)
    name = (ROUTE_INFO.get(country, {}).get(rt) or (ROUTES.get(rt, rt), ''))[0]
    return f"{REG_SHORT[reg]} · {name}" if reg else name


def admin_costs():
    a = _admin_user()
    if not a:
        flash('Admin access required', 'error'); return redirect(url_for('dashboard'))
    country = _s(request.args.get('country'), 20).lower()
    conn = get_db()
    try:
        ensure(conn)
        countries = [r['country'] for r in conn.execute(
            "SELECT DISTINCT country FROM pg_pathway_cost_routes ORDER BY country").fetchall()]
        if not country and countries:
            country = countries[0]
        routes = []
        for m in conn.execute("SELECT * FROM pg_pathway_cost_routes WHERE country = ? ORDER BY route",
                              (country,)).fetchall():
            items = [dict(r) for r in conn.execute(
                "SELECT * FROM pg_pathway_cost_items WHERE country = ? AND route = ? ORDER BY sort_order, id",
                (country, m['route'])).fetchall()]
            for it in items:
                it['cat_label'] = CAT_LABEL.get(it['category'], it['category'])
                it['src_url'] = (re.search(r'https?://\S+', it['source'] or '') or [None])[0]
            cats = {}
            for it in items:
                if it['is_active'] and (it['inr_min'] is not None or it['inr_max'] is not None):
                    c = cats.setdefault(it['cat_label'], [0, 0])
                    if it['in_min']:
                        c[0] += float(it['inr_min'] if it['inr_min'] is not None else it['inr_max'])
                    if it['in_max']:
                        c[1] += float(it['inr_max'] if it['inr_max'] is not None else it['inr_min'])
            cats = {k: v for k, v in cats.items() if v[0] or v[1]}
            routes.append({'route': m['route'], 'label': m['label'] or _route_label(country, m['route']),
                           'verified_on': m['verified_on'],
                           'total_note': m['total_note'], 'excludes': _jl(m['excludes']), 'fx': _jd(m['fx']),
                           'items': items, 'totals': route_totals(conn, country, m['route']), 'by_cat': cats,
                           'doctor_view': None})
        for r in routes:
            t = r['totals']
            r['doctor_view'] = (f"About {_lakh(int(round(t['inr_min'] / 5000.0) * 5000))} – "
                                f"{_lakh(int(round(t['inr_max'] / 5000.0) * 5000))}") if t['inr_max'] else '—'
        disc = disclaimer(conn)
    finally:
        conn.close()
    return render_template('pg_admin/pathway_costs.html', countries=countries, country=country, routes=routes,
                           labels=COUNTRY_LABELS, categories=CATEGORIES, kinds=KINDS, payers=PAYERS,
                           disclaimer_text=disc, active_section='goocampus_in')


def admin_cost_item_save():
    a = _admin_user()
    if not a:
        flash('Admin access required', 'error'); return redirect(url_for('dashboard'))
    f = request.form
    conn = get_db()
    country = ''
    try:
        ensure(conn)
        it = conn.execute("SELECT * FROM pg_pathway_cost_items WHERE id = ?", (int(f.get('id') or 0),)).fetchone()
        if not it:
            flash('Item not found.', 'error'); return redirect(url_for('pg_pathway_costs'))
        country = it['country']
        meta = conn.execute("SELECT fx FROM pg_pathway_cost_routes WHERE country = ? AND route = ?",
                            (it['country'], it['route'])).fetchone()
        fx = _jd(meta['fx']) if meta else {}
        amin, amax = _num(f.get('amount_min')), _num(f.get('amount_max'))
        if amax is None:
            amax = amin
        cur = _s(f.get('currency'), 5).upper() or it['currency']
        conn.execute("UPDATE pg_pathway_cost_items SET label = ?, category = ?, kind = ?, amount_min = ?, amount_max = ?, "
                     "currency = ?, inr_min = ?, inr_max = ?, required = ?, payer = ?, in_min = ?, in_max = ?, note = ?, source = ?, "
                     "is_active = ?, admin_edited = TRUE, updated_by = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                     (_s(f.get('label'), 200) or it['label'],
                      f.get('category') if f.get('category') in CAT_LABEL else it['category'],
                      f.get('kind') if f.get('kind') in KINDS else it['kind'], amin, amax, cur,
                      _inr(amin, cur, fx), _inr(amax, cur, fx), _req(f.get('required') or it['required']),
                      f.get('payer') if f.get('payer') in PAYERS else it['payer'], f.get('in_min') == '1',
                      f.get('in_max') == '1',
                      str(f.get('note') or '')[:1000], str(f.get('source') or it['source'] or '')[:1500],
                      f.get('is_active') == '1', a.get('name') or 'admin', it['id']))
        conn.commit()
        flash('Saved. The overall figure is updated.', 'success')
    finally:
        conn.close()
    return redirect(url_for('pg_pathway_costs', country=country))


def admin_disclaimer_save():
    a = _admin_user()
    if not a:
        flash('Admin access required', 'error'); return redirect(url_for('dashboard'))
    from pg_admin.ebooks import _set_kv, ensure as eb_ensure
    txt = str(request.form.get('disclaimer') or '').strip()[:2000]
    conn = get_db()
    try:
        eb_ensure(conn)
        _set_kv(conn, 'intl_disclaimer', txt, a.get('name') or 'admin')
        conn.commit()
        flash('Disclaimer saved.' if txt else 'Disclaimer reset to the standard text.', 'success')
    finally:
        conn.close()
    return redirect(url_for('pg_pathway_costs', country=request.form.get('country') or ''))


def admin_reports():
    from core.auth import login_required  # noqa: F401  (route is wrapped at register)
    user = _team('view')
    if not user:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    f_status = _s(request.args.get('status') or 'open', 20)
    conn = get_db()
    items, counts = [], {}
    try:
        ensure(conn)
        where, params = '', ()
        if f_status == 'open':
            where, params = " WHERE status IN (?, ?)", REPORT_OPEN
        elif f_status in REPORT_STATUSES:
            where, params = " WHERE status = ?", (f_status,)
        for r in conn.execute(f"SELECT * FROM pg_pathway_reports{where} ORDER BY id DESC LIMIT 500", params).fetchall():
            r = dict(r)
            r['notes_list'] = _jl(r['notes'])
            r['country_label'] = COUNTRY_LABELS.get(r['country'], r['country'] or '—')
            items.append(r)
        for r in conn.execute("SELECT status, COUNT(*) AS n FROM pg_pathway_reports GROUP BY status").fetchall():
            counts[r['status']] = r['n']
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logger.error("pathway reports admin: %s", e)
        flash('Could not load the reports.', 'error')
    finally:
        conn.close()
    return render_template('pg_admin/pathway_reports.html', items=items, counts=counts, statuses=REPORT_STATUSES,
                           f_status=f_status, can_edit=bool(_team('edit')), td_ist=timedelta(hours=5, minutes=30),
                           open_id=request.args.get('open') or '', active_section='goocampus_in')


def admin_report_update(rep_id):
    user = _team('edit')
    if not user:
        flash('Access denied', 'error'); return redirect(url_for('dashboard'))
    f = request.form
    conn = get_db()
    try:
        ensure(conn)
        r = conn.execute("SELECT * FROM pg_pathway_reports WHERE id = ?", (rep_id,)).fetchone()
        if r:
            status = f.get('status') if f.get('status') in REPORT_STATUSES else r['status']
            note = str(f.get('note') or '').strip()[:1000]
            notes = _jl(r['notes'])
            who = user.get('name') or 'team'
            if note or status != r['status']:
                notes.append({'at': (datetime.utcnow() + timedelta(hours=5, minutes=30)).strftime('%d %b %Y, %I:%M %p'),
                              'by': who, 'status': status, 'note': note})
            conn.execute("UPDATE pg_pathway_reports SET status = ?, notes = ?, updated_by = ?, "
                         "updated_at = CURRENT_TIMESTAMP WHERE id = ?", (status, json.dumps(notes), who, rep_id))
            conn.commit()
            flash('Saved.', 'success')
    finally:
        conn.close()
    return redirect(url_for('pg_pathway_reports', status=f.get('back_status') or 'open'))


def api_stages_patch():
    """POST /api/pg/pathway/stages/patch (X-News-Key) {country, stage_no, auto_key?, doc_codes?} → sets ONLY these two
    fields on one existing stage (e.g. the 'Build your one-page profile' step ticks itself when a CV is uploaded).
    An auto_key the team already set is never replaced."""
    from pg_admin.routes.api_news_ingest import _ok
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    d = request.get_json(silent=True) or {}
    country = _s(d.get('country'), 20).lower()
    try:
        no = int(d.get('stage_no'))
    except (TypeError, ValueError):
        return jsonify({'ok': False, 'error': 'need stage_no'}), 400
    conn = get_db()
    try:
        r = conn.execute("SELECT id, title, auto_key, doc_codes FROM pg_pathway_stages WHERE country = ? AND stage_no = ?",
                         (country, no)).fetchone()
        if not r:
            return jsonify({'ok': False, 'error': 'no such stage'}), 404
        sets, p = [], []
        if d.get('auto_key') and not (r['auto_key'] or '').strip():
            sets.append('auto_key = ?'); p.append(_s(d['auto_key'], 40))
        if isinstance(d.get('doc_codes'), list):
            have = json.loads(r['doc_codes'] or '[]')
            merged = have + [_s(c, 40) for c in d['doc_codes'] if _s(c, 40) and _s(c, 40) not in have]
            if merged != have:
                sets.append('doc_codes = ?'); p.append(json.dumps(merged))
        if sets:
            conn.execute("UPDATE pg_pathway_stages SET " + ", ".join(sets) + ", updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                         p + [r['id']])
            conn.commit()
        row = conn.execute("SELECT stage_no, title, auto_key, doc_codes FROM pg_pathway_stages WHERE id = ?",
                           (r['id'],)).fetchone()
        return jsonify({'ok': True, 'changed': bool(sets), 'stage': dict(row)})
    finally:
        conn.close()


def register(app):
    from core.auth import login_required
    app.add_url_rule('/api/pg/pathway/report', 'api_pg_pathway_report', api_report, methods=['POST'])
    app.add_url_rule('/api/pg/pathway/costs/import', 'api_pg_pathway_costs_import', api_costs_import, methods=['POST'])
    app.add_url_rule('/api/pg/pathway/stages/patch', 'api_pg_pathway_stages_patch', api_stages_patch, methods=['POST'])
    app.add_url_rule('/api/pg/foreign-colleges', 'api_pg_foreign_colleges', api_foreign_colleges, methods=['GET'])
    app.add_url_rule('/api/pg/foreign-colleges/import', 'api_pg_foreign_colleges_import', api_foreign_colleges_import,
                     methods=['POST'])
    app.add_url_rule('/admin/pg/pathway-costs', 'pg_pathway_costs', login_required(admin_costs), methods=['GET'])
    app.add_url_rule('/admin/pg/pathway-costs/item', 'pg_pathway_cost_item_save', login_required(admin_cost_item_save),
                     methods=['POST'])
    app.add_url_rule('/admin/pg/pathway-costs/disclaimer', 'pg_pathway_disclaimer_save',
                     login_required(admin_disclaimer_save), methods=['POST'])
    app.add_url_rule('/admin/pg/pathway-reports', 'pg_pathway_reports', login_required(admin_reports), methods=['GET'])
    app.add_url_rule('/admin/pg/pathway-reports/<int:rep_id>', 'pg_pathway_report_update',
                     login_required(admin_report_update), methods=['POST'])
