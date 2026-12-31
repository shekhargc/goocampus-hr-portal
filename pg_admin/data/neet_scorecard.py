"""NEET-PG rank / score / scorecard rule on goocampus.in (founder 2026-12-04).

STRICT doctors — mandatory in the dashboard profile pop-up: name, home state, rank, score:
  • new sign-ups (account created after the rule was switched ON), and
  • existing doctors who had NO rank and NO score when the rule first saw them (stamped pg_users.score_gate_at,
    so the rule stays with them after they fill it).
SCORECARD — NEVER mandatory (founder 2026-12-04). Every not-qualified doctor (new or existing) is ASKED ONCE, optionally;
uploading or "Later" answers it for good (neet_scorecard_ask_at). Qualified doctors are never asked.

The rule is behind a switch (pg_kv 'scorecard_gate_on_at' = ISO time it was switched on; empty = OFF) so it can be
turned on only after goocampus.in can show the upload. While OFF nothing changes for anyone.
Files go to R2 (never local disk); a re-upload keeps the old file (old key logged in Profile history).
"""
import hashlib
import logging
import re
import uuid
from datetime import datetime

KV_KEY = 'scorecard_gate_on_at'
MESSAGE = 'Please upload your NEET-PG scorecard so we can keep you updated on counselling developments.'
MAX_BYTES = 10 * 1024 * 1024
_ALLOWED = {'application/pdf': 'pdf', 'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp'}
_READY = {'done': False}
_cache = {'at': 0.0, 'val': None}


def ensure_cols(conn):
    """pg_users columns + pg_kv — once per process."""
    if _READY['done']:
        return
    try:
        conn.execute("SET LOCAL lock_timeout = '3s'")
        for col, ddl in (('neet_scorecard_key', "TEXT DEFAULT ''"), ('neet_scorecard_name', "TEXT DEFAULT ''"),
                         ('neet_scorecard_type', "TEXT DEFAULT ''"), ('neet_scorecard_size', 'INTEGER'),
                         ('neet_scorecard_sha', "TEXT DEFAULT ''"), ('neet_scorecard_at', 'TIMESTAMP'),
                         ('score_gate_at', 'TIMESTAMP'),
                         # the ONE optional ask (founder 2026-12-04: never mandatory): answered = uploaded or 'later'
                         ('neet_scorecard_ask_at', 'TIMESTAMP'), ('neet_scorecard_ask_action', "TEXT DEFAULT ''")):
            conn.execute(f"ALTER TABLE pg_users ADD COLUMN IF NOT EXISTS {col} {ddl}")
        conn.execute("CREATE TABLE IF NOT EXISTS pg_kv (key TEXT PRIMARY KEY, value TEXT DEFAULT '', "
                     "updated_by TEXT DEFAULT '', updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
        conn.commit()
        _READY['done'] = True
    except Exception as e:
        logging.warning("neet_scorecard.ensure_cols: %s", e)
        conn.rollback()


# ── the switch ──
def on_since(conn):
    """datetime (UTC) the rule was switched on, or None when OFF. Cached 60 s."""
    import time
    if time.time() - _cache['at'] < 60:
        return _cache['val']
    val = None
    try:
        r = conn.execute("SELECT value FROM pg_kv WHERE key = ?", (KV_KEY,)).fetchone()
        if r and (r['value'] or '').strip():
            val = datetime.strptime(r['value'].strip()[:19], '%Y-%m-%dT%H:%M:%S')
    except Exception as e:
        logging.warning("neet_scorecard.on_since: %s", e)
        try: conn.rollback()
        except Exception: pass
    _cache.update(at=time.time(), val=val)
    return val


def set_switch(conn, on, by):
    val = datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%S') if on else ''
    conn.execute("INSERT INTO pg_kv (key, value, updated_by, updated_at) VALUES (?, ?, ?, CURRENT_TIMESTAMP) "
                 "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_by = EXCLUDED.updated_by, "
                 "updated_at = CURRENT_TIMESTAMP", (KV_KEY, val, (by or '')[:120]))
    conn.commit()
    _cache.update(at=0.0, val=None)


# ── per doctor ──
def _num(v):
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _has_score(v):
    """A NEET-PG score is GIVEN once entered — 0 and negative scores are real (negative marking)."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return False
    try:
        int(v)
        return True
    except (TypeError, ValueError):
        return False


def _naive(t):
    if isinstance(t, str):
        try:
            t = datetime.strptime(t[:19].replace('T', ' '), '%Y-%m-%d %H:%M:%S')
        except Exception:
            return None
    return t.replace(tzinfo=None) if getattr(t, 'tzinfo', None) else t


def is_strict(conn, row, stamp=True):
    """Everything mandatory for this doctor? Stamps score_gate_at the first time an existing doctor with no rank and
    no score is seen while the rule is ON."""
    since = on_since(conn)
    if not since:
        return False
    row = row or {}
    if row.get('score_gate_at'):
        return True
    created = _naive(row.get('created_at'))
    if created and created >= since:
        return True
    if _num(row.get('neet_pg_rank')) <= 0 and not _has_score(row.get('neet_pg_score')):
        if stamp and row.get('id'):
            try:
                conn.execute("UPDATE pg_users SET score_gate_at = CURRENT_TIMESTAMP WHERE id = ? AND score_gate_at IS NULL",
                             (row['id'],))
                conn.commit()
            except Exception as e:
                logging.warning("neet_scorecard stamp: %s", e)
                conn.rollback()
        return True
    return False


def not_qualified(conn, row):
    """True when the doctor's own score / rank says not qualified (no score and no rank → False: unknown)."""
    from pg_admin import neet_qualify as nq
    if _has_score(row.get('neet_pg_score')) and int(row.get('neet_pg_score')) <= 0:
        return True                       # 0 / negative score — below 262 by definition
    st = nq.status(_num(row.get('neet_pg_score')), _num(row.get('neet_pg_rank')), nq.cutoff_rank(conn),
                   nq.revised_cutoff_rank(conn))
    return st in ('no', 'no_rank')


def state(conn, row, gate_applies=True):
    """What the dashboard must do about rank / score / scorecard for this doctor.
    {on, strict, score_required, scorecard: {required, ask, offered, uploaded, uploaded_at, file_name, message}}
    The scorecard is NEVER mandatory (founder 2026-12-04, "don't block people off the dashboard"): required is always
    False; `ask` = the one-time optional ask is due (not qualified, not uploaded, not yet answered — upload or Later);
    `offered` = not qualified and not uploaded (quiet Edit Profile box only)."""
    row = row or {}
    uploaded = bool((row.get('neet_scorecard_key') or '').strip())
    up_at = row.get('neet_scorecard_at')
    out = {'on': False, 'strict': False, 'score_required': False,
           'scorecard': {'required': False, 'ask': False, 'offered': False, 'uploaded': uploaded,
                         'uploaded_at': (up_at.isoformat() + 'Z') if hasattr(up_at, 'isoformat') else None,
                         'file_name': row.get('neet_scorecard_name') or '', 'message': MESSAGE}}
    try:
        if not on_since(conn):
            return out
        out['on'] = True
        strict = bool(gate_applies) and is_strict(conn, row)
        out['strict'] = strict
        out['score_required'] = strict
        nq_ = not_qualified(conn, row)
        if nq_ and not uploaded and not int(row.get('is_team_member') or 0) and not int(row.get('desk_access') or 0):
            out['scorecard']['offered'] = True
            out['scorecard']['ask'] = not row.get('neet_scorecard_ask_at')
    except Exception as e:
        logging.warning("neet_scorecard.state: %s", e)
        try: conn.rollback()
        except Exception: pass
    return out


def blocks(st, row):
    """Extra keys this rule still needs before the mandatory pop-up is complete ([] = nothing)."""
    need = []
    if st.get('score_required'):
        if _num((row or {}).get('neet_pg_rank')) <= 0:
            need.append('neet_pg_rank')
        if not _has_score((row or {}).get('neet_pg_score')):
            need.append('neet_pg_score')
    return need                       # the scorecard never blocks (founder 2026-12-04)


def record_later(conn, user_id):
    """The doctor skipped the one-time optional ask — never asked again."""
    conn.execute("UPDATE pg_users SET neet_scorecard_ask_at = CURRENT_TIMESTAMP, neet_scorecard_ask_action = 'later' "
                 "WHERE id = ? AND neet_scorecard_ask_at IS NULL", (user_id,))
    conn.commit()


def sniff(b):
    if b[:5] == b'%PDF-':
        return 'application/pdf'
    if b[:3] == b'\xff\xd8\xff':
        return 'image/jpeg'
    if b[:8] == b'\x89PNG\r\n\x1a\n':
        return 'image/png'
    if b[:4] == b'RIFF' and b[8:12] == b'WEBP':
        return 'image/webp'
    return None


def save_upload(conn, row, data, filename, by='doctor', source='goocampus.in'):
    """Store a scorecard in R2 + on pg_users. Returns (ok, error). The previous file is kept (never deleted)."""
    if not data:
        return False, 'no_file'
    if len(data) > MAX_BYTES:
        return False, 'too_big'
    ctype = sniff(data)
    if not ctype:
        return False, 'bad_file_type'
    from core import storage
    if not storage.is_configured():
        return False, 'storage_unavailable'
    key = f"neet-scorecards/{row['id']}/{uuid.uuid4().hex}.{_ALLOWED[ctype]}"
    if not storage.upload_bytes(key, data, ctype):
        return False, 'upload_failed'
    name = re.sub(r'[^\w.\- ()]+', '_', filename or f'scorecard.{_ALLOWED[ctype]}')[:150]
    conn.execute("UPDATE pg_users SET neet_scorecard_key = ?, neet_scorecard_name = ?, neet_scorecard_type = ?, "
                 "neet_scorecard_size = ?, neet_scorecard_sha = ?, neet_scorecard_at = CURRENT_TIMESTAMP, "
                 "neet_scorecard_ask_at = COALESCE(neet_scorecard_ask_at, CURRENT_TIMESTAMP), "
                 "neet_scorecard_ask_action = CASE WHEN neet_scorecard_ask_at IS NULL THEN 'uploaded' "
                 "ELSE neet_scorecard_ask_action END WHERE id = ?",
                 (key, name, ctype, len(data), hashlib.sha256(data).hexdigest(), row['id']))
    try:
        from pg_admin.data import profile_history as _PH
        _PH.log_changes(conn, row['id'], {'neet_scorecard_key': row.get('neet_scorecard_key') or ''},
                        {'neet_scorecard_key': key}, by, source)
    except Exception as e:
        logging.warning("scorecard history: %s", e)
    conn.commit()
    return True, ''
