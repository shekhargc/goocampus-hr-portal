"""Public `/api/pg/*` mentor endpoints — the goocampus.in Next.js user panel calls
these service-to-service. Guarded by the shared secret in the X-PG-Key header
(must equal env PG_API_KEY), exactly like the existing POST /api/pg/lead.

PUBLIC FIELDS ONLY: the mentor JSON never exposes email, phone, medical council
number/state, or admin_notes (see pg_admin/utils.mentor_public_dict). Only mentors
with is_published = TRUE AND is_active = TRUE are visible.
"""
import os
import re
import json
import random
import secrets
import logging
from datetime import datetime, timedelta
from flask import request, jsonify, redirect, abort, Response
from db import get_db
from pg_admin.utils import mentor_public_dict, as_dict


def _norm_mobile(v):
    """Digits only, last 10 (drops +91 / country code)."""
    return re.sub(r'\D', '', str(v or ''))[-10:]


def smart_name_clause(col_expr, q, runon=True):
    """Build a forgiving name-search WHERE fragment for a SQL text column/expression.

    Punctuation/space-insensitive + token-AND + run-on matching, so searching a college
    or course name finds it regardless of hyphens, spaces or word order:
      'al ameen' / 'ameen' / 'ameen bijapur' / 'alameen'  →  'Al-Ameen Medical College'
    Returns (sql_fragment, params). Empty query → ('1=1', []) (matches everything, i.e.
    "no filter"). Used across the college/course searches so the dashboard + admin behave
    the same. (founder 2026-10-05)"""
    qn = re.sub(r'[^a-z0-9]+', ' ', (q or '').lower()).strip()
    tokens = [t for t in qn.split() if t][:6]
    if not tokens:
        return ('1=1', [])
    norm = f"btrim(regexp_replace(lower({col_expr}), '[^a-z0-9]+', ' ', 'g'))"
    conds = ["(" + " AND ".join([f"{norm} LIKE ?"] * len(tokens)) + ")"]
    params = ['%' + t + '%' for t in tokens]
    despaced = qn.replace(' ', '')
    if runon and len(despaced) >= 4:
        conds.append(f"replace({norm}, ' ', '') LIKE ?")
        params.append('%' + despaced + '%')
    return ("(" + " OR ".join(conds) + ")", params)


def smart_name_match(text, q, runon=True):
    """Python twin of smart_name_clause (same normalisation, token-AND + run-on)."""
    qn = re.sub(r'[^a-z0-9]+', ' ', (q or '').lower()).strip()
    tokens = [t for t in qn.split() if t][:6]
    if not tokens:
        return True
    norm = re.sub(r'[^a-z0-9]+', ' ', (text or '').lower()).strip()
    if all(t in norm for t in tokens):
        return True
    despaced = qn.replace(' ', '')
    return bool(runon and len(despaced) >= 4 and despaced in norm.replace(' ', ''))


def api_pg_otp_send():
    """POST /api/pg/otp/send  {mobile}  → {ok:true}. Sends a WhatsApp OTP for the
    goocampus.in doctor login. X-PG-Key guarded. (founder 2026-07-24)"""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    data = request.get_json(silent=True) or {}
    mobile = _norm_mobile(data.get('mobile'))
    if len(mobile) != 10:
        return jsonify({'ok': False, 'error': 'A valid 10-digit mobile number is required.'}), 400
    otp = str(random.randint(100000, 999999))
    expires = datetime.utcnow() + timedelta(minutes=5)
    conn = get_db()
    try:
        conn.execute("DELETE FROM pg_otps WHERE mobile = ?", (mobile,))
        conn.execute("INSERT INTO pg_otps (mobile, otp_code, expires_at) VALUES (?, ?, ?)",
                     (mobile, otp, expires))
        conn.commit()
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        conn.close()
        logging.error("api_pg_otp_send store: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    conn.close()
    # Send the SAME code over BOTH WhatsApp and SMS. A number that isn't on WhatsApp
    # still gets the code by SMS, and either message logs the doctor in. Succeed if
    # EITHER channel is accepted. (founder 2026-09-28) Both go out IN PARALLEL and the reply
    # comes as soon as one is accepted (max ~5 s), so the OTP box opens right away (2026-10-31).
    try:
        from app import _send_whatsapp_otp, _send_otp_fast  # the portal's live WhatsApp OTP sender
        from sms_utils import send_sms_otp
        ok, err = _send_otp_fast([('whatsapp', lambda: _send_whatsapp_otp(mobile, otp)),
                                  ('sms', lambda: send_sms_otp(mobile, otp))])
    except Exception as e:
        logging.error("api_pg_otp_send: %s", e)
        ok, err = False, str(e)
    if not ok:
        logging.error("api_pg_otp_send: both channels failed: %s", err)
        return jsonify({'ok': False, 'error': 'Could not send the code. Please try again.'}), 502
    return jsonify({'ok': True})


def api_pg_otp_verify():
    """POST /api/pg/otp/verify  {mobile, otp}  → {ok:true, token, user{id,name,mobile}}.
    A verified new mobile creates a pg_users row (first login = signup). Returns an
    opaque 30-day session token the site stores in an httpOnly cookie. X-PG-Key
    guarded. (founder 2026-07-24)"""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    data = request.get_json(silent=True) or {}
    mobile = _norm_mobile(data.get('mobile'))
    otp = re.sub(r'\D', '', str(data.get('otp', '')))
    sname = (data.get('name') or '').strip()[:120]   # optional: goocampus.in may send the name at signup
    if len(mobile) != 10 or not otp:
        return jsonify({'ok': False, 'error': 'Mobile and code are required.'}), 400
    conn = get_db()
    try:
        row = conn.execute("SELECT id, otp_code, expires_at FROM pg_otps "
                           "WHERE mobile = ? ORDER BY id DESC LIMIT 1", (mobile,)).fetchone()
        if not row:
            conn.close()
            return jsonify({'ok': False, 'error': 'Please request a new code.'}), 400
        exp = row['expires_at']
        if isinstance(exp, str):
            try: exp = datetime.strptime(exp[:19], '%Y-%m-%d %H:%M:%S')
            except Exception: exp = None
        if exp and datetime.utcnow() > exp:
            conn.execute("DELETE FROM pg_otps WHERE mobile = ?", (mobile,)); conn.commit(); conn.close()
            return jsonify({'ok': False, 'error': 'Incorrect or expired code.'}), 400
        if str(row['otp_code']) != otp:
            conn.execute("UPDATE pg_otps SET attempts = COALESCE(attempts,0)+1 WHERE id = ?", (row['id'],))
            conn.commit(); conn.close()
            return jsonify({'ok': False, 'error': 'Incorrect or expired code.'}), 400
        # Valid — clear codes, upsert the user, issue a token.
        conn.execute("DELETE FROM pg_otps WHERE mobile = ?", (mobile,))
        token = secrets.token_urlsafe(32)
        token_exp = datetime.utcnow() + timedelta(days=30)
        # Match by the LAST 10 DIGITS (tolerant of a stored +91/country code) and reuse
        # the OLDEST account, so an existing record isn't missed → no duplicate signup.
        user = conn.execute(
            "SELECT id, name, COALESCE(state,'') AS state, neet_pg_rank, neet_pg_score, created_at FROM pg_users "
            "WHERE RIGHT(regexp_replace(COALESCE(mobile,''), '\\D', '', 'g'), 10) = ? "
            "ORDER BY id ASC LIMIT 1", (mobile,)).fetchone()
        is_new = not bool(user)          # account created this call
        ustate, urank, uscore, ucreated = '', None, None, None
        if user:
            ucreated = user['created_at']
            uid, uname, ustate = user['id'], (user['name'] or ''), user['state']
            urank, uscore = user['neet_pg_rank'], user['neet_pg_score']
            # If the site now sends a name and we don't have one, capture it.
            if sname and not uname:
                conn.execute("UPDATE pg_users SET name = ?, session_token = ?, token_expires_at = ?, "
                             "last_login_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                             (sname, token, token_exp, uid))
                uname = sname
            elif _team_extra_login(conn, uid, token, token_exp):
                pass                     # team member: the other devices stay signed in (founder 2026-10-31)
            else:
                # one device per DOCTOR account: the new token replaces the old one → other devices signed out
                conn.execute("UPDATE pg_users SET session_token = ?, token_expires_at = ?, "
                             "last_login_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                             (token, token_exp, uid))
        else:
            uid = conn.execute("INSERT INTO pg_users (mobile, name, session_token, token_expires_at, last_login_at) "
                               "VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP) RETURNING id",
                               (mobile, sname, token, token_exp)).fetchone()['id']
            uname = sname
        conn.commit()
        try:
            from pg_admin.data.analytics_tables import log_login
            log_login(conn, uid, is_new)
        except Exception:
            pass
        # Internal PGCP clients (Consulting/UAE) get free ₹2L Premium automatically on login.
        try:
            from pg_admin.routes.api_pgcp import auto_grant_internal_premium
            auto_grant_internal_premium(conn, uid, mobile)
        except Exception:
            pass
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        conn.close()
        logging.error("api_pg_otp_verify: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    conn.close()
    # onboarded = name + home/domicile state (unchanged meaning). profile_complete/missing = what the
    # College Predictor needs (state + rank + score); name_missing = gentle nudge only. (2026-10-19)
    onboarded = bool((uname or '').strip()) and bool((ustate or '').strip())
    _u = {'name': uname, 'state': ustate, 'neet_pg_rank': urank, 'neet_pg_score': uscore, 'created_at': ucreated}
    missing = profile_missing(_u)
    return jsonify({'ok': True, 'token': token, 'is_new': is_new, 'onboarded': onboarded,
                    'profile_complete': profile_complete_for(_u, missing), 'missing': missing,
                    'name_missing': not (uname or '').strip(),
                    'user': {'id': uid, 'name': uname, 'mobile': mobile}})


def _authorized():
    """True if the request carries the correct X-PG-Key handshake."""
    # Server-internal self-check (admin diag, via test_client environ — an outside HTTP
    # request can't set a non-HTTP_ WSGI environ key, so this can't be spoofed).
    if request.environ.get('pg.internal_check') is True:
        return True
    expected = os.environ.get('PG_API_KEY') or ''
    got = request.headers.get('X-PG-Key') or ''
    return bool(expected) and got == expected


def file_key_block():
    """Document files (news PDFs, authority docs, seat-matrix PDFs, the PDF library) open ONLY through
    goocampus.in, which checks the doctor is logged in and fetches with X-PG-Key - so a forwarded
    goocampus.org file link no longer opens for someone who isn't registered (founder 2026-10-15).
    Returns a 401 response, or None when allowed. Emergency switch: env PG_FILES_PUBLIC=1."""
    if (os.environ.get('PG_FILES_PUBLIC') or '').strip() == '1' or _authorized():
        return None
    from flask import jsonify as _j
    return _j({'ok': False, 'error': 'login_required',
               'message': 'Please open this document from goocampus.in after logging in.'}), 401


def _photo_base():
    """Absolute origin for building stable photo URLs (e.g. https://goocampus.org)."""
    return request.url_root.rstrip('/')


def api_pg_mentors():
    """GET /api/pg/mentors?specialization=&q=&available=
    Published + active mentors, public fields only. Sorted by rating desc, then name."""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401

    specialization = (request.args.get('specialization') or '').strip()
    q = (request.args.get('q') or '').strip()
    available = (request.args.get('available') or '').strip().lower()

    conds = ["is_published", "is_active"]
    params = []
    if specialization:
        conds.append("specialization = ?")
        params.append(specialization)
    if q:
        conds.append("(name ILIKE ? OR specialization ILIKE ? OR bio ILIKE ?)")
        like = f"%{q}%"
        params.extend([like, like, like])
    if available in ('1', 'true', 'yes'):
        conds.append("is_available")
    mtype = (request.args.get('type') or '').strip()
    if mtype in ('specialist', 'peer_to_peer'):
        conds.append("mentor_type = ?")
        params.append(mtype)

    where = " AND ".join(conds)
    conn = get_db()
    try:
        rows = conn.execute(
            f"SELECT * FROM pg_mentors WHERE {where} "
            f"ORDER BY rating DESC, name ASC",
            params
        ).fetchall()
        base = _photo_base()
        mentors = [mentor_public_dict(r, base) for r in rows]
        return jsonify({'ok': True, 'mentors': mentors, 'count': len(mentors)}), 200
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        logging.error("api_pg_mentors: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        try:
            conn.close()
        except Exception:
            pass


def api_pg_mentor_detail(mentor_id):
    """GET /api/pg/mentors/:id — one published mentor's public profile (+ availability)."""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT * FROM pg_mentors WHERE id = ? AND is_published AND is_active",
            (mentor_id,)
        ).fetchone()
        if not row:
            return jsonify({'ok': False, 'error': 'not_found'}), 404
        data = mentor_public_dict(row, _photo_base())
        # Availability is needed by the booking UI and isn't sensitive — include on detail.
        data['availability'] = as_dict(row.get('availability'))
        return jsonify({'ok': True, 'mentor': data}), 200
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        logging.error("api_pg_mentor_detail(%s): %s", mentor_id, e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _mentor_photo_bytes(key, w=0):
    """(bytes, content_type, etag) for a mentor photo in R2, optionally resized to width w
    (JPEG ~80%). Cached per worker for 6 h; None if it can't be read."""
    import hashlib
    from pg_admin import perf
    ck = ('mphoto', key, w)
    hit = perf.cache_get(ck)
    if hit:
        return hit
    from core import storage
    raw = storage.download_bytes(key)
    if not raw:
        return None
    ctype = 'image/png' if key.lower().endswith('.png') else (
        'image/webp' if key.lower().endswith('.webp') else 'image/jpeg')
    data = raw
    if w:
        try:
            import io
            from PIL import Image
            im = Image.open(io.BytesIO(raw))
            im = im.convert('RGB')
            if im.width > w:
                im = im.resize((w, max(1, round(im.height * w / im.width))), Image.LANCZOS)
            out = io.BytesIO()
            im.save(out, 'JPEG', quality=80, optimize=True, progressive=True)
            data, ctype = out.getvalue(), 'image/jpeg'
        except Exception as e:                       # Pillow missing / odd image → original
            logging.warning("mentor thumb %s: %s", key, e)
            data = raw
    etag = '"' + hashlib.sha1(data).hexdigest()[:20] + '"'
    return perf.cache_set(ck, (data, ctype, etag), ttl=6 * 3600)


def api_pg_mentor_photo(mentor_id):
    """GET /api/pg/mentors/:id/photo[?w=200] — streams the photo (or a w-px thumbnail) from a
    stable URL with a 7-day Cache-Control + ETag (was a 302 to a 15-min presigned link).

    Deliberately UNKEYED: it's referenced directly from <img> tags on goocampus.in,
    where the browser can't send X-PG-Key. Only published + active mentors' photos
    are served, so nothing private leaks. Returns 404 when no photo/not published.
    """
    from core import storage
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT name, photo_url, source_photo_url FROM pg_mentors "
            "WHERE id = ? AND is_published AND is_active",
            (mentor_id,)
        ).fetchone()
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        logging.error("api_pg_mentor_photo(%s): %s", mentor_id, e)
        row = None
    finally:
        try:
            conn.close()
        except Exception:
            pass
    if not row:
        abort(404)
    key = row.get('photo_url')
    if key and key.startswith('pg_mentors/'):
        # Stream the bytes from a STABLE url (no redirect to a 15-min presigned link) so
        # browsers + CDNs can cache it; optional ?w= thumbnail (the site shows 88 px).
        # Cached in memory per worker. (speed audit 2026-10-09)
        try:
            w = int(request.args.get('w') or 0)
        except (TypeError, ValueError):
            w = 0
        w = max(0, min(w, 600))
        img = _mentor_photo_bytes(key, w)
        if img:
            data, ctype, etag = img
            if request.headers.get('If-None-Match') == etag:
                return Response(status=304, headers={'ETag': etag,
                                                     'Cache-Control': 'public, max-age=604800'})
            return Response(data, mimetype=ctype,
                            headers={'Cache-Control': 'public, max-age=604800', 'ETag': etag})
        url = storage.presigned_get_url(key)
        if url:
            return redirect(url, code=302)
    # Not migrated to R2 yet — if the source image is reachable, serve it so the
    # real photo shows immediately (only published+active mentors reach here, and
    # the 2026-08 mentor sheet's profilePics are public). R2 migration then makes
    # them self-hosted. (founder 2026-08-13)
    src = (row.get('source_photo_url') or '').strip()
    if src.startswith('http'):
        return redirect(src, code=302)
    # No photo at all. Serve a generated initials avatar rather than 404, so
    # <img src=".../photo"> always works; consumers that want their own placeholder
    # can still branch on the JSON's photo_url being null. (founder 2026-07-28)
    name = (row.get('name') or '').strip()
    parts = [p for p in name.replace('.', ' ').split() if p]
    initials = ((parts[0][0] + parts[-1][0]) if len(parts) > 1 else
                (parts[0][:2] if parts else '?')).upper()
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">'
        '<rect width="256" height="256" fill="#FFF7ED"/>'
        '<circle cx="128" cy="128" r="120" fill="#FFEDD5" stroke="#FED7AA" stroke-width="4"/>'
        f'<text x="50%" y="50%" dy=".35em" text-anchor="middle" '
        f'font-family="system-ui,-apple-system,Segoe UI,Arial,sans-serif" '
        f'font-size="96" font-weight="700" fill="#F97316">{initials}</text></svg>'
    )
    return Response(svg, mimetype='image/svg+xml',
                    headers={'Cache-Control': 'public, max-age=3600'})


# ── Predictor scope helpers (shared by predictor / filters / courses) ─────────
# degree_group + authority_type were added to pg_cutoffs at import; but so the
# filters work on data uploaded BEFORE those columns existed, each clause prefers
# the stored column and FALLS BACK to deriving from the raw degree / authority.
# The fragments contain no user input (fixed literals) so they bind no params.
# DNB is HIDDEN from doctors everywhere except the College Database (founder 2026-10-08):
# predictor, cut-off explorer, choice lists, stipend/bond/penalty and fees never return a
# DNB / NBEMS seat — whatever the site asks for. Flip to False to bring DNB back.
HIDE_DNB = True


def no_dnb_sql(alias=''):
    """Param-less clause that drops DNB / NBEMS rows (POSITION — no literal %)."""
    a = (alias + '.') if alias else ''
    return (f"(POSITION('DNB' IN UPPER(COALESCE({a}degree,''))) = 0 "
            f"AND POSITION('NBEMS' IN UPPER(COALESCE({a}course,''))) = 0 "
            f"AND LOWER(COALESCE({a}degree_group,'')) <> 'dnb')")


def _degree_group_sql(dg):
    dg = (dg or '').strip().lower()
    # DNB rows in pg_cutoffs carry the signal in the COURSE name ("(NBEMS) …" / "NBEMS …")
    # — the degree_group column was mislabeled 'other' for the 2025 import and the degree
    # column isn't 'DNB' there — so match NBEMS in the course too (fixes the dead DNB
    # predictor). mdms then excludes those so DNB never leaks into MD/MS. (2026-09-25)
    # POSITION(...) (no literal % — the db shim doesn't escape %, and this clause runs in
    # both param-ful and param-less queries) instead of LIKE '%…%'.
    if dg == 'mdms':
        return ("(POSITION('NBEMS' IN UPPER(COALESCE(course,''))) = 0 "
                "AND POSITION('DNB' IN UPPER(COALESCE(degree,''))) = 0 "
                "AND (LOWER(COALESCE(degree_group,''))='mdms' OR (COALESCE(degree_group,'')='' "
                "AND UPPER(TRIM(COALESCE(degree,''))) IN ('MD','MS','MD/MS'))))")
    if dg == 'dnb':
        return ("(LOWER(COALESCE(degree_group,''))='dnb' "
                "OR POSITION('DNB' IN UPPER(COALESCE(degree,''))) > 0 "
                "OR POSITION('NBEMS' IN UPPER(COALESCE(course,''))) > 0)")
    return None


def _authority_type_sql(at):
    at = (at or '').strip().lower()
    # No literal % here: the db shim doesn't escape it, so 'MCC%' broke every query that also
    # had ? params (HTTP 500). LEFT/POSITION match the same rows. (2026-10-08)
    _ai = ("(LEFT(UPPER(COALESCE(authority,'')),3)='MCC' "
           "OR POSITION('ALL INDIA' IN UPPER(COALESCE(authority,''))) > 0)")
    if at == 'allindia':
        return ("(LOWER(COALESCE(authority_type,''))='allindia' OR (COALESCE(authority_type,'')='' "
                "AND " + _ai + "))")
    if at == 'state':
        return ("(LOWER(COALESCE(authority_type,''))='state' OR (COALESCE(authority_type,'')='' "
                "AND COALESCE(authority,'')<>'' AND NOT " + _ai + "))")
    return None


def api_pg_predictor():
    """GET /api/pg/predictor?rank=&authority=&category=&state=&q=&year=&limit=
       &degree_group=mdms|dnb &authority_type=allindia|state

    Colleges within reach for a NEET-PG rank, from the pg_cutoffs dataset uploaded
    in the portal (Predictor Data admin). Replaces the 10 MB JSON the site used to
    ship in its own repo — which was .gitignored and so never reached production,
    leaving the live predictor stuck in "Preview mode". (founder 2026-07-24)

    A row is "within reach" when the user's rank is at or better than the seat's
    last-round closing rank, with a small stretch band so near-misses still show
    (labelled honestly rather than dropped).
    """
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    try:
        rank = int(request.args.get('rank') or 0)
    except (TypeError, ValueError):
        rank = 0
    if rank <= 0:
        return jsonify({'ok': False, 'error': 'A valid rank is required.'}), 400
    authority = (request.args.get('authority') or '').strip()
    category = (request.args.get('category') or '').strip()
    quota = (request.args.get('quota') or '').strip()
    state = (request.args.get('state') or '').strip()
    q = (request.args.get('q') or '').strip()
    degree_group = (request.args.get('degree_group') or '').strip()
    authority_type = (request.args.get('authority_type') or '').strip()
    # OPTIONAL clinical / non-clinical narrowing for an "any speciality" search
    # (founder 2026-10-07). Absent/unknown → the query is exactly what it was before.
    branch = (request.args.get('branch') or '').strip().lower()
    try:
        limit = min(int(request.args.get('limit') or 2000), 2000)
    except (TypeError, ValueError):
        limit = 2000

    conn = get_db()
    try:
        from pg_admin.data import rank_bridge as _RB
        _RB.ensure_cols(conn)
        year_row = conn.execute(
            "SELECT COALESCE(MAX(year), 0) AS y FROM pg_cutoffs").fetchone()
        year = int(request.args.get('year') or (year_row['y'] if year_row else 0) or 0)
        if not year:
            conn.close()
            return jsonify({'ok': True, 'year': None, 'count': 0, 'results': [],
                            'note': 'No cut-off dataset has been uploaded yet.'})
        # Return the FULL matching set — NOT rank-filtered (founder 2026-08-11).
        # The site bands by rank itself; the portal's job is to send every row
        # matching the scope. Reference-only (stipend/bond) rows are excluded —
        # they carry no cut-off, so they're not predictor rows.
        where = ["year = ?", "COALESCE(is_reference,0) = 0"]
        params = [year]
        if authority and authority.lower() not in ('all', 'all authorities'):
            where.append("authority ILIKE ?"); params.append(f"%{authority}%")
        # quota + category are EXACT (trimmed, case-insensitive) — 'OPEN' must not
        # also pull 'OPEN PwD' (founder 2026-08-10).
        if category and category.lower() not in ('any', 'any category'):
            where.append("LOWER(TRIM(category)) = LOWER(TRIM(?))"); params.append(category)
        if quota and quota.lower() not in ('any', 'any quota'):
            where.append("LOWER(TRIM(quota)) = LOWER(TRIM(?))"); params.append(quota)
        if state:
            where.append("state ILIKE ?"); params.append(f"%{state}%")
        dg_sql = _degree_group_sql(degree_group)
        if dg_sql:
            where.append(dg_sql)
        if HIDE_DNB:
            where.append(no_dnb_sql())
        at_sql = _authority_type_sql(authority_type)
        if at_sql:
            where.append(at_sql)
        if q:
            fc, pc = smart_name_clause("course", q)
            fi, pi = smart_name_clause("institute", q)
            where.append(f"({fc} OR {fi})"); params.extend(pc + pi)
        from pg_admin.data import specialty_groups as _SG
        _sg_ctx = _SG.context(conn, year)
        if branch in _SG.BRANCH_PARAMS:
            _bc = _SG.courses_in_branch(conn, year, branch, _sg_ctx) or []
            if _bc:
                where.append("course IN (" + ','.join(['?'] * len(_bc)) + ")"); params.extend(_bc)
            else:
                where.append("1 = 0")
        where_sql = ' AND '.join(where)
        # Exact match count (not just the page) so the site can say "N total"
        # truthfully even though only `limit` rows are returned for display.
        total = conn.execute(
            f"SELECT COUNT(*) AS c FROM pg_cutoffs WHERE {where_sql}", params).fetchone()['c']
        # college_id + institution_type let the site match favourites to cut-offs
        # exactly and show an institution-type column (founder 2026-08-11). Both
        # are NULL/'' until the master file is re-imported — the site treats them
        # as optional and degrades gracefully.
        rows = conn.execute(
            "SELECT institute, authority, quota, category, degree, course, state, "
            "       fee, stipend, bond_years, penalty, r1, r2, r3, r4, stray, closing_rank, "
            f"       {_RB.SELECT_AI}, "
            "       college_id, COALESCE(institute_type,'') AS institution_type "
            f"  FROM pg_cutoffs WHERE {where_sql} "
            # When the scope has more rows than the cap, keep the seats RELEVANT to this
            # rank — reachable + a stretch band (closing_rank >= rank*0.7) — first, so we
            # never truncate away the candidate's actual options in favour of the globally
            # most-competitive (unreachable) seats. Within each band, best (lowest) first.
            # compared on the ALL-INDIA rank (Tamil Nadu's state ranks converted — founder 2026-11-01)
            f"  ORDER BY (CASE WHEN {_RB.ai_sql('closing_rank')} IS NOT NULL AND {_RB.ai_sql('closing_rank')} >= ? THEN 0 ELSE 1 END), "
            f"           {_RB.ai_sql('closing_rank')} ASC NULLS LAST, institute ASC LIMIT ?",
            params + [int(rank * 0.7), limit]).fetchall()
        # Resolve each institute → unified college-master id so the site can link a
        # predicted college to its full profile (founder 2026-09-21). alias_key is the
        # normalised name; build a lookup once and attach below.
        key2master = {}
        try:
            for mr in conn.execute(
                    "SELECT alias_key, master_id FROM pg_college_alias").fetchall():
                key2master.setdefault(mr['alias_key'], mr['master_id'])
        except Exception:
            key2master = {}
        # 2026-27 fees where verified (else the 2025 fee, tagged 2025) — founder 2026-11-11
        from pg_admin.data import fees as _FEES
        fmap = _FEES.load_map(conn, {r['authority'] for r in rows})
        from pg_admin.data.clean_names import lookup_fn as _clean_lookup
        _look = _clean_lookup(conn)               # College Database clean name (founder 2026-11-29)
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        conn.close()
        logging.error("api_pg_predictor: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    conn.close()

    def _chance(closing):
        """Honest banding — never a false-precision percentage."""
        if not closing:
            return 'unknown'
        if rank <= closing * 0.75:
            return 'high'
        if rank <= closing:
            return 'good'
        return 'reach'

    import re as _re
    results = []
    _sg_cache = {}
    for r in rows:
        d = _RB.present(as_dict(r))               # r1..closing_rank = All-India; *_state + rank_basis for state ranks
        d['chance'] = _chance(d.get('closing_rank'))
        d['fee_period'] = 'year'                   # college fee is annual tuition (founder 2026-10-06)
        _FEES.attach(None, [d], fmap=fmap, base_year=year)   # fee / fee_year / fee_label / fee_info
        _c = d.get('course') or ''
        if _c not in _sg_cache:
            _sg_cache[_c] = _SG.public_group(_SG.group_of(_c, _sg_ctx))
        d['speciality_group'] = _sg_cache[_c]      # clinical | non_clinical | '' (2026-10-08)
        _k = _re.sub(r'[^a-z0-9]+', ' ', (d.get('institute') or '').lower()).strip()
        d['pg_college_id'] = key2master.get(_k)   # → /api/pg/pg-colleges/<id>, or None
        d['college_id'], d['college_clean'] = _look(d.get('institute'))
        results.append(d)
    return jsonify({'ok': True, 'year': year, 'rank': rank,
                    'count': len(results), 'total': total,
                    'truncated': total > len(results), 'results': results,
                    'branch': branch if branch in _SG.BRANCH_PARAMS else ''})


def api_pg_predictor_filters():
    """GET /api/pg/predictor/filters[?authority=&quota=]

    CASCADING option lists, straight from the loaded dataset (founder 2026-07-28):
      - no args      -> authorities (+ all categories/states, for compatibility)
      - ?authority=  -> the quotas that actually exist for THAT authority
      - ?authority=&quota= -> the categories that exist for that authority+quota

    So the dropdowns only ever offer combinations that return results, instead of
    a flat list where most choices find nothing.
    """
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    authority = (request.args.get('authority') or '').strip()
    quota = (request.args.get('quota') or '').strip()
    degree_group = (request.args.get('degree_group') or '').strip()
    authority_type = (request.args.get('authority_type') or '').strip()
    conn = get_db()
    out = {'ok': True, 'year': None, 'authorities': [], 'quotas': [],
           'categories': [], 'states': []}
    try:
        yr = conn.execute("SELECT COALESCE(MAX(year), 0) AS y FROM pg_cutoffs").fetchone()
        year = int(yr['y']) if yr and yr['y'] else 0
        out['year'] = year or None
        if not year:
            return jsonify(out)

        # Scope every option list to the active predictor (degree_group) + tab
        # (authority_type), and never offer stipend-only reference rows, so the
        # dropdowns match what /predictor will actually return.
        base = "AND COALESCE(is_reference,0) = 0"
        _dg = _degree_group_sql(degree_group)
        if _dg:
            base += " AND " + _dg
        if HIDE_DNB:
            base += " AND " + no_dnb_sql()
        _at = _authority_type_sql(authority_type)
        if _at:
            base += " AND " + _at

        def _distinct(col, extra_where='', extra_params=()):
            return [r[col] for r in conn.execute(
                f"SELECT DISTINCT {col} FROM pg_cutoffs "
                f" WHERE year = ? AND COALESCE({col},'') <> '' {base} {extra_where} "
                f" ORDER BY {col}", (year,) + tuple(extra_params)).fetchall()]

        out['authorities'] = _distinct('authority')
        out['states'] = _distinct('state')
        if authority:
            out['quotas'] = _distinct('quota', 'AND authority = ?', (authority,))
            if quota:
                out['categories'] = _distinct(
                    'category', 'AND authority = ? AND quota = ?', (authority, quota))
            else:
                out['categories'] = _distinct('category', 'AND authority = ?', (authority,))
        else:
            out['quotas'] = _distinct('quota')
            out['categories'] = _distinct('category')
    except Exception as e:
        logging.error("api_pg_predictor_filters: %s", e)
    finally:
        conn.close()
    return jsonify(out)


def api_pg_predictor_courses():
    """GET /api/pg/predictor/courses?q=&authority=&limit=

    Speciality/course names matching a typed fragment — powers the type-ahead on
    the site so a doctor picks a real course instead of guessing a keyword that
    may match nothing. Scoped to the chosen authority when given.
    (founder 2026-07-28)"""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    q = (request.args.get('q') or '').strip()
    authority = (request.args.get('authority') or '').strip()
    degree_group = (request.args.get('degree_group') or '').strip()
    authority_type = (request.args.get('authority_type') or '').strip()
    branch = (request.args.get('branch') or '').strip().lower()   # optional (2026-10-07)
    try:
        limit = min(int(request.args.get('limit') or 20), 50)
    except (TypeError, ValueError):
        limit = 20
    # all=1 → the COMPLETE course list A–Z, uncapped — for dropdowns (Management/NRI enquiry form's
    # speciality 1/2/3), so no course is ever cut off. (2026-10-21)
    want_all = (request.args.get('all') or '').strip() in ('1', 'true', 'yes')
    conn = get_db()
    courses = []
    try:
        yr = conn.execute("SELECT COALESCE(MAX(year), 0) AS y FROM pg_cutoffs").fetchone()
        year = int(yr['y']) if yr and yr['y'] else 0
        if year:
            # The scope's full course list (course, count) is cached per worker and keyed
            # by the dataset version; the typed text is matched in Python with the SAME
            # rules as smart_name_clause. ~1.3 s → a few ms. (speed audit 2026-10-09)
            from pg_admin import perf
            ck = ('courses', perf.cutoffs_version(conn), year, authority, degree_group.lower(),
                  authority_type.lower(), branch)
            scope = perf.cache_get(ck)
            if scope is None:
                where = ["year = ?", "COALESCE(course,'') <> ''", "COALESCE(is_reference,0) = 0"]
                params = [year]
                if authority:
                    where.append("authority = ?")
                    params.append(authority)
                _dg = _degree_group_sql(degree_group)
                if _dg:
                    where.append(_dg)
                if HIDE_DNB:
                    where.append(no_dnb_sql())
                _at = _authority_type_sql(authority_type)
                if _at:
                    where.append(_at)
                from pg_admin.data import specialty_groups as _SG
                if branch in _SG.BRANCH_PARAMS:
                    _bc = _SG.courses_in_branch(conn, year, branch) or []
                    if _bc:
                        where.append("course IN (" + ','.join(['?'] * len(_bc)) + ")"); params.extend(_bc)
                    else:
                        where.append("1 = 0")
                # Most-offered courses first: a doctor typing 'radio' should see the
                # common MD Radiodiagnosis before a one-off variant.
                scope = [(r['course'], r['n']) for r in conn.execute(
                    f"SELECT course, COUNT(*) AS n FROM pg_cutoffs "
                    f" WHERE {' AND '.join(where)} "
                    f" GROUP BY course ORDER BY n DESC, course ASC", params).fetchall()]
                perf.cache_set(ck, scope, ttl=1800)
            if want_all:
                courses = sorted({c for c, _n in scope if smart_name_match(c, q)}, key=lambda x: x.lower())
            else:
                courses = [c for c, _n in scope if smart_name_match(c, q)][:limit]
    except Exception as e:
        logging.error("api_pg_predictor_courses: %s", e)
    finally:
        conn.close()
    return jsonify({'ok': True, 'courses': courses})


# ── College database + Favourites (founder 2026-08-11) ───────────────────────
def _college_row(r):
    """Shape a pg_colleges row for the API, parsing degree_groups back to a list."""
    d = as_dict(r)
    try:
        d['degree_groups'] = json.loads(d.get('degree_groups') or '[]')
    except Exception:
        d['degree_groups'] = []
    d['state'] = d.get('state') or None
    d['city'] = d.get('city') or None
    return d


def api_pg_colleges():
    """GET /api/pg/colleges?degree_group=&authority_type=&state=&institution_type=&q=&limit=

    The college master that powers the Favourites left-box browser. Auth: X-PG-Key.
    `q` substring-matches the name; the rest are exact scopes. (founder 2026-08-11)"""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    degree_group = (request.args.get('degree_group') or '').strip().lower()
    authority_type = (request.args.get('authority_type') or '').strip().lower()
    state = (request.args.get('state') or '').strip()
    institution_type = (request.args.get('institution_type') or '').strip()
    q = (request.args.get('q') or '').strip()
    try:
        limit = min(int(request.args.get('limit') or 500), 2000)
    except (TypeError, ValueError):
        limit = 500
    conn = get_db()
    where, params = ["1=1"], []
    if authority_type in ('allindia', 'state'):
        where.append("authority_type = ?"); params.append(authority_type)
    if degree_group in ('mdms', 'dnb'):
        where.append("degree_groups LIKE ?"); params.append(f'%"{degree_group}"%')
    if state:
        where.append("LOWER(TRIM(state)) = LOWER(TRIM(?))"); params.append(state)
    if institution_type:
        where.append("LOWER(TRIM(institution_type)) = LOWER(TRIM(?))"); params.append(institution_type)
    if q:
        frag, fp = smart_name_clause("name", q); where.append(frag); params.extend(fp)
    colleges = []
    try:
        rows = conn.execute(
            "SELECT college_id, name, institution_type, authority_type, state, city, "
            "       degree_groups, beds "
            f"  FROM pg_colleges WHERE {' AND '.join(where)} "
            "  ORDER BY name ASC LIMIT ?", params + [limit]).fetchall()
        colleges = [_college_row(r) for r in rows]
    except Exception as e:
        logging.error("api_pg_colleges: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()
    return jsonify({'ok': True, 'colleges': colleges, 'count': len(colleges)})


def api_pg_colleges_facets():
    """GET /api/pg/colleges/facets?degree_group=&authority_type=&state=

    Distinct institution_types + states for the filter chips, so the site never
    hard-codes them. Auth: X-PG-Key. (founder 2026-08-11)"""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    degree_group = (request.args.get('degree_group') or '').strip().lower()
    authority_type = (request.args.get('authority_type') or '').strip().lower()
    state = (request.args.get('state') or '').strip()
    conn = get_db()
    where, params = ["1=1"], []
    if authority_type in ('allindia', 'state'):
        where.append("authority_type = ?"); params.append(authority_type)
    if degree_group in ('mdms', 'dnb'):
        where.append("degree_groups LIKE ?"); params.append(f'%"{degree_group}"%')
    if state:
        where.append("LOWER(TRIM(state)) = LOWER(TRIM(?))"); params.append(state)
    base = ' AND '.join(where)
    out = {'ok': True, 'institution_types': [], 'states': []}
    try:
        out['institution_types'] = [r['institution_type'] for r in conn.execute(
            f"SELECT DISTINCT institution_type FROM pg_colleges "
            f" WHERE {base} AND COALESCE(institution_type,'') <> '' "
            f" ORDER BY institution_type", params).fetchall()]
        out['states'] = [r['state'] for r in conn.execute(
            f"SELECT DISTINCT state FROM pg_colleges "
            f" WHERE {base} AND COALESCE(state,'') <> '' "
            f" ORDER BY state", params).fetchall()]
    except Exception as e:
        logging.error("api_pg_colleges_facets: %s", e)
    finally:
        conn.close()
    return jsonify(out)


def api_pg_favorites():
    """Per-doctor college shortlist. Auth: X-PG-Key + Bearer token.
      GET  /api/pg/favorites            → {ok, favorites:[{college_id,name,…,added_at}]}
      POST /api/pg/favorites {college_id}→ idempotent add
      PUT  /api/pg/favorites {college_ids:[…]} → replace the whole set
    (founder 2026-08-11)"""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    token = _bearer_token()
    if not token:
        return jsonify({'ok': False, 'error': 'no_token'}), 401
    conn = get_db()
    try:
        user = _pg_user_by_token(conn, token)
        if not user:
            return jsonify({'ok': False, 'error': 'invalid_token'}), 401
        uid = user['id']

        if request.method == 'GET':
            rows = conn.execute(
                "SELECT f.college_id, f.added_at, c.name, c.institution_type, "
                "       c.authority_type, c.state, c.degree_groups "
                "  FROM pg_favorites f "
                "  LEFT JOIN pg_colleges c ON c.college_id = f.college_id "
                " WHERE f.user_id = ? ORDER BY f.added_at DESC", (uid,)).fetchall()
            favs = []
            for r in rows:
                d = as_dict(r)
                try:
                    d['degree_groups'] = json.loads(d.get('degree_groups') or '[]')
                except Exception:
                    d['degree_groups'] = []
                favs.append(d)
            return jsonify({'ok': True, 'favorites': favs})

        body = request.get_json(silent=True) or {}

        if request.method == 'PUT':
            ids = body.get('college_ids') or []
            clean = []
            for x in ids:
                try: clean.append(int(x))
                except (TypeError, ValueError): pass
            conn.execute("DELETE FROM pg_favorites WHERE user_id = ?", (uid,))
            for cid in clean:
                exists = conn.execute(
                    "SELECT 1 FROM pg_colleges WHERE college_id = ?", (cid,)).fetchone()
                if exists:
                    conn.execute(
                        "INSERT INTO pg_favorites (user_id, college_id) VALUES (?, ?) "
                        "ON CONFLICT (user_id, college_id) DO NOTHING", (uid, cid))
            conn.commit()
            return jsonify({'ok': True})

        # POST — idempotent add of one college.
        try:
            cid = int(body.get('college_id'))
        except (TypeError, ValueError):
            return jsonify({'ok': False, 'error': 'college_id required'}), 400
        if not conn.execute("SELECT 1 FROM pg_colleges WHERE college_id = ?", (cid,)).fetchone():
            return jsonify({'ok': False, 'error': 'unknown college_id'}), 404
        conn.execute(
            "INSERT INTO pg_favorites (user_id, college_id) VALUES (?, ?) "
            "ON CONFLICT (user_id, college_id) DO NOTHING", (uid, cid))
        conn.commit()
        return jsonify({'ok': True})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_pg_favorites: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def api_pg_favorite_delete(college_id):
    """DELETE /api/pg/favorites/<college_id> → remove one. Auth: X-PG-Key + Bearer."""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    token = _bearer_token()
    if not token:
        return jsonify({'ok': False, 'error': 'no_token'}), 401
    conn = get_db()
    try:
        user = _pg_user_by_token(conn, token)
        if not user:
            return jsonify({'ok': False, 'error': 'invalid_token'}), 401
        conn.execute("DELETE FROM pg_favorites WHERE user_id = ? AND college_id = ?",
                     (user['id'], college_id))
        conn.commit()
        return jsonify({'ok': True})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_pg_favorite_delete: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def api_pg_neetpg_pdfs():
    """GET /api/pg/neetpg-pdfs?category=&specialty=&state=&q=

    The NEET-PG cut-off PDF library for the goocampus.in user dashboard.

    Reads the SAME neetpg_pdfs library the goocampus.org page serves — one library,
    two front-ends — so uploads made in the existing admin appear on both. The
    goocampus.org page keeps its own behaviour untouched.

    Difference on .in (founder 2026-07-28): only REAL files are returned —
    published AND actually carrying a file — so the site never shows a
    "coming soon" placeholder. Metadata only; bytes come from /file.
    """
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    # Every filter the goocampus.org cut-off library exposes, so the .in dashboard
    # can reproduce the SAME UI (doc-type tabs, NEET-PG/DNB split, State, Specialty,
    # Quota & Category). category = 'neetpg'|'dnb'; doc_type = cutoff|mcc_profile|…
    category = (request.args.get('category') or '').strip()
    doc_type = (request.args.get('doc_type') or '').strip()
    specialty = (request.args.get('specialty') or '').strip()
    state = (request.args.get('state') or '').strip()
    quota = (request.args.get('quota') or request.args.get('quota_category') or '').strip()
    q = (request.args.get('q') or '').strip()

    # Hidden on the goocampus.in dashboard (founder 2026-09-23): the Cut-off PDFs and
    # our self-generated Stipend/Bond/Penalty PDF are no longer shown to doctors — the
    # live Stipend·Bond·Penalty data section replaces the latter, and cut-offs move out
    # of the doctor dashboard. They STAY in the goocampus.org College admin (nothing is
    # deleted); this only stops the public feed. The two official AIQ-MCC document types
    # (mcc_profile = College Profiles, mcc_bond_doc = Bond & Penalty) still show.
    where = ["COALESCE(is_active, 1) = 1", "COALESCE(is_published, 0) = 1",
             "file_data IS NOT NULL", "COALESCE(file_size, 0) > 0",
             "doc_type NOT IN ('cutoff', 'stipend_bond_penalty')"]
    params = []
    if category:
        where.append("category = ?"); params.append(category)
    if doc_type:
        where.append("doc_type = ?"); params.append(doc_type)
    if specialty:
        where.append("specialty = ?"); params.append(specialty)
    if state:
        where.append("state = ?"); params.append(state)
    if quota:
        where.append("quota_category = ?"); params.append(quota)
    if q:
        where.append("(title ILIKE ? OR specialty ILIKE ? OR file_name ILIKE ?)")
        params.extend([f"%{q}%"] * 3)

    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT id, title, category, doc_type, specialty, quota_category, state, "
            "       file_name, file_size, upload_date, published_at, "
            "       COALESCE(download_count,0) AS download_count "
            f"  FROM neetpg_pdfs WHERE {' AND '.join(where)} "
            "  ORDER BY state ASC, specialty ASC, title ASC", params).fetchall()
        # Filter values that actually exist, so the site's controls never offer a
        # choice that returns nothing. Keyed to match the .org UI's four filters.
        facets = {}
        for col in ('category', 'doc_type', 'specialty', 'state', 'quota_category'):
            facets[col + 's'] = [r[col] for r in conn.execute(
                f"SELECT DISTINCT {col} FROM neetpg_pdfs "
                "  WHERE COALESCE(is_active,1)=1 AND COALESCE(is_published,0)=1 "
                f"    AND file_data IS NOT NULL AND COALESCE({col},'') <> '' "
                "    AND doc_type NOT IN ('cutoff', 'stipend_bond_penalty') "
                f"  ORDER BY {col}").fetchall()]
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        conn.close()
        logging.error("api_pg_neetpg_pdfs: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    conn.close()

    base = _photo_base()
    pdfs = []
    for r in rows:
        d = as_dict(r)
        d['file_url'] = f"{base}/api/pg/neetpg-pdfs/{r['id']}/file"
        d['file_size_kb'] = round((r['file_size'] or 0) / 1024)
        if d.get('upload_date') is not None:
            d['upload_date'] = str(d['upload_date'])[:10]
        pdfs.append(d)
    return jsonify({'ok': True, 'count': len(pdfs), 'pdfs': pdfs, **facets})


def api_pg_neetpg_pdf_file(pdf_id):
    """GET /api/pg/neetpg-pdfs/:id/file — stream one PDF and count the download.

    Public (no key): it's the file itself, and only published+active rows with real
    bytes are ever served — the same content the goocampus.org library hands out."""
    blk = file_key_block()
    if blk:
        return blk
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT title, file_name, file_data FROM neetpg_pdfs "
            "  WHERE id = ? AND COALESCE(is_active,1)=1 AND COALESCE(is_published,0)=1",
            (pdf_id,)).fetchone()
        if not row or not row['file_data']:
            conn.close()
            abort(404)
        try:
            conn.execute("UPDATE neetpg_pdfs SET download_count = COALESCE(download_count,0)+1 "
                         "WHERE id = ?", (pdf_id,))
            conn.commit()
        except Exception:
            try: conn.rollback()
            except Exception: pass
        data = bytes(row['file_data'])
        fname = (row['file_name'] or f"{row['title']}.pdf").replace('"', '')
    except Exception as e:
        try: conn.close()
        except Exception: pass
        logging.error("api_pg_neetpg_pdf_file(%s): %s", pdf_id, e)
        abort(404)
    conn.close()
    return Response(data, mimetype='application/pdf',
                    headers={'Content-Disposition': f'inline; filename="{fname}"',
                             'Cache-Control': 'public, max-age=3600'})


# ══════════════════════════════════════════════════════════════════════════════
# Pricing, entitlements & coupons — the goocampus.in site + user dashboard call
# these. Everything below is X-PG-Key guarded like the rest of this file. Endpoints
# that act on a specific doctor also resolve that doctor from their login token.
# ══════════════════════════════════════════════════════════════════════════════

def _resolve_pg_user(conn):
    """The logged-in doctor for this request, or None.

    The site holds the session token issued at OTP verify. It forwards it as
    X-PG-User-Token (or ?token= / body token). A None result means "treat as a
    logged-out free visitor" — never an error, so public pricing still renders.
    """
    token = request.headers.get('X-PG-User-Token') or request.args.get('token')
    if not token and request.is_json:
        token = (request.get_json(silent=True) or {}).get('token')
    if not token:
        return None
    try:
        row = conn.execute(
            "SELECT id FROM pg_users WHERE session_token = ? "
            "AND (token_expires_at IS NULL OR token_expires_at > CURRENT_TIMESTAMP) "
            "AND COALESCE(is_blocked,0) = 0", (token,)).fetchone()
        return row['id'] if row else _team_session_user(conn, token)
    except Exception:
        try: conn.rollback()
        except Exception: pass
        return None


def api_pg_plans():
    """GET /api/pg/plans → the public pricing cards, exactly as configured in admin.

    Only active + public plans, each with its feature list resolved to plain values
    the site can render without knowing the schema. This is what a doctor sees on
    the pricing page.
    """
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    conn = get_db()
    try:
        plans = [dict(r) for r in conn.execute(
            "SELECT * FROM pg_plans WHERE COALESCE(is_active,1)=1 AND COALESCE(is_public,1)=1 "
            "ORDER BY sort_order, id").fetchall()]
        feats = {r['code']: dict(r) for r in conn.execute(
            "SELECT * FROM pg_features WHERE COALESCE(is_active,1)=1 "
            "ORDER BY sort_order, id").fetchall()}
        matrix = {}
        for r in conn.execute("SELECT * FROM pg_plan_features").fetchall():
            matrix.setdefault(r['plan_id'], {})[r['feature_code']] = dict(r)

        def _incl(pid, code):
            g = matrix.get(pid, {}).get(code)
            return bool(g and g['value_type'] != 'off')
        # ONE global order for ALL plans (rows align across columns): included in the
        # most plans first; nested plans → every plan's ticks sit at the top.
        inc_count = {code: sum(1 for p in plans if _incl(p['id'], code)) for code in feats}
        ordered_codes = sorted(
            feats.keys(),
            key=lambda c: (0 if c == 'pgcp_authority' else 1,   # pin Authority Support to the very top
                           -inc_count[c], 0 if (feats[c].get('resource_kind') == 'dashboard') else 1,
                           feats[c].get('sort_order') or 0, c))
        out = []
        for p in plans:
            grants = matrix.get(p['id'], {})
            features = []
            for code in ordered_codes:
                f = feats[code]
                g = grants.get(code)
                note = (g.get('note') or '') if g else ''
                # Authority Support: don't show at all on plans that don't include it (e.g. Free)
                if code == 'pgcp_authority' and (not g or g['value_type'] == 'off'):
                    continue
                if not g or g['value_type'] == 'off':
                    included, display = False, None
                elif note:
                    included, display = True, note            # e.g. authority scope text
                elif f['unit'] == 'boolean':
                    included, display = True, 'Included'      # boolean = just a tick
                elif g['limit_value'] is not None:
                    included, display = True, int(g['limit_value'])
                else:
                    included, display = True, 'Included'      # never show 'Unlimited' for these
                features.append({'code': code, 'name': f['name'], 'unit': f['unit'],
                                 'kind': f.get('resource_kind') or '',
                                 'included': included, 'value': display,
                                 'note': g['note'] if g else ''})
            try:
                highlights = json.loads(p.get('highlights') or '[]')
            except Exception:
                highlights = []
            out.append({
                'id': p['id'], 'code': p['code'], 'name': p['name'],
                'tagline': p.get('tagline') or '', 'description': p.get('description') or '',
                'plan_kind': p.get('plan_kind') or 'paid',
                'price': float(p.get('price') or 0),
                'gst_percent': float(p.get('gst_percent') or 0),
                'price_incl_gst': round(float(p.get('price') or 0) * (1 + float(p.get('gst_percent') or 0) / 100.0), 2),
                'compare_at_price': float(p['compare_at_price']) if p.get('compare_at_price') else None,
                'currency': p.get('currency') or 'INR',
                'billing_period': p.get('billing_period') or 'one_time',
                'badge_text': p.get('badge_text') or '', 'badge_color': p.get('badge_color') or '',
                'accent_color': p.get('accent_color') or '', 'is_featured': bool(p.get('is_featured')),
                'cta_label': p.get('cta_label') or '', 'highlights': highlights,
                'features': features,
            })
        return jsonify({'ok': True, 'plans': out})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_pg_plans: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def api_pg_entitlements():
    """GET /api/pg/entitlements → this doctor's plan + every limit/used/remaining.

    One call powers the whole dashboard: which sections to show, what to grey out,
    and the "2 of 3 PDFs used — upgrade for the rest" nudges.
    """
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    from pg_admin.data import entitlements
    conn = get_db()
    try:
        uid = _resolve_pg_user(conn)
        ent = entitlements.summary(conn, uid)
        missing, name_missing = [], False
        if uid:
            _pr = conn.execute("SELECT * FROM pg_users WHERE id = ?", (uid,)).fetchone()
            _pr = dict(_pr) if _pr else {}
            _st = _status_fields(conn, _pr)
            missing, name_missing = _st['missing'], _st['name_missing']
        # Surface plan/features at the TOP LEVEL too (flat contract), in addition to the
        # nested `entitlements` — so both { plan } and { entitlements: { plan } } work.
        # profile_complete/missing: state + rank + score are mandatory before the College Predictor;
        # name_missing only drives a gentle "name your account" nudge (2026-10-19).
        return jsonify({'ok': True, 'logged_in': bool(uid),
                        'entitlements': ent,
                        'plan': ent.get('plan'), 'features': ent.get('features'),
                        'profile_complete': bool(uid) and _st['profile_complete'], 'missing': missing,
                        'name_missing': name_missing,
                        'score_required': bool(uid) and _st['score_required'],
                        'scorecard': _st['scorecard'] if uid else {}})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_pg_entitlements: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def api_pg_entitlement_consume():
    """POST /api/pg/entitlements/consume {feature, item_key?} → allow + record.

    The gate the site calls the instant a doctor opens a gated thing (a PDF, a new
    state). It re-checks server-side — the front-end greying-out is a courtesy, this
    is the real fence — and only records usage when it actually allows the action.
    Returns 402 with the entitlement info when blocked, so the site can show the
    right upgrade prompt.
    """
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    from pg_admin.data import entitlements
    data = request.get_json(silent=True) or {}
    feature = (data.get('feature') or '').strip()
    item_key = data.get('item_key')
    if not feature:
        return jsonify({'ok': False, 'error': 'feature required'}), 400
    conn = get_db()
    try:
        uid = _resolve_pg_user(conn)
        if not uid:
            return jsonify({'ok': False, 'allowed': False, 'reason': 'login_required'}), 401
        allowed, info = entitlements.check(conn, uid, feature, item_key=item_key)
        if not allowed:
            return jsonify({'ok': True, 'allowed': False, 'info': info}), 402
        entitlements.consume(conn, uid, feature, item_key=item_key)
        conn.commit()
        return jsonify({'ok': True, 'allowed': True, 'info': info})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_pg_entitlement_consume: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def api_pg_coupon_validate():
    """POST /api/pg/coupons/validate {code, plan_id} → discount + payable.

    Read-only: it prices the discount so the checkout can show it, but never burns
    a use. Redemption happens only after payment succeeds (built with the Razorpay
    step, not here). Works for logged-out visitors too, so the pricing page can
    preview a code before login.
    """
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    from pg_admin.data import coupons as coupon_lib
    data = request.get_json(silent=True) or {}
    code = (data.get('code') or '').strip()
    plan_id = data.get('plan_id')
    conn = get_db()
    try:
        uid = _resolve_pg_user(conn)
        ok, res = coupon_lib.validate(conn, code, plan_id=plan_id, user_id=uid)
        return jsonify({'ok': ok, 'result': res})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_pg_coupon_validate: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def _bearer_token():
    """The doctor's session token from an Authorization: Bearer header — the form
    goocampus.in's dashboard uses — falling back to X-PG-User-Token / ?token=."""
    auth = request.headers.get('Authorization') or ''
    if auth.lower().startswith('bearer '):
        return auth[7:].strip()
    return (request.headers.get('X-PG-User-Token') or request.args.get('token') or '').strip()


# ── Doctor profile field blueprint ──────────────────────────────────────────
# SINGLE source of truth for what the doctor's profile is, shared by BOTH the
# goocampus.org admin (pg_users) and the goocampus.in Edit Profile. GET returns
# this blueprint + the doctor's current values so the site renders the form
# dynamically — add a field here (and its pg_users column) and it auto-appears on
# goocampus.in with no change on their side. 'editable': False = show read-only.
PG_PROFILE_BLUEPRINT = [
    {'key': 'name',              'label': 'Full Name',                 'type': 'text',   'editable': True,  'required': True},
    {'key': 'state',             'label': 'Home / Domicile State',     'type': 'text',   'editable': True,  'required': True},
    {'key': 'neet_pg_year',      'label': 'NEET-PG Year',              'type': 'text',   'editable': True},
    {'key': 'neet_pg_score',     'label': 'NEET-PG Score',             'type': 'number', 'editable': True},
    {'key': 'neet_pg_rank',      'label': 'NEET-PG Rank (All India)',  'type': 'number', 'editable': True},
    {'key': 'home_state_rank',   'label': 'Home-State Merit Rank',     'type': 'number', 'editable': True},
    {'key': 'college',           'label': 'MBBS College',              'type': 'text',   'editable': True},
    # standardised profile (founder 2026-11-19): the MBBS college picked from the College Database
    # (/api/pg/college-lookup?mbbs=1 → id); saving it also fills 'college' with the database name
    {'key': 'mbbs_college_id',   'label': 'MBBS College (from list)',  'type': 'college', 'editable': True},
    {'key': 'mbbs_year',         'label': 'MBBS completion year',      'type': 'text',   'editable': True},
    {'key': 'internship_done',   'label': 'Internship completed',      'type': 'boolean', 'editable': True},
    {'key': 'city',              'label': 'City',                      'type': 'text',   'editable': True},
    {'key': 'email',             'label': 'Email',                     'type': 'email',  'editable': True},
    {'key': 'mobile',            'label': 'Mobile',                    'type': 'tel',    'editable': False},
    {'key': 'photo_url',         'label': 'Profile Photo',             'type': 'image',  'editable': True},
]
# Speciality interest (founder 2026-12-03): priority 1-3 = a speciality from the standard list ('select', options) +
# the fees per year the doctor will pay for it — one section, optional. Replaces the free-text 'Target Speciality';
# target_speciality is kept filled ("Spec 1, Spec 2, Spec 3") for the Desk / choice-list PDF / other readers.
from pg_admin.data import speciality_interest as _SI
PG_PROFILE_BLUEPRINT += _SI.blueprint()
_PG_INT_FIELDS = {'neet_pg_rank', 'neet_pg_score', 'home_state_rank', 'mbbs_college_id'}
_PG_BOOL_FIELDS = {'internship_done'}          # nullable: blank = not answered yet
_PROFILE_COLS_READY = {'done': False}


def _ensure_profile_cols(conn):
    """Standardised-profile columns on pg_users — once per process (never DDL on every request)."""
    if _PROFILE_COLS_READY['done']:
        return
    try:
        conn.execute("SET LOCAL lock_timeout = '3s'")
        for col, ddl in (('mbbs_college_id', 'INTEGER'), ('mbbs_year', "TEXT DEFAULT ''"), ('internship_done', 'BOOLEAN')):
            conn.execute(f"ALTER TABLE pg_users ADD COLUMN IF NOT EXISTS {col} {ddl}")
        conn.commit()
        _PROFILE_COLS_READY['done'] = True
    except Exception:
        conn.rollback()
    _SI.ensure_cols(conn)
    from pg_admin.data import guidance_nudge as _GN
    _GN.ensure_cols(conn)
    from pg_admin.data import neet_scorecard as _NS
    _NS.ensure_cols(conn)
# Once the doctor has CONFIRMED rank / score / home-state rank (My Allotments), Edit Profile shows them read-only:
# further changes go through the one-time correction (/api/pg/my/rank-confirm) or the team. (founder 2026-10-26)
_RANK_LOCKED = ('neet_pg_rank', 'neet_pg_score', 'home_state_rank')

# Founder 2026-10-20: sign-up stays mobile + OTP only. DOMICILE STATE is mandatory right after the
# first login — no dashboard without it (news, access, choice entry depend on it). NEET-PG RANK is
# mandatory only when the doctor opens the College Predictor. Score and name are optional (name gets
# a gentle nudge via "name_missing").
# Founder 2026-11-17 (supersedes the above): "dashboard first, then profile" — the dashboard opens
# right after OTP; a profile pop-up then asks NAME + DOMICILE STATE + NEET-PG RANK (+ score, optional)
# and becomes mandatory ~5 min after sign-up (registered_at). profile_complete = all of these on file.
PROFILE_REQUIRED = ('name', 'state', 'neet_pg_rank')


def profile_missing(row):
    """Which predictor-required profile fields a pg_users row still lacks ([] = complete)."""
    row = row or {}
    out = []
    for k in PROFILE_REQUIRED:
        v = row.get(k)
        if k in ('neet_pg_rank', 'neet_pg_score'):
            try:
                ok = int(v or 0) > 0
            except (TypeError, ValueError):
                ok = False
        else:
            ok = bool(str(v or '').strip())
        if not ok:
            out.append(k)
    return out


# Accounts created BEFORE this moment (UTC) keep the old rule: name + state on file = complete, so
# doctors who already gave their details are never pushed to add a rank (founder 2026-11-17). Rank is
# part of "complete" only for accounts created from here on. Set at go-live.
PROFILE_RANK_REQUIRED_FROM = datetime(2026, 11, 17, 18, 30)     # = 18 Nov 2026 00:00 IST


def profile_complete_for(row, missing=None):
    """The pop-up's "complete": name + state (+ NEET-PG rank for accounts created on/after
    PROFILE_RANK_REQUIRED_FROM). `missing` still lists the rank for everyone (Predictor prompt)."""
    row = row or {}
    missing = profile_missing(row) if missing is None else missing
    need = ['name', 'state']
    created = row.get('created_at')
    if isinstance(created, str):
        try: created = datetime.strptime(created[:19].replace('T', ' '), '%Y-%m-%d %H:%M:%S')
        except Exception: created = None
    if created is None or getattr(created, 'replace', None) and created.replace(tzinfo=None) >= PROFILE_RANK_REQUIRED_FROM:
        need.append('neet_pg_rank')
    return not any(k in missing for k in need)


def profile_status(conn, row):
    """(profile_complete, missing, scorecard_state) with the NEET rank/score/scorecard rule (founder 2026-12-04,
    pg_admin/data/neet_scorecard.py) on top of profile_complete_for. `row` must be the full pg_users row.
    While the rule's switch is OFF this equals the old answer."""
    row = row or {}
    miss = profile_missing(row)
    base = profile_complete_for(row, miss)
    sc, extra = {}, []
    try:
        from pg_admin.data import neet_scorecard as _NS
        if _NS.on_since(conn):
            sc = _NS.state(conn, row, profile_gate_applies(conn, row))
            extra = _NS.blocks(sc, row)
        else:
            sc = _NS.state(conn, row, False)
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.warning("profile_status: %s", e)
    miss = list(miss) + [k for k in extra if k in ('neet_pg_rank', 'neet_pg_score') and k not in miss]
    return (base and not extra), miss, sc


def _status_fields(conn, row):
    """The profile-completeness keys every doctor endpoint returns."""
    complete, miss, sc = profile_status(conn, row)
    return {'profile_complete': complete, 'missing': miss,
            'name_missing': not ((row or {}).get('name') or '').strip(),
            # NEET rule (2026-12-04): score_required = score is mandatory in the pop-up; scorecard = upload state
            'score_required': bool(sc.get('score_required')), 'scorecard': sc.get('scorecard') or {}}


def profile_gate_applies(conn, row):
    """The dashboard profile pop-up is ONLY for free doctors (founder 2026-11-17). Never for team /
    Counselling-Desk accounts, paid plans (Starter/Standard/Premium, incl. granted), or anyone with a
    PGCP invitation (paid or internal) — they fill the full onboarding form instead. Any error → False."""
    try:
        row = row or {}
        if int(row.get('is_team_member') or 0) or int(row.get('desk_access') or 0):
            return False
        from pg_admin.data import entitlements as _ent
        plan, _sub = _ent.effective_plan(conn, row.get('id'))
        code = ((plan or {}).get('code') or '').lower()
        if any(t in code for t in ('starter', 'standard', 'premium')):
            return False
        m10 = ''.join(ch for ch in str(row.get('mobile') or '') if ch.isdigit())[-10:]
        if m10 and conn.execute(
                "SELECT 1 FROM pg_pgcp_invitations WHERE status <> 'cancelled' AND "
                "RIGHT(regexp_replace(COALESCE(mobile,''),'[^0-9]','','g'),10) = ? LIMIT 1", (m10,)).fetchone():
            return False
        return True
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.warning("profile_gate_applies: %s", e)
        return False


def _pg_user_by_token(conn, token):
    row = conn.execute(
        "SELECT * FROM pg_users WHERE session_token = ? "
        "AND (token_expires_at IS NULL OR token_expires_at > CURRENT_TIMESTAMP) "
        "AND COALESCE(is_blocked,0) = 0", (token,)).fetchone()
    if row or not token:
        return row
    uid = _team_session_user(conn, token)
    return conn.execute("SELECT * FROM pg_users WHERE id = ?", (uid,)).fetchone() if uid else None


# ── Team members: several devices at once (founder 2026-10-31) ───────────────
# Doctor accounts (free / paid / internal) stay ONE device at a time: logging in elsewhere replaces
# pg_users.session_token, which signs the other device out. A TEAM member (is_team_member=1) whose current
# token is still valid keeps it, and the new device gets an extra token in pg_team_sessions. Extra tokens only
# work while the account is still a non-blocked team member.
def _team_extra_login(conn, uid, token, token_exp):
    # a SAVEPOINT, so a failure here never undoes the rest of the login (e.g. the used OTP being deleted)
    try:
        conn.execute("SAVEPOINT team_login")
    except Exception:
        return False
    try:
        u = conn.execute(
            "SELECT COALESCE((to_jsonb(u)->>'is_team_member')::int, 0) AS team, session_token, "
            "(u.token_expires_at IS NULL OR u.token_expires_at > CURRENT_TIMESTAMP) AS live "
            "FROM pg_users u WHERE u.id = ?", (uid,)).fetchone()
        if not (u and int(u['team'] or 0) == 1 and u['session_token'] and u['live']):
            conn.execute("RELEASE SAVEPOINT team_login")
            return False
        conn.execute("CREATE TABLE IF NOT EXISTS pg_team_sessions (token TEXT PRIMARY KEY, user_id INTEGER NOT NULL, "
                     "expires_at TIMESTAMP, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
        conn.execute("DELETE FROM pg_team_sessions WHERE expires_at < CURRENT_TIMESTAMP")
        conn.execute("INSERT INTO pg_team_sessions (token, user_id, expires_at) VALUES (?, ?, ?)", (token, uid, token_exp))
        conn.execute("UPDATE pg_users SET last_login_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                     (uid,))
        conn.execute("RELEASE SAVEPOINT team_login")
        return True
    except Exception as e:
        logging.warning("team extra login: %s", e)
        try: conn.execute("ROLLBACK TO SAVEPOINT team_login")
        except Exception: pass
        return False


def _team_session_user(conn, token):
    """user id for an extra team-member token, else None (never raises; a SAVEPOINT keeps a failure here
    from aborting the caller's transaction)."""
    try:
        conn.execute("SAVEPOINT team_tok")
        r = conn.execute(
            "SELECT u.id FROM pg_team_sessions s JOIN pg_users u ON u.id = s.user_id WHERE s.token = ? "
            "AND (s.expires_at IS NULL OR s.expires_at > CURRENT_TIMESTAMP) AND COALESCE(u.is_blocked,0) = 0 "
            "AND COALESCE((to_jsonb(u)->>'is_team_member')::int, 0) = 1", (token,)).fetchone()
        conn.execute("RELEASE SAVEPOINT team_tok")
        return r['id'] if r else None
    except Exception:
        try: conn.execute("ROLLBACK TO SAVEPOINT team_tok")
        except Exception: pass
        return None


def _guidance_state(conn, row, locked):
    try:
        from pg_admin.data import guidance_nudge as _GN
        return _GN.state(conn, row, locked)
    except Exception as e:
        logging.warning("guidance_state: %s", e)
        return {'show': False, 'missing': []}


def api_pg_guidance_nudge():
    """POST /api/pg/guidance-nudge {event: 'shown'|'later'} — the website reports the "complete your profile for
    college offers" pop-up was displayed / closed with Later. Auth like /api/pg/profile. (founder 2026-12-04)
    Also {event: 'profile_shown'|'profile_closed'} — the MANDATORY name/state/rank/score pop-up was displayed /
    closed with × (founder 2026-12-07, so the team sees who saw it and left)."""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    token = _bearer_token()
    if not token:
        return jsonify({'ok': False, 'error': 'no_token'}), 401
    event = ((request.get_json(silent=True) or {}).get('event') or '').strip()
    conn = get_db()
    try:
        _ensure_profile_cols(conn)
        row = _pg_user_by_token(conn, token)
        if not row:
            return jsonify({'ok': False, 'error': 'invalid_token'}), 401
        from pg_admin.data import guidance_nudge as _GN
        if not _GN.record(conn, as_dict(row)['id'], event):
            return jsonify({'ok': False, 'error': 'bad_event'}), 400
        return jsonify({'ok': True})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_pg_guidance_nudge: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def api_pg_scorecard():
    """NEET-PG scorecard (founder 2026-12-04) — optional, asked once.
      GET  /api/pg/scorecard → {ok, scorecard:{required(always false), ask, offered, uploaded, uploaded_at, file_name, message}, …}
      POST /api/pg/scorecard  JSON {event:'later'} → the one-time ask is answered (never asked again)
      POST /api/pg/scorecard  multipart 'file'  (or JSON {file_b64, file_name}) — PDF/JPG/PNG/WEBP ≤ 10 MB → stored in R2.
    Auth like /api/pg/profile (X-PG-Key + Bearer)."""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    token = _bearer_token()
    if not token:
        return jsonify({'ok': False, 'error': 'no_token'}), 401
    conn = get_db()
    try:
        _ensure_profile_cols(conn)
        row = _pg_user_by_token(conn, token)
        if not row:
            return jsonify({'ok': False, 'error': 'invalid_token'}), 401
        row = as_dict(row)
        if request.method == 'POST':
            from pg_admin.data import neet_scorecard as _NS
            _j = request.get_json(silent=True) or {}
            if not request.files and _j.get('event') == 'later':      # skipped the one-time optional ask
                _NS.record_later(conn, row['id'])
                row = dict(conn.execute("SELECT * FROM pg_users WHERE id = ?", (row['id'],)).fetchone())
                return jsonify({'ok': True, **_status_fields(conn, row)})
            f = request.files.get('file')
            if f:
                data, fname = f.read(_NS.MAX_BYTES + 1), f.filename
            else:
                import base64
                j = request.get_json(silent=True) or {}
                try:
                    b64 = str(j.get('file_b64') or '')
                    data = base64.b64decode(b64.split(',', 1)[-1]) if b64 else b''
                except Exception:
                    data = b''
                fname = j.get('file_name') or ''
            ok, err = _NS.save_upload(conn, row, data, fname)
            if not ok:
                return jsonify({'ok': False, 'error': err, 'max_mb': _NS.MAX_BYTES // (1024 * 1024),
                                'allowed': ['pdf', 'jpg', 'png', 'webp']}), (503 if err == 'storage_unavailable' else 400)
            row = dict(conn.execute("SELECT * FROM pg_users WHERE id = ?", (row['id'],)).fetchone())
        return jsonify({'ok': True, **_status_fields(conn, row)})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_pg_scorecard: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def api_pg_profile():
    """Two-way doctor profile sync with the goocampus.in dashboard, on the SAME
    pg_users record the /admin/pg/users screen shows — so the two always match.

      GET  /api/pg/profile → {ok, fields:[blueprint], values:{key:value}}  (render the form)
      POST /api/pg/profile → saves the editable fields (whitelisted to the blueprint)

    Auth: X-PG-Key handshake + the doctor's session token (Bearer).
    Back-compat: old payloads with first_name/last_name/mbbs_college still work."""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    token = _bearer_token()
    if not token:
        return jsonify({'ok': False, 'error': 'no_token'}), 401
    conn = get_db()
    try:
        # NEET-PG score column (added 2026-09-24 when the 2026 results dropped).
        try:
            conn.execute("ALTER TABLE pg_users ADD COLUMN IF NOT EXISTS neet_pg_score INTEGER")
            conn.commit()
        except Exception:
            conn.rollback()
        try:
            from pg_admin import allotments as _al
            _al.ensure(conn)
        except Exception:
            conn.rollback()
        _ensure_profile_cols(conn)
        row = _pg_user_by_token(conn, token)
        if not row:
            return jsonify({'ok': False, 'error': 'invalid_token'}), 401
        row = as_dict(row)
        _locked = row.get('rank_confirmed_at') is not None

        if request.method == 'GET':
            fields = [dict(f, editable=False, locked_reason='Confirmed — use "Correct my rank" in My Allotments')
                      if (_locked and f['key'] in _RANK_LOCKED) else f for f in PG_PROFILE_BLUEPRINT]
            values = {}
            for f in PG_PROFILE_BLUEPRINT:
                v = row.get(f['key'])
                values[f['key']] = '' if v is None else v
            _miss = profile_missing(row)
            _reg = row.get('created_at')
            return jsonify({'ok': True, 'fields': fields, 'values': values, 'rank_confirmed': _locked,
                            # sign-up time (UTC ISO) — the website's 5-minute "profile becomes mandatory" clock
                            'registered_at': (_reg.isoformat() + ('' if _reg.tzinfo else 'Z'))
                                             if hasattr(_reg, 'isoformat') else (str(_reg) if _reg else None),
                            # profile_gate: show the pop-up at all (free doctors only); profile_complete: its rule
                            'profile_gate': profile_gate_applies(conn, row),
                            **_status_fields(conn, row),
                            # "Complete your profile to get college offers" pop-up, once per login (2026-12-04)
                            'guidance_nudge': _guidance_state(conn, row, _locked)})

        # POST — save the doctor's edits.
        data = request.get_json(silent=True) or {}
        # Back-compat aliases from the old goocampus.in payload shape.
        if 'name' not in data and (data.get('first_name') or data.get('last_name')):
            data['name'] = ((data.get('first_name') or '') + ' ' + (data.get('last_name') or '')).strip()
        if 'college' not in data and data.get('mbbs_college'):
            data['college'] = data.get('mbbs_college')

        sets, params = [], []
        for f in PG_PROFILE_BLUEPRINT:
            if not f.get('editable') or f['key'] not in data:
                continue
            k = f['key']
            if _locked and k in _RANK_LOCKED:
                continue                  # confirmed ranks change only via the one-time correction / the team
            # Home / domicile state LOCKS after the first save (it also sets the choice-list
            # home state) — ignore later changes so it can't diverge (server-side lock).
            if k == 'state' and (row.get('state') or '').strip():
                continue
            val = data.get(k)
            if k in _SI.SPEC_KEYS:
                val = _SI.clean_spec(val)          # only a value from the list (else cleared)
            elif k == _SI.COURSE_KEY:
                val = _SI.clean_course(val)        # MD/MS · DNB · Both
            elif k in _SI.FEE_KEYS:
                val = _SI.clean_fee(val)
            elif k in _PG_INT_FIELDS:
                s = str(val).strip() if val is not None else ''
                try:
                    val = int(s) if s != '' else None
                except (ValueError, TypeError):
                    val = None
                if k == 'mbbs_college_id' and val:
                    m = conn.execute("SELECT college_name FROM pg_college_master WHERE id = ?", (val,)).fetchone()
                    if not m:
                        continue                  # unknown id: ignore rather than store a dangling link
                    if 'college' not in data:     # keep the text field in step with the picked college
                        sets.append("college = ?"); params.append(m['college_name'])
            elif k in _PG_BOOL_FIELDS:
                s = str(val).strip().lower() if val is not None else ''
                val = True if s in ('1', 'true', 'yes', 'on') else False if s in ('0', 'false', 'no', 'off') else None
            else:
                val = (str(val).strip() if val is not None else '')
            sets.append(f"{k} = ?")
            params.append(val)
        if any(k in data for k in _SI.SPEC_KEYS):     # keep the old free-text field in step
            merged = {k: (_SI.clean_spec(data.get(k)) if k in data else (row.get(k) or '')) for k in _SI.SPEC_KEYS}
            if any(merged.values()) or (row.get('target_speciality') or '').strip() == _SI.joined(
                    {k: row.get(k) or '' for k in _SI.SPEC_KEYS}):
                sets.append("target_speciality = ?"); params.append(_SI.joined(merged))
        if not sets:
            return jsonify({'ok': True, 'updated': 0, **_status_fields(conn, row)})
        params.append(row['id'])
        # The doctor typing their own All-India rank (Edit Profile / the predictor's rank prompt) IS a confirmation —
        # never ask them to confirm it again (founder 2026-10-26, Dr. Anjali's feedback).
        _own_rank = any(x.startswith('neet_pg_rank =') for x in sets) and \
            (params[[x.split(' =')[0] for x in sets].index('neet_pg_rank')] or 0) > 0
        conn.execute(
            f"UPDATE pg_users SET {', '.join(sets)}, updated_by = 'goocampus.in', "
            f"updated_at = CURRENT_TIMESTAMP"
            + (", rank_confirmed_at = COALESCE(rank_confirmed_at, CURRENT_TIMESTAMP), "
               "rank_prompt_closed_at = COALESCE(rank_prompt_closed_at, CURRENT_TIMESTAMP)" if _own_rank else "")
            + " WHERE id = ?", params)
        try:      # profile history (founder 2026-12-03): every field the doctor changed, with date + time
            from pg_admin.data import profile_history as _PH
            _PH.log_changes(conn, row['id'], row, {x.split(' =')[0]: v for x, v in zip(sets, params[:-1])},
                            'doctor', 'goocampus.in')
        except Exception as _he:
            logging.warning("api_pg_profile history: %s", _he)
        conn.commit()

        # The Home / Domicile State also becomes the doctor's LOCKED home state for the
        # free home-state choice list — set once, so the choice list opens right away.
        st = (data.get('state') or '').strip()
        if st:
            try:
                has_home = conn.execute("SELECT 1 FROM pg_doctor_states WHERE user_id = ? "
                                        "AND role = 'home'", (row['id'],)).fetchone()
                if not has_home:
                    conn.execute("INSERT INTO pg_doctor_states (user_id, state, role, locked) "
                                 "VALUES (?,?, 'home', 1)", (row['id'], st))
                    conn.commit()
            except Exception:
                conn.rollback()
        try:      # the profile pop-up stops for good once rank + course + speciality + fee are on file
            from pg_admin.data import guidance_nudge as _GN
            _GN.mark_done_if_complete(conn, row['id'])
        except Exception as _ge:
            logging.warning("api_pg_profile guidance: %s", _ge)
        _after = conn.execute("SELECT * FROM pg_users WHERE id = ?", (row['id'],)).fetchone()
        _after = dict(_after) if _after else {}
        return jsonify({'ok': True, 'updated': len(sets), **_status_fields(conn, _after)})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_pg_profile: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


# ── Razorpay checkout ────────────────────────────────────────────────────────
# Payment lives on the portal (server-side) so the Razorpay SECRET never touches
# the goocampus.in browser. Flow: create-order (server makes a Razorpay order for
# the plan price − coupon) → the site opens Razorpay Checkout with the public
# key_id → verify (server checks the signature, starts the subscription, burns the
# coupon). No SDK needed: REST via `requests`, signature via stdlib HMAC.

def _razorpay_creds():
    return ((os.environ.get('RAZORPAY_KEY_ID') or '').strip(),
            (os.environ.get('RAZORPAY_KEY_SECRET') or '').strip())


def _ensure_pg_orders(conn):
    try:
        conn.execute('''CREATE TABLE IF NOT EXISTS pg_orders (
            id SERIAL PRIMARY KEY,
            razorpay_order_id TEXT UNIQUE,
            user_id INTEGER,
            plan_id INTEGER,
            amount NUMERIC(12,2) DEFAULT 0,
            discount NUMERIC(12,2) DEFAULT 0,
            payable NUMERIC(12,2) DEFAULT 0,
            coupon_code TEXT DEFAULT '',
            coupon_id INTEGER,
            status TEXT DEFAULT 'created',
            razorpay_payment_id TEXT DEFAULT '',
            subscription_id INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            paid_at TIMESTAMP
        )''')
        try:
            conn.execute("ALTER TABLE pg_orders ADD COLUMN IF NOT EXISTS gst NUMERIC(12,2) DEFAULT 0")
        except Exception:
            conn.rollback()
        try:
            # ₹4,999 paid-session upgrade credit (founder 2026-11-17) — see session_api.
            conn.execute("ALTER TABLE pg_orders ADD COLUMN IF NOT EXISTS session_credit NUMERIC(12,2) DEFAULT 0")
            conn.execute("ALTER TABLE pg_orders ADD COLUMN IF NOT EXISTS session_booking_id INTEGER")
        except Exception:
            conn.rollback()
        conn.commit()
    except Exception:
        conn.rollback()


def _start_pg_subscription(conn, user_id, plan, price_paid, discount, coupon_code, payment_ref, source):
    """Insert an active subscription for the plan; returns its id."""
    from datetime import datetime as _dt, timedelta as _td
    exp = None
    if plan.get('duration_days'):
        try:
            exp = (_dt.utcnow() + _td(days=int(plan['duration_days']))).strftime('%Y-%m-%d %H:%M:%S')
        except (ValueError, TypeError):
            exp = None
    row = conn.execute(
        "INSERT INTO pg_subscriptions (user_id, plan_id, status, expires_at, price_paid, "
        " discount_amount, coupon_code, payment_ref, source) "
        "VALUES (?, ?, 'active', ?, ?, ?, ?, ?, ?) RETURNING id",
        (user_id, plan['id'], exp, float(price_paid or 0), float(discount or 0),
         coupon_code or '', payment_ref or '', source)).fetchone()
    return row['id']


def api_pg_checkout_create_order():
    """POST /api/pg/checkout/create-order {plan_id, coupon_code?} → a Razorpay order
    for the plan price minus any coupon. Auth: X-PG-Key + the doctor's login token.
    If a coupon makes it free, the subscription is started immediately (no payment)."""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    key_id, key_secret = _razorpay_creds()
    if not (key_id and key_secret):
        return jsonify({'ok': False, 'error': 'payments_not_configured'}), 503
    token = _bearer_token()
    if not token:
        return jsonify({'ok': False, 'error': 'login_required'}), 401
    from pg_admin.data import coupons as coupon_lib
    data = request.get_json(silent=True) or {}
    plan_id = data.get('plan_id')
    code = (data.get('coupon_code') or '').strip()
    conn = get_db()
    try:
        _ensure_pg_orders(conn)
        user = as_dict(_pg_user_by_token(conn, token) or {})
        if not user:
            return jsonify({'ok': False, 'error': 'invalid_token'}), 401
        uid = user['id']
        plan = conn.execute("SELECT * FROM pg_plans WHERE id = ? AND COALESCE(is_active,1) = 1", (plan_id,)).fetchone()
        if not plan:
            return jsonify({'ok': False, 'error': 'plan_not_found'}), 404
        plan = as_dict(plan)
        amount = float(plan.get('price') or 0)
        gst_pct = float(plan.get('gst_percent') or 0)
        if (plan.get('plan_kind') or 'paid') == 'free' or amount <= 0:
            return jsonify({'ok': False, 'error': 'plan_is_free'}), 400

        discount = 0.0
        coupon_id = None
        coupon_code = ''
        if code:
            ok, res = coupon_lib.validate(conn, code, plan_id=plan_id, user_id=uid)
            if not ok:
                return jsonify({'ok': False, 'error': res.get('error') or 'invalid_coupon'}), 400
            discount = float(res.get('discount') or 0)
            coupon_id = res.get('coupon_id')
            coupon_code = res.get('code') or code
        # Discount applies to the base price; GST is then added on the discounted amount.
        taxable = round(amount - discount, 2)
        gst = round(taxable * gst_pct / 100.0, 2)
        payable = round(taxable + gst, 2)

        # Fully covered by the coupon → activate now, no Razorpay charge.
        if payable <= 0:
            sub_id = _start_pg_subscription(conn, uid, plan, 0, discount, coupon_code, '', 'coupon_free')
            if coupon_id:
                coupon_lib.redeem(conn, coupon_id, user_id=uid, plan_id=plan['id'],
                                  subscription_id=sub_id, order_amount=amount,
                                  discount_amount=discount, code=coupon_code)
            conn.commit()
            return jsonify({'ok': True, 'free': True, 'subscription_id': sub_id, 'plan_id': plan['id']})

        # Paid-session upgrade credit (founder 2026-11-17): a FREE doctor who paid ₹4,999 for a
        # counselling session gets ₹4,999 off ONE Starter/Standard/Premium checkout within 30 days.
        # Applied to the FINAL GST-inclusive payable (never below ₹1); GST is re-derived from the
        # reduced payable. Marked used only when this order is verified (api_pg_checkout_verify).
        taxable_before = taxable
        session_credit, session_booking_id = 0.0, None
        try:
            from pg_admin.routes import session_api as _sess
            if _sess.plan_takes_credit(plan):
                _cr = _sess.available_credit(conn, uid)
                _amt = _sess.credit_for(payable, _cr['amount']) if _cr else 0.0
                if _amt > 0:
                    _payable = round(payable - _amt, 2)
                    _taxable, _gst = _sess.regrossed(_payable, gst_pct)
                    session_credit, session_booking_id = _amt, _cr['booking_id']
                    payable, taxable, gst = _payable, _taxable, _gst
        except Exception as _ce:
            try: conn.rollback()
            except Exception: pass
            logging.warning("checkout session credit: %s", _ce)

        paise = int(round(payable * 100))
        import requests as _rq
        try:
            rr = _rq.post('https://api.razorpay.com/v1/orders',
                          auth=(key_id, key_secret),
                          json={'amount': paise, 'currency': (plan.get('currency') or 'INR'),
                                'receipt': f'pg_{uid}_{plan_id}',
                                'notes': {'user_id': str(uid), 'plan_id': str(plan_id)}},
                          timeout=20)
        except Exception as e:
            logging.error("razorpay order request: %s", e)
            return jsonify({'ok': False, 'error': 'gateway_error'}), 502
        if rr.status_code not in (200, 201):
            logging.error("razorpay order %s: %s", rr.status_code, rr.text[:300])
            return jsonify({'ok': False, 'error': 'gateway_error'}), 502
        order = rr.json()
        conn.execute(
            "INSERT INTO pg_orders (razorpay_order_id, user_id, plan_id, amount, discount, "
            " gst, payable, coupon_code, coupon_id, status, session_credit, session_booking_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'created', ?, ?)",
            (order['id'], uid, plan_id, amount, discount, gst, payable, coupon_code, coupon_id,
             session_credit, session_booking_id))
        conn.commit()
        return jsonify({'ok': True, 'order_id': order['id'], 'amount': paise,
                        'currency': order.get('currency', 'INR'), 'key_id': key_id,
                        'plan_name': plan.get('name') or '',
                        'breakdown': {'base': amount, 'discount': discount,
                                      'taxable': taxable, 'gst_percent': gst_pct,
                                      'gst': gst, 'payable': payable,
                                      # session credit (GST-inclusive); taxable/gst above are AFTER it
                                      'session_credit': session_credit,
                                      'taxable_before_credit': taxable_before},
                        'prefill': {'name': user.get('name') or '',
                                    'email': user.get('email') or '',
                                    'contact': user.get('mobile') or ''}})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_pg_checkout_create_order: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def api_pg_checkout_verify():
    """POST /api/pg/checkout/verify {razorpay_order_id, razorpay_payment_id,
    razorpay_signature} → verify the signature, start the subscription, burn the
    coupon. Auth: X-PG-Key + the doctor's login token. Idempotent."""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    key_id, key_secret = _razorpay_creds()
    if not key_secret:
        return jsonify({'ok': False, 'error': 'payments_not_configured'}), 503
    token = _bearer_token()
    if not token:
        return jsonify({'ok': False, 'error': 'login_required'}), 401
    data = request.get_json(silent=True) or {}
    oid = (data.get('razorpay_order_id') or '').strip()
    pid = (data.get('razorpay_payment_id') or '').strip()
    sig = (data.get('razorpay_signature') or '').strip()
    if not (oid and pid and sig):
        return jsonify({'ok': False, 'error': 'missing_fields'}), 400
    import hmac as _hmac, hashlib as _hl
    expected = _hmac.new(key_secret.encode(), f"{oid}|{pid}".encode(), _hl.sha256).hexdigest()
    if not _hmac.compare_digest(expected, sig):
        return jsonify({'ok': False, 'error': 'signature_mismatch'}), 400
    from pg_admin.data import coupons as coupon_lib
    conn = get_db()
    try:
        _ensure_pg_orders(conn)
        user = as_dict(_pg_user_by_token(conn, token) or {})
        if not user:
            return jsonify({'ok': False, 'error': 'invalid_token'}), 401
        order = conn.execute("SELECT * FROM pg_orders WHERE razorpay_order_id = ?", (oid,)).fetchone()
        if not order:
            return jsonify({'ok': False, 'error': 'order_not_found'}), 404
        order = as_dict(order)
        if order.get('user_id') != user['id']:
            return jsonify({'ok': False, 'error': 'order_mismatch'}), 403
        if order.get('status') == 'paid':
            return jsonify({'ok': True, 'already': True, 'subscription_id': order.get('subscription_id'),
                            'plan_id': order.get('plan_id')})
        plan = as_dict(conn.execute("SELECT * FROM pg_plans WHERE id = ?", (order['plan_id'],)).fetchone() or {})
        sub_id = _start_pg_subscription(conn, user['id'], plan, order.get('payable'),
                                        order.get('discount'), order.get('coupon_code'), pid, 'razorpay')
        if order.get('coupon_id'):
            coupon_lib.redeem(conn, order['coupon_id'], user_id=user['id'], plan_id=order['plan_id'],
                              subscription_id=sub_id, order_amount=order.get('amount'),
                              discount_amount=order.get('discount'), code=order.get('coupon_code') or '')
        conn.execute("UPDATE pg_orders SET status='paid', razorpay_payment_id=?, subscription_id=?, "
                     "paid_at=CURRENT_TIMESTAMP WHERE id=?", (pid, sub_id, order['id']))
        # Consume the paid-session upgrade credit used on this order (once; same transaction).
        _credit_conflict = None
        if order.get('session_booking_id') and float(order.get('session_credit') or 0) > 0:
            _cu = conn.execute("UPDATE pg_session_bookings SET credit_used_order_id = ?, credit_used_at = CURRENT_TIMESTAMP, "
                               "updated_at = CURRENT_TIMESTAMP WHERE id = ? AND credit_used_order_id IS NULL "
                               "RETURNING id", (oid, order['session_booking_id'])).fetchone()
            if not _cu:
                # Rare double use: two plan checkouts opened with the credit and BOTH paid. The doctor has
                # paid, so the plan still activates — but flag it on the booking log for the team to settle.
                _prev = conn.execute("SELECT credit_used_order_id FROM pg_session_bookings WHERE id = ?",
                                     (order['session_booking_id'],)).fetchone()
                if _prev and str(_prev['credit_used_order_id'] or '') != str(oid):
                    logging.error("session credit used twice: booking %s, orders %s + %s",
                                  order['session_booking_id'], _prev['credit_used_order_id'], oid)
                    _credit_conflict = (order['session_booking_id'], _prev['credit_used_order_id'])
        conn.commit()
        # Logged only AFTER the payment is committed, so a logging hiccup can never undo it.
        if _credit_conflict:
            try:
                from pg_admin.routes import session_api as _sess
                _sess._log(conn, _credit_conflict[0], 'credit_conflict', _credit_conflict[1], oid,
                           'system', 'plan-verify')
                conn.commit()
            except Exception as _le:
                try: conn.rollback()
                except Exception: pass
                logging.warning("credit conflict log: %s", _le)
        # One pathway: a paid counselling plan (PGCP Starter/Standard/Premium) enters the
        # SAME onboarding flow as a team invite. Guarded — payment is already locked above,
        # so a hiccup here must never fail the confirmation. (founder 2026-09-25)
        if (plan.get('plan_kind') or '') == 'counselling':
            try:
                from pg_admin.routes.api_pgcp import ensure_paid_invitation
                ensure_paid_invitation(conn, user, plan, order.get('payable'), pid)
            except Exception as _e:
                try: conn.rollback()
                except Exception: pass
                logging.error("checkout->pgcp onboarding invite: %s", _e)
        return jsonify({'ok': True, 'subscription_id': sub_id, 'plan_id': order['plan_id']})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("api_pg_checkout_verify: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def _pay_test_admin():
    from core.users import get_user
    u = get_user()
    return u if (u and u.get('is_admin')) else None


def admin_pg_pay_test():
    """GET /admin/pg/pay-test?amount=1 — admin-only LIVE Razorpay health check. Creates a
    real ₹amount order with the portal's keys and opens Razorpay Checkout; on payment it
    verifies the signature. Confirms keys + order API + checkout + signature all work.
    Does NOT create any subscription. (founder 2026-09-24)"""
    import time as _t
    if not _pay_test_admin():
        return Response('Access denied', status=403)
    key_id, key_secret = _razorpay_creds()
    def _pg(body):
        return Response("<!doctype html><meta charset=utf-8><title>Razorpay test</title>"
                        "<body style='font-family:system-ui;padding:32px;max-width:640px;margin:0 auto;color:#1e293b'>"
                        + body + "</body>", mimetype='text/html')
    if not (key_id and key_secret):
        return _pg("<h2>❌ Razorpay is NOT configured</h2><p>The portal environment is missing "
                   "<code>RAZORPAY_KEY_ID</code> / <code>RAZORPAY_KEY_SECRET</code>. Payments cannot run "
                   "until these are set on the portal (Render env). Nothing else is wrong.</p>")
    try:
        amount = max(1, int(request.args.get('amount', 1)))
    except (TypeError, ValueError):
        amount = 1
    paise = amount * 100
    mode = 'LIVE (real money)' if key_id.startswith('rzp_live') else 'TEST (no real charge)'
    import requests as _rq
    try:
        rr = _rq.post('https://api.razorpay.com/v1/orders', auth=(key_id, key_secret),
                      json={'amount': paise, 'currency': 'INR', 'receipt': f'paytest_{int(_t.time())}',
                            'notes': {'purpose': 'gateway health test'}}, timeout=20)
    except Exception as e:
        return _pg(f"<h2>❌ Cannot reach Razorpay</h2><pre>{e}</pre>"
                   "<p>The keys exist but the order request failed (network/gateway).</p>")
    if rr.status_code not in (200, 201):
        return _pg(f"<h2>❌ Razorpay rejected the order ({rr.status_code})</h2>"
                   f"<pre>{rr.text[:500]}</pre><p>Usually means the API keys are wrong or the account "
                   "is not activated for payments.</p>")
    order = rr.json()
    html = ("<h2>Razorpay gateway test</h2>"
            "<p>Mode: <b>__MODE__</b> · Key: <code>__KEYID__</code> · Order: <code>__OID__</code></p>"
            "<p>Order created successfully ✅ — the keys and the order API work. Now complete the "
            "<b>₹__AMT__</b> payment to confirm the full round-trip (checkout + signature verify).</p>"
            "<button id='payb' style='background:#F58220;color:#fff;border:none;border-radius:8px;"
            "padding:12px 22px;font-weight:700;font-size:16px;cursor:pointer'>Pay ₹__AMT__ now</button>"
            "<div id='result' style='margin-top:20px;font-size:16px;font-weight:600'></div>"
            "<script src='https://checkout.razorpay.com/v1/checkout.js'></script>"
            "<script>"
            "document.getElementById('payb').onclick=function(){"
            " var rzp=new Razorpay({key:'__KEYID__',amount:__PAISE__,currency:'INR',order_id:'__OID__',"
            "  name:'GooCampus',description:'Gateway health test ₹__AMT__',theme:{color:'#F58220'},"
            "  handler:function(resp){"
            "   fetch('/admin/pg/pay-test/verify',{method:'POST',headers:{'Content-Type':'application/json'},"
            "    body:JSON.stringify({order_id:resp.razorpay_order_id||'__OID__',payment_id:resp.razorpay_payment_id,signature:resp.razorpay_signature})})"
            "   .then(function(r){return r.json();}).then(function(j){"
            "    document.getElementById('result').innerHTML= j.ok?"
            "     '<span style=\"color:#166534\">✅ Payment captured AND signature verified — the gateway is fully working. Payment id: '+j.payment_id+'</span>':"
            "     '<span style=\"color:#b91c1c\">❌ Verify failed: '+(j.error||'')+'</span>';"
            "   });"
            "  },"
            "  modal:{ondismiss:function(){document.getElementById('result').innerHTML='<span style=\"color:#92400e\">Payment popup closed — the order was created fine; complete a payment to fully confirm.</span>';}}"
            " });"
            " rzp.on('payment.failed',function(r){document.getElementById('result').innerHTML='<span style=\"color:#b91c1c\">❌ Payment failed: '+(r.error&&r.error.description||'')+'</span>';});"
            " rzp.open();"
            "};"
            "</script>")
    html = (html.replace('__MODE__', mode).replace('__KEYID__', key_id)
                .replace('__OID__', order['id']).replace('__PAISE__', str(paise))
                .replace('__AMT__', str(amount)))
    return _pg(html)


def admin_pg_pay_test_verify():
    """POST /admin/pg/pay-test/verify {order_id, payment_id, signature} → HMAC check only."""
    if not _pay_test_admin():
        return jsonify({'ok': False, 'error': 'forbidden'}), 403
    key_id, key_secret = _razorpay_creds()
    if not key_secret:
        return jsonify({'ok': False, 'error': 'payments_not_configured'}), 503
    data = request.get_json(silent=True) or {}
    oid = (data.get('order_id') or '').strip()
    pid = (data.get('payment_id') or '').strip()
    sig = (data.get('signature') or '').strip()
    if not (oid and pid and sig):
        return jsonify({'ok': False, 'error': 'missing_fields'}), 400
    import hmac as _hmac, hashlib as _hl
    expected = _hmac.new(key_secret.encode(), f"{oid}|{pid}".encode(), _hl.sha256).hexdigest()
    ok = _hmac.compare_digest(expected, sig)
    return jsonify({'ok': ok, 'payment_id': pid, 'error': ('' if ok else 'signature_mismatch')})


def admin_pg_predictor_diag():
    """GET /admin/pg/diag/predictor — admin-only. Why does the predictor return few rows?
    Shows the degree_group / authority_type distribution + what the mdms/allindia filters
    actually match, and the raw authority/degree/category values. Read-only. (2026-09-24)"""
    if not _pay_test_admin():
        return jsonify({'ok': False, 'error': 'forbidden'}), 403
    conn = get_db()
    try:
        base = "FROM pg_cutoffs WHERE COALESCE(is_reference,0)=0"
        def one(sql):
            return conn.execute(sql).fetchone()['c']
        def dist(col, n=20):
            return [dict(r) for r in conn.execute(
                f"SELECT COALESCE(NULLIF(TRIM({col}),''),'(empty)') AS v, COUNT(*) AS c "
                f"{base} GROUP BY 1 ORDER BY 2 DESC LIMIT {n}").fetchall()]
        # These clauses carry literal % (LIKE 'MCC%'); with no ? params the db shim
        # doesn't escape them, so double them for this param-less diagnostic.
        dg_sql = _degree_group_sql('mdms').replace('%', '%%')
        at_sql = _authority_type_sql('allindia').replace('%', '%%')
        out = {
            'ok': True,
            'year': (conn.execute("SELECT MAX(year) AS c FROM pg_cutoffs").fetchone()['c']),
            'total_non_reference': one(f"SELECT COUNT(*) AS c {base}"),
            'by_degree_group': dist('degree_group'),
            'by_authority_type': dist('authority_type'),
            'filter_mdms_matches': one(f"SELECT COUNT(*) AS c {base} AND {dg_sql}"),
            'filter_allindia_matches': one(f"SELECT COUNT(*) AS c {base} AND {at_sql}"),
            'filter_mdms_AND_allindia': one(f"SELECT COUNT(*) AS c {base} AND {dg_sql} AND {at_sql}"),
            'filter_mdms_allindia_OPEN': one(f"SELECT COUNT(*) AS c {base} AND {dg_sql} AND {at_sql} AND LOWER(TRIM(category))='open'"),
            'top_authorities': dist('authority'),
            'top_degrees': dist('degree'),
            'top_categories': dist('category', 15),
        }
        return jsonify(out)
    except Exception as e:
        logging.error("predictor_diag: %s", e)
        return jsonify({'ok': False, 'error': str(e)}), 500
    finally:
        conn.close()


def admin_pg_speed_check():
    """GET /admin/pg/diag/speed — admin-only timings of the public APIs, run server-side
    (cold = first call after deploy, warm = second). (speed audit 2026-10-09)"""
    if not _pay_test_admin():
        return jsonify({'ok': False, 'error': 'forbidden'}), 403
    import time
    from flask import current_app
    client = current_app.test_client()
    conn = get_db()
    try:
        m = conn.execute("SELECT id FROM pg_mentors WHERE is_published AND is_active AND photo_url LIKE ? "
                         "ORDER BY id LIMIT 1", ('pg_mentors/%',)).fetchone()
        crs = conn.execute("SELECT course FROM pg_cutoffs WHERE COALESCE(is_reference,0)=0 "
                           "GROUP BY course ORDER BY COUNT(*) DESC LIMIT 1").fetchone()
    finally:
        conn.close()
    calls = [('courses q=radio', '/api/pg/predictor/courses', {'q': 'radio', 'degree_group': 'mdms'}),
             ('courses q=gen med', '/api/pg/predictor/courses', {'q': 'gen med', 'degree_group': 'mdms'}),
             ('summary authority=MCC', '/api/pg/cutoff-explorer/summary', {'authority': 'MCC'}),
             ('summary course', '/api/pg/cutoff-explorer/summary', {'course': crs['course'] if crs else ''}),
             ('news deadlines', '/api/pg/news/deadlines', {'states': 'Karnataka', 'days': 60}),
             ('counselling status mcc', '/api/pg/counselling-status', {'authority': 'mcc'})]
    if m:
        calls.append(('mentor photo w=200', f"/api/pg/mentors/{m['id']}/photo", {'w': 200}))
    out = []
    for label, path, qs in calls:
        row = {'call': label}
        for run in ('cold', 'warm'):
            t = time.time()
            r = client.get(path, query_string=qs, environ_overrides={'pg.internal_check': True},
                           headers={'Accept-Encoding': 'gzip'})
            row[run + '_ms'] = round((time.time() - t) * 1000)
            row['status'] = r.status_code
            row['bytes'] = len(r.data)
            row['encoding'] = r.headers.get('Content-Encoding', '')
            row['cache'] = r.headers.get('Cache-Control', '')
        if request.args.get('show') and label.startswith(request.args.get('show')):
            import gzip as _gz
            body = r.data
            try: body = _gz.decompress(body)
            except Exception: pass
            row['body'] = json.loads(body.decode())
        out.append(row)
    return jsonify({'ok': True, 'timings': out})


def admin_pg_branch_check():
    """GET /admin/pg/diag/branch-check — admin-only, READ-ONLY cross-check (founder 2026-10-08):
    1. Clinical + Non-clinical results add up to the unfiltered result (predictor + explorer),
       and every row a branch returns carries that branch's group.
    2. No DNB reaches doctors (predictor dnb / explorer dnb / stipend dnb all empty).
    3. How many saved choice-list seats now show a different (corrected) fee."""
    if not _pay_test_admin():
        return jsonify({'ok': False, 'error': 'forbidden'}), 403
    from flask import current_app
    from pg_admin.data import specialty_groups as _SG
    client = current_app.test_client()
    errors = []

    def call(path, **qs):
        r = client.get(path, query_string=qs, environ_overrides={'pg.internal_check': True})
        if r.status_code != 200:
            errors.append(f"{path} {qs} → HTTP {r.status_code}")
        return r.get_json(silent=True) or {}

    out = {'ok': True, 'predictor': [], 'explorer': [], 'dnb': {}, 'choice_fees': {}, 'errors': errors}
    want = {'clinical': {'clinical'}, 'non_clinical': set(_SG.BRANCH_PARAMS['non_clinical'])}
    for scope in ({}, {'authority': 'MCC'}, {'authority_type': 'state'}):
        at = ' '.join(f"{k}={v}" for k, v in scope.items()) or '(all)'
        for rank in (10000, 50000, 150000):
            base = dict(rank=rank, degree_group='mdms', limit=2000, **scope)
            a = call('/api/pg/predictor', **base)
            c = call('/api/pg/predictor', branch='clinical', **base)
            n = call('/api/pg/predictor', branch='non_clinical', **base)
            unclassified = sum(1 for x in a.get('results', []) if not x.get('speciality_group'))
            wrong = (sum(1 for x in c.get('results', []) if x.get('speciality_group') not in want['clinical'])
                     + sum(1 for x in n.get('results', []) if x.get('speciality_group') not in want['non_clinical']))
            out['predictor'].append({
                'scope': at, 'rank': rank, 'all': a.get('total'), 'clinical': c.get('total'),
                'non_clinical': n.get('total'), 'unclassified_in_page': unclassified,
                'wrong_group_rows': wrong,
                'adds_up': (a.get('total') or 0) == (c.get('total') or 0) + (n.get('total') or 0),
                'dnb_rows': sum(1 for x in a.get('results', [])
                                if 'DNB' in (x.get('degree') or '').upper()
                                or 'NBEMS' in (x.get('course') or '').upper())})
    for auth in ('', 'MCC'):
        a = call('/api/pg/cutoff-explorer', authority=auth)
        c = call('/api/pg/cutoff-explorer', authority=auth, branch='clinical')
        n = call('/api/pg/cutoff-explorer', authority=auth, branch='non_clinical')
        out['explorer'].append({'authority': auth or '(all)', 'all': a.get('total'),
                                'clinical': c.get('total'), 'non_clinical': n.get('total'),
                                'adds_up': (a.get('total') or 0) == (c.get('total') or 0) + (n.get('total') or 0)})
    out['dnb'] = {
        'predictor_dnb_total': call('/api/pg/predictor', rank=100000, degree_group='dnb').get('total'),
        'explorer_dnb_total': call('/api/pg/cutoff-explorer', degree_group='dnb').get('total'),
        'stipend_dnb_total': call('/api/pg/stipend', family='dnb').get('total'),
        'fees_dnb_total': call('/api/pg/fees', family='dnb').get('total'),
    }
    conn = get_db()
    try:
        from pg_admin.routes.api_choice import live_fees
        items = [dict(r) for r in conn.execute(
            "SELECT i.id, i.set_id, i.institute, i.course, i.quota, i.category, i.fee, s.user_id "
            "FROM pg_choice_items i JOIN pg_choice_sets s ON s.id = i.set_id").fetchall()]
        stored = {it['id']: (float(it['fee']) if it['fee'] is not None else None) for it in items}
        live_fees(conn, items)
        changed = [it for it in items if it.get('fee') != stored[it['id']]]
        out['choice_fees'] = {'saved_seats': len(items), 'fee_now_different': len(changed),
                              'lists_affected': len({it['set_id'] for it in changed}),
                              'doctors_affected': len({it['user_id'] for it in changed})}
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        out['choice_fees'] = {'error': str(e)}
    finally:
        conn.close()
    return jsonify(out)


def api_pg_bookings():
    """GET  /api/pg/bookings  → the logged-in doctor's session requests.
       POST /api/pg/bookings {mentor_id, session_mode, reason} → record INTEREST
            in a paid session (no time — the team schedules it after calling).
    Auth: X-PG-Key + the doctor's Bearer token. (founder 2026-09-11)"""
    if not _authorized():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    conn = get_db()
    try:
        token = _bearer_token()
        user = _pg_user_by_token(conn, token) if token else None
        if not user:
            return jsonify({'ok': False, 'error': 'not_logged_in'}), 401

        if request.method == 'POST':
            body = request.get_json(silent=True) or {}
            try:
                mentor_id = int(body.get('mentor_id'))
            except (TypeError, ValueError):
                return jsonify({'ok': False, 'error': 'bad_mentor'}), 400
            mode = (body.get('session_mode') or 'video').strip()[:20]
            reason = (body.get('reason') or '').strip()[:2000]
            medical_status = (body.get('medical_status') or '').strip()[:60]
            m = conn.execute("SELECT id, name, specialization, counselling_fee, pricing_currency "
                             "FROM pg_mentors WHERE id = ?", (mentor_id,)).fetchone()
            if not m:
                return jsonify({'ok': False, 'error': 'mentor_not_found'}), 404
            currency = (m['pricing_currency'] or '')  # snapshot the mentor's fee currency (e.g. GBP)
            row = conn.execute('''INSERT INTO pg_bookings
                (mentor_id, mentor_name, mentor_specialization, user_id, user_name, user_mobile,
                 user_email, session_mode, reason, fee, currency, medical_status, status, payment_status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 'pending') RETURNING id''',
                (m['id'], m['name'] or '', m['specialization'] or '', user['id'],
                 user.get('name') or '', user.get('mobile') or '', user.get('email') or '',
                 mode, reason, m['counselling_fee'], currency, medical_status)).fetchone()
            bid = row['id']
            bnum = f"GCPG-{bid:06d}"
            conn.execute("UPDATE pg_bookings SET booking_number = ? WHERE id = ?", (bnum, bid))
            conn.commit()
            return jsonify({'ok': True, 'booking_number': bnum, 'status': 'pending',
                            'id': bid, 'mentor_name': m['name']})

        rows = conn.execute("SELECT * FROM pg_bookings WHERE user_id = ? ORDER BY id DESC",
                            (user['id'],)).fetchall()
        out = []
        for r in rows:
            # 'contacted' is internal (team is coordinating) — the doctor still sees "awaiting".
            st = 'pending' if r['status'] in ('pending', 'contacted') else r['status']
            out.append({
                'id': r['id'], 'booking_number': r['booking_number'] or '',
                'mentor_id': r['mentor_id'], 'mentor_name': r['mentor_name'] or '',
                'mentor_specialization': r['mentor_specialization'] or '',
                'appointment_date': r['scheduled_date'] or '',
                'appointment_time': r['scheduled_time'] or '',
                'session_mode': r['session_mode'] or 'video', 'reason': r['reason'] or '',
                'status': st, 'fee': float(r['fee']) if r['fee'] is not None else None,
                'currency': (r['currency'] or '') if 'currency' in r.keys() else '',
                'medical_status': (r['medical_status'] or '') if 'medical_status' in r.keys() else '',
                'payment_status': r['payment_status'] or 'pending',
                'meeting_link': r['meeting_link'] or '',
                'created_at': str(r['created_at'])[:10] if r['created_at'] else '',
            })
        return jsonify({'ok': True, 'bookings': out})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error(f"api_pg_bookings: {e}")
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        try: conn.close()
        except Exception: pass
