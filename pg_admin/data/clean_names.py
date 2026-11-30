"""Clean college names for display (founder 2026-11-29: "clean everywhere + background history").

Every college name an API sends (an authority's printed spelling, a seat-matrix name, a 2025 cut-off spelling, a former
name) is looked up in the College Database — its canonical name plus every remembered alias — and the API adds, next to
the name it already sends:
    college_id     the College Database id (pg_college_master.id)  — None when the name is not linked
    college_clean  that college's clean display name               — the original name when not linked
Nothing is renamed in the stored data: the authority's own spelling stays where it was (audit / matching), the clean
name is only added for the website to show.

Lookup = the same normalised key as results_api._college_key_fn (lower-case, every non-alphanumeric run → one space).
Merged duplicates (kind 'merged') are never returned — their aliases were moved to the kept college.
Built once per process and refreshed when the College Database changes (version check at most once a minute), so an
API call costs one dictionary lookup per row.
"""
import logging
import re
import threading
import time

_LOCK = threading.Lock()
_STATE = {'version': None, 'checked': 0.0, 'map': {}}
_CHECK_EVERY = 60.0


def norm(name):
    return re.sub(r'[^a-z0-9]+', ' ', (name or '').lower()).strip()


def _version(conn):
    r = conn.execute(
        "SELECT (SELECT COUNT(*) FROM pg_college_master) AS m, "
        "(SELECT COALESCE(SUM(LENGTH(college_name) + LENGTH(COALESCE(kind,''))), 0) FROM pg_college_master) AS ml, "
        "(SELECT COUNT(*) FROM pg_college_alias WHERE COALESCE(is_active,1)=1) AS a, "
        "(SELECT COALESCE(MAX(id), 0) FROM pg_college_alias) AS ai, "
        "(SELECT COALESCE(SUM(master_id), 0) FROM pg_college_alias WHERE COALESCE(is_active,1)=1) AS am, "
        "(SELECT COUNT(*) FROM pg_name_memory WHERE kind='college' AND status='ok') AS nm, "
        "(SELECT COALESCE(SUM(LENGTH(std_name)), 0) FROM pg_name_memory WHERE kind='college' AND status='ok') AS nml, "
        "(SELECT CAST(COALESCE(MAX(uploaded_at), '1900-01-01') AS TEXT) FROM pg_results_source) AS ru").fetchone()
    return (r['m'], r['ml'], r['a'], r['ai'], r['am'], r['nm'], r['nml'], r['ru'])


def _twin_keys(name):
    """Shorter forms of a DNB hospital's name that a medical college of the same institution is filed under:
    trailing address / state parts dropped one at a time (never below "name, place"), then "name, <one place part>".
    'Malabar Cancer Centre, Thalassery, Kerala' → 'malabar cancer centre thalassery';
    'Dr. B.R. Ambedkar State Institute of Medical Sciences, Phase-6, Sector 56, SAS Nagar,Mohali, Punjab'
        → … → 'dr b r ambedkar state institute of medical sciences mohali'."""
    parts = [p.strip() for p in (name or '').split(',') if p.strip()]
    keys = [norm(', '.join(parts[:k])) for k in range(len(parts) - 1, 1, -1)]
    keys += [norm(parts[0] + ', ' + p) for p in reversed(parts[1:])]
    return [k for k in keys if k]


def _build(conn, legacy=False):
    """normalised name → (master id, clean name). Medical colleges win over DNB hospitals (a medical college's own name
    or alias beats a DNB hospital's own name — founder 2026-11-30: MD/MS lists were showing the DNB hospital entry of
    the same institution); a college's own canonical name wins over another college's alias of the same kind; among
    aliases the lowest master id wins (stable). A DNB hospital whose name is a medical college's name plus address /
    state parts ('X, City, State' vs 'X, City') is the same institution: its names resolve to that medical college.
    legacy=True rebuilds the map as it was before 2026-11-30 (for the preview / audit only)."""
    out = {}
    masters, kinds = {}, {}
    mrows = conn.execute("SELECT id, college_name, COALESCE(kind,'medical') AS kind FROM pg_college_master "
                         "WHERE COALESCE(kind,'medical') <> 'merged' ORDER BY (COALESCE(kind,'medical') <> 'medical'), id"
                         ).fetchall()
    arows = conn.execute("SELECT a.alias_key, a.master_id FROM pg_college_alias a JOIN pg_college_master m "
                         "ON m.id = a.master_id WHERE COALESCE(a.is_active,1)=1 AND COALESCE(m.kind,'medical') <> 'merged' "
                         "AND COALESCE(a.alias_key,'') <> '' "
                         "ORDER BY (COALESCE(m.kind,'medical') <> 'medical'), a.master_id").fetchall()
    for r in mrows:
        masters[r['id']] = r['college_name']
        kinds[r['id']] = r['kind']
    if legacy:
        for r in mrows:
            out.setdefault(norm(r['college_name']), (r['id'], r['college_name']))
        for r in arows:
            if r['master_id'] in masters:
                out.setdefault(r['alias_key'], (r['master_id'], masters[r['master_id']]))
    else:
        med = lambda mid: kinds.get(mid) == 'medical'
        for r in mrows:                                   # medical own names
            if med(r['id']):
                out.setdefault(norm(r['college_name']), (r['id'], r['college_name']))
        for r in arows:                                   # medical aliases
            if r['master_id'] in masters and med(r['master_id']):
                out.setdefault(r['alias_key'], (r['master_id'], masters[r['master_id']]))
        twin = {}                                         # DNB hospital id → medical college (same institution)
        for r in mrows:
            if not med(r['id']):
                for k in _twin_keys(r['college_name']):
                    if k in out:
                        twin[r['id']] = out[k]
                        break
        for r in mrows:                                   # DNB own names (→ the medical twin when there is one)
            if not med(r['id']):
                out.setdefault(norm(r['college_name']), twin.get(r['id']) or (r['id'], r['college_name']))
        for r in arows:                                   # DNB aliases
            if r['master_id'] in masters and not med(r['master_id']):
                out.setdefault(r['alias_key'], twin.get(r['master_id']) or (r['master_id'], masters[r['master_id']]))
    # Decisions already made (never a guess): a printed spelling the Name Matching memory resolved (team-confirmed or
    # importer-taught), and every printed spelling a loaded result was matched to — e.g. MCC's address-style names in
    # the seat matrix are the same text MCC prints in its results. Only added when the standard name itself is a
    # College Database name / alias; an existing exact key always wins.
    extra = []
    try:
        for r in conn.execute("SELECT raw_key, std_name FROM pg_name_memory WHERE kind='college' AND status='ok' "
                              "AND COALESCE(std_name,'') <> ''").fetchall():
            extra.append((r['raw_key'], r['std_name']))
        for r in conn.execute("SELECT DISTINCT institute_raw, institute FROM pg_results WHERE COALESCE(institute,'') <> '' "
                              "AND COALESCE(section,'') <> 'dnb' AND COALESCE(institute_raw,'') <> ''").fetchall():
            extra.append((norm(r['institute_raw']), r['institute']))
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        logging.warning("clean_names extra: %s", e)
    for raw_key, std in extra:
        hit = out.get(norm(std))
        if raw_key and hit:
            out.setdefault(raw_key, hit)
    return out


def lookup_fn(conn):
    """→ f(name) = (college_id, clean_name) or (None, name). Safe: on any DB error it returns the name unchanged."""
    now = time.time()
    try:
        with _LOCK:
            if now - _STATE['checked'] > _CHECK_EVERY or _STATE['version'] is None:
                v = _version(conn)
                _STATE['checked'] = now
                if v != _STATE['version']:
                    _STATE['map'] = _build(conn)
                    _STATE['version'] = v
            m = _STATE['map']
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        logging.warning("clean_names.lookup_fn: %s", e)
        m = _STATE['map'] or {}

    def f(name):
        if not name:
            return None, name or ''
        hit = m.get(norm(name))
        if not hit and ',' in name:
            # trailing address / state parts (MCC's seat matrix repeats the address, state lists add ", Odisha"):
            # drop them one at a time, EXACT match only, never below "name, place" (two parts)
            parts = [p for p in name.split(',')]
            for k in range(len(parts) - 1, 1, -1):
                hit = m.get(norm(','.join(parts[:k])))
                if hit:
                    break
        return hit if hit else (None, name)
    return f


def annotate(conn, rows, field='institute', id_key='college_id', clean_key='college_clean', look=None):
    """Add id_key / clean_key to every dict in rows from rows[i][field] (in place; returns rows).
    Rows whose field is empty get nothing added beyond (None, '')."""
    look = look or lookup_fn(conn)
    for r in rows or []:
        if not isinstance(r, dict) or field not in r:
            continue
        cid, clean = look(r.get(field))
        r[id_key] = cid
        r[clean_key] = clean
    return rows


# ── Search by the clean name (website ask 2026-11-30) ──────────────────────────────────────────────────────────────
# The website now SHOWS college_clean, so a doctor types that spelling — but the rows store the authority's printed
# name, which can read differently (e.g. "Siddhartha" vs an older printed name). These helpers let a name search also
# find rows whose printed spelling belongs to a College Database college whose clean name matches the query. Same
# forgiving match as api.smart_name_clause (token-AND + run-on), applied to the clean names in the cached map.
_SEARCH_MAX_COLLEGES = 150      # broader query ("medical", "college") → the raw search already finds everything


def _q_match(text, q):
    qn = norm(q)
    toks = [t for t in qn.split() if t][:6]
    if not toks:
        return False
    tn = norm(text)
    if all(t in tn for t in toks):
        return True
    d = qn.replace(' ', '')
    return len(d) >= 4 and d in tn.replace(' ', '')


def _rev(conn):
    """college id → (clean name, [normalised spellings]) from the cached map (rebuilt when the map changes)."""
    lookup_fn(conn)                                   # refresh the cached map when the College Database changed
    m = _STATE['map'] or {}
    rev = _STATE.get('rev')
    if rev is None or _STATE.get('rev_v') != _STATE['version']:
        rev = {}
        for k, (cid, clean) in m.items():
            rev.setdefault(cid, (clean, []))[1].append(k)
        _STATE['rev'], _STATE['rev_v'] = rev, _STATE['version']
    return rev


def keys_for_id(conn, college_id):
    """Every normalised spelling the lookup links to this College Database college (for its name history)."""
    try:
        return sorted((_rev(conn).get(college_id) or ('', []))[1])
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        logging.warning("clean_names.keys_for_id: %s", e)
        return []


def raw_keys_for(conn, q):
    """Normalised printed spellings (map keys) of every college whose CLEAN name matches q. [] = none / too generic."""
    if not norm(q):
        return []
    rev = _rev(conn)
    hits = [keys for cid, (clean, keys) in rev.items() if _q_match(clean, q)]
    if not hits or len(hits) > _SEARCH_MAX_COLLEGES:
        return []
    return sorted({k for keys in hits for k in keys})


def search_clause(conn, col_expr, q):
    """→ (sql, params) matching col_expr whose printed spelling belongs to a college whose clean name matches q,
    or (None, []) when there is nothing to add. A printed name with trailing address parts (MCC, ", Odisha") is
    matched by its known spelling followed by more words — the same idea as lookup_fn's trailing-part rule."""
    try:
        keys = raw_keys_for(conn, q)
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        logging.warning("clean_names.search_clause: %s", e)
        return None, []
    if not keys:
        return None, []
    pats = keys + [k + ' %' for k in keys if ' ' in k]
    return (f"btrim(regexp_replace(lower({col_expr}), '[^a-z0-9]+', ' ', 'g')) LIKE ANY(?)", [pats])
