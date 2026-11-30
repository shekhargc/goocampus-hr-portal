"""News Inbox ingest — the founder's Mac pushes counselling notices + AI drafts here
(founder 2026-10-08). The Mac fetches (Indian IP; the sites block our server) and a Claude
Code scheduled task drafts each new notice; the portal only stores + shows them for review.

Auth: header X-News-Key must equal env NEWS_INGEST_KEY (separate from PG_API_KEY).
  GET  /api/pg/news-inbox/known?source=<code>  → item_keys already held (dedupe on the Mac)
  POST /api/pg/news-inbox/ingest               → one notice (+ optional draft + PDF)
"""
import os
import hmac
import json
import base64
import logging
from datetime import date
from flask import request, jsonify
from db import get_db
from pg_admin import news_scraper as NS

CATEGORIES = ('registration', 'verification', 'bulletin', 'choice_filling', 'seat_allotment', 'fee_payment', 'reporting',
              'notification', 'other')
DATE_FIELDS = ('registration_start', 'registration_end', 'verification_start', 'verification_end',
               'choice_filling_start', 'choice_filling_end', 'payment_last_date', 'reporting_last_date',
               'result_date')
MAX_PDF = 25 * 1024 * 1024


def _ok():
    want = (os.environ.get('NEWS_INGEST_KEY') or '').strip()
    got = (request.headers.get('X-News-Key') or '').strip()
    return bool(want) and hmac.compare_digest(want, got)


def _d(v):
    """'YYYY-MM-DD' → date, else None."""
    try:
        y, m, d = str(v or '').strip()[:10].split('-')
        return date(int(y), int(m), int(d))
    except Exception:
        return None


def _clean_draft(dr):
    """Whitelist + trim the AI draft so nothing odd is stored. Returns dict or None."""
    if not isinstance(dr, dict):
        return None
    out = {
        'headline': str(dr.get('headline') or '').strip()[:160],
        'summary': str(dr.get('summary') or '').strip()[:300],
        'article': str(dr.get('article') or '').strip()[:6000],
        'category': (dr.get('category') if dr.get('category') in CATEGORIES else 'other'),
        'applies_to': str(dr.get('applies_to') or '').strip()[:300],
        'action': str(dr.get('action') or '').strip()[:300],
        'dates': {},
    }
    for k in DATE_FIELDS:
        v = (dr.get('dates') or {}).get(k)
        if isinstance(v, dict) and _d(v.get('date')):
            from pg_admin.data.calendar import norm_round
            out['dates'][k] = {'date': _d(v.get('date')).isoformat(),
                               'time': str(v.get('time') or '').strip()[:40],
                               'round': norm_round(v.get('round')) or None,
                               'quote': str(v.get('quote') or '').strip()[:400]}
    sch = dr.get('schedule')
    if isinstance(sch, dict) and isinstance(sch.get('rows'), list):
        cols = [str(c).strip()[:60] for c in (sch.get('columns') or [])][:8]
        rows = [[str(c).strip()[:160] for c in r][:8] for r in sch['rows'] if isinstance(r, list)][:40]
        if rows:
            out['schedule'] = {'title': str(sch.get('title') or '').strip()[:120], 'columns': cols, 'rows': rows}
    from pg_admin.data.calendar import clean_events
    ev = clean_events(dr.get('events'))
    if ev:
        out['events'] = ev
    # which Documents bucket the PDF belongs in + whether it is news at all (2026-10-13)
    doc = dr.get('document')
    if isinstance(doc, dict):
        from pg_admin.authorities import valid_category
        cat = str(doc.get('category') or '').strip()
        out['document'] = {'category': cat if valid_category(cat) else 'none',
                           'title': str(doc.get('title') or '').strip()[:300],
                           'news': doc.get('news') is not False}
    # documents required for registration, read out of a bulletin / prospectus / checklist (2026-10-13)
    regs = []
    for g in (dr.get('registration_documents') or [])[:4]:
        if isinstance(g, dict):
            its = [str(x).strip()[:300] for x in (g.get('items') or []) if str(x).strip()][:60]
            if its:
                regs.append({'title': str(g.get('title') or '').strip()[:200], 'items': its})
    if regs:
        out['registration_documents'] = regs
    # the date printed ON the notice — used when the website lists it without a date (2026-10-17)
    iss = dr.get('issued_on')
    if isinstance(iss, dict) and _d(iss.get('date')):
        out['issued_on'] = {'date': _d(iss.get('date')).isoformat(), 'quote': str(iss.get('quote') or '').strip()[:300]}
    # notes meant for the team never stay in doctor-facing text (founder 2026-10-22: a Kerala summary
    # read "Reviewer: check the time…") — kept separately, shown in the Inbox, never published
    import re as _re
    notes = [str(dr.get('review_note') or '').strip()]
    for k in ('summary', 'article', 'action'):
        found = _re.findall(r'(?:^|(?<=[.!?\n]))\s*((?:Note to |Note for )?(?:the )?reviewer\b[^.!?\n]*[.!?]?)', out[k], _re.I)
        for f in found:
            notes.append(f.strip())
            out[k] = out[k].replace(f, '').replace('  ', ' ').strip()
    note = ' '.join(n for n in notes if n)[:600]
    if note:
        out['review_note'] = note
    if not out['headline'] and not out['article']:
        return None
    return out


HOLD_BY = 'AI (waiting for PDF)'


def api_news_inbox_review():
    """GET /api/pg/news-inbox/review (X-News-Key) — READ-ONLY: every notice in New / Documents-only
    with its link, kind, whether we hold the PDF and the AI headline, for an inbox audit. (2026-10-17)"""
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    conn = get_db()
    try:
        NS.ensure_news_inbox_tables(conn)
        from pg_admin.data.big_files import ensure_cols as _bf_cols
        _bf_cols(conn)
        out = []
        for r in conn.execute("SELECT id, source_code, status, title, url, kind, notice_date, draft_json, "
                              "(pdf_data IS NOT NULL OR COALESCE(pdf_r2_key,'') <> '' OR pdf_doc_id IS NOT NULL) AS has_pdf "
                              "FROM pg_news_inbox WHERE status IN ('new','document') ORDER BY source_code, id").fetchall():
            try: d = json.loads(r['draft_json'] or '{}') or {}
            except Exception: d = {}
            out.append({'id': r['id'], 'source_code': r['source_code'], 'status': r['status'], 'title': r['title'],
                        'url': r['url'], 'kind': r['kind'], 'has_pdf': bool(r['has_pdf']),
                        'date': str(r['notice_date'] or ''), 'headline': d.get('headline') or '',
                        'summary': d.get('summary') or ''})
        return jsonify({'ok': True, 'count': len(out), 'items': out})
    finally:
        conn.close()


def api_news_inbox_hold():
    """POST /api/pg/news-inbox/hold {ids:[...], note} (X-News-Key) — move New notices whose PDF link has
    no file yet out of New (Dismissed, by 'AI (waiting for PDF)'). They stay watched: the day the
    PDF appears it is archived and the notice returns to New by itself. Only touches New notices
    that have no PDF; never a posted one. (founder 2026-10-17)"""
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    b = request.get_json(silent=True) or {}
    ids = [int(x) for x in (b.get('ids') or []) if str(x).isdigit()][:300]
    note = str(b.get('note') or 'The authority link has no file yet — held until the PDF is online.').strip()[:300]
    if not ids:
        return jsonify({'ok': False, 'error': 'no ids'}), 400
    conn = get_db()
    try:
        from pg_admin.data.big_files import ensure_cols as _bf_cols
        _bf_cols(conn)
        n = 0
        for i in ids:
            cur = conn.execute("UPDATE pg_news_inbox SET status = 'dismissed', reviewed_by = ?, "
                               "reviewed_at = CURRENT_TIMESTAMP, history_note = ? WHERE id = ? AND status = 'new' "
                               "AND kind = 'pdf' AND pdf_data IS NULL AND COALESCE(pdf_r2_key,'') = '' RETURNING id",
                               (HOLD_BY, note, i)).fetchone()
            n += 1 if cur else 0
        conn.commit()
        return jsonify({'ok': True, 'held': n})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("news hold: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def _attach_to_news(conn, news_id, pdf, r2_key, pdf_name, inbox_id=None):
    """A notice was posted before its PDF was online; the PDF has now arrived → attach it to the
    posted news too (only when that news has no PDF yet — a hand-attached file is never replaced).
    The PDF is also filed into the authority's Documents by the usual auto-filing. (2026-10-17)"""
    try:
        from pg_admin.routes.api_news import ensure_news_seo_cols
        ensure_news_seo_cols(conn)
        doc_id = None
        if inbox_id:                     # filed in Documents → the news links that one file (no copy, 2026-10-22)
            from pg_admin.data.auto_docs import doc_for_inbox
            doc_id = doc_for_inbox(conn, inbox_id)
        if doc_id:
            conn.execute("ALTER TABLE pg_news ADD COLUMN IF NOT EXISTS authority_doc_id INTEGER")
            conn.execute("UPDATE pg_news SET authority_doc_id = ?, pdf_name = ?, updated_at = CURRENT_TIMESTAMP "
                         "WHERE id = ? AND pdf_data IS NULL AND COALESCE(pdf_r2_key,'') = '' AND authority_doc_id IS NULL",
                         (doc_id, pdf_name or 'notice.pdf', news_id))
        elif pdf:
            conn.execute("UPDATE pg_news SET pdf_data = ?, pdf_name = ?, pdf_content_type = 'application/pdf', "
                         "updated_at = CURRENT_TIMESTAMP WHERE id = ? AND pdf_data IS NULL "
                         "AND COALESCE(pdf_r2_key,'') = ''", (pdf, pdf_name or 'notice.pdf', news_id))
        elif r2_key:
            conn.execute("UPDATE pg_news SET pdf_r2_key = ?, pdf_name = ?, pdf_content_type = 'application/pdf', "
                         "updated_at = CURRENT_TIMESTAMP WHERE id = ? AND pdf_data IS NULL "
                         "AND COALESCE(pdf_r2_key,'') = ''", (r2_key, pdf_name or 'notice.pdf', news_id))
        conn.commit()
    except Exception as e:
        logging.warning("attach late pdf to news %s: %s", news_id, e)
        try: conn.rollback()
        except Exception: pass


def _issued(draft):
    """The notice's own printed date from a cleaned draft (or None) — only a plausible one."""
    v = _d(((draft or {}).get('issued_on') or {}).get('date'))
    if v and date(2024, 1, 1) <= v <= date.today():
        return v
    return None


def _auto_calendar(conn, inbox_id):
    """The AI's schedule goes straight into the Counselling Calendar (no posting needed)."""
    try:
        from pg_admin.data.calendar import sync_from_inbox
        n = sync_from_inbox(conn, inbox_id)
        conn.commit()
        logging.info("calendar auto-fill: inbox %s → %d rows", inbox_id, n)
    except Exception as e:
        logging.warning("calendar auto-fill %s: %s", inbox_id, e)
        try: conn.rollback()
        except Exception: pass


def api_news_inbox_known():
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    code = (request.args.get('source') or '').strip()
    conn = get_db()
    try:
        NS.ensure_news_inbox_tables(conn)
        from pg_admin.data.big_files import ensure_cols as _bf_cols
        _bf_cols(conn)
        from pg_admin.data.archive import ensure_cols as _ar_cols
        _ar_cols(conn)
        from pg_admin.ai_redraft import ensure_cols as _ai_cols, _schedule
        _ai_cols(conn)
        rows = conn.execute("SELECT i.id, item_key, url, title, kind, notice_date, status, (draft_json IS NOT NULL) AS drafted, "
                            "COALESCE(redraft_requested, FALSE) AS redraft, COALESCE(redraft_note,'') AS redraft_note, "
                            "(pdf_data IS NOT NULL OR COALESCE(pdf_r2_key,'') <> '' OR pdf_doc_id IS NOT NULL) AS has_pdf, "
                            "EXISTS (SELECT 1 FROM pg_authority_docs d WHERE d.auto_inbox_id = i.id AND "
                            "d.auto_kind = 'snapshot') AS has_snap FROM pg_news_inbox i "
                            "WHERE source_code = ?", (code,)).fetchall()
        return jsonify({'ok': True, 'source': code, 'known': [r['item_key'] for r in rows],
                        'drafted': [r['item_key'] for r in rows if r['drafted']],
                        # notices the founder asked to re-draft ("↻ Re-draft with AI") — and New
                        # notices that never got a draft (a run cut short), 2026-10-17
                        'redraft': [{'item_key': r['item_key'], 'url': r['url'], 'title': r['title'],
                                     'kind': r['kind'], 'inbox_id': r['id'], 'has_stored_pdf': bool(r['has_pdf']),
                                     'note': r['redraft_note'] if r['redraft'] else '',
                                     'notice_date': r['notice_date'].isoformat() if r['notice_date'] else None}
                                    for r in rows if r['redraft'] or (r['status'] == 'new' and not r['drafted'])],
                        # the authority's calendar steps — a re-draft reuses the same round/event/label (2026-10-22)
                        'schedule': _schedule(conn, (NS.SOURCES.get(code) or {}).get('authority_code') or ''),
                        # PDF notices we still don't hold a copy of (link not online yet, too big before,
                        # download failed) — the Mac retries every run and sends the file when it
                        # appears; every authority PDF must be archived (founder 2026-10-17)
                        'need_pdf': [{'item_key': r['item_key'], 'url': r['url'], 'title': r['title']}
                                     for r in rows if r['kind'] == 'pdf' and r['status'] != 'seen'
                                     and not r['has_pdf'] and r['url']],
                        # web-page notices (no PDF of their own) not yet saved as a PDF snapshot —
                        # the Mac prints the page and sends it (archive-only, founder 2026-10-22)
                        'need_snapshot': [{'item_key': r['item_key'], 'url': r['url'], 'title': r['title']}
                                          for r in rows if r['kind'] == 'link' and r['status'] != 'seen'
                                          and not r['has_pdf'] and not r['has_snap'] and r['url']]})
    finally:
        conn.close()


def api_news_inbox_ingest():
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    b = request.get_json(silent=True) or {}
    code = (b.get('source_code') or '').strip()
    key = (b.get('item_key') or '').strip()
    if code not in NS.SOURCES or not key:
        return jsonify({'ok': False, 'error': 'unknown source or missing item_key'}), 400
    src = NS.SOURCES[code]
    title = str(b.get('title') or '').strip()[:500]
    url = str(b.get('url') or '').strip()[:1000]
    kind = 'pdf' if b.get('kind') == 'pdf' else 'link'
    nd = _d(b.get('notice_date'))
    status = 'seen' if b.get('status') == 'seen' else 'new'      # 'seen' = baseline, never drafted
    draft = _clean_draft(b.get('draft'))
    pdf = None
    if b.get('pdf_b64'):
        try:
            pdf = base64.b64decode(b['pdf_b64'])
            if len(pdf) > MAX_PDF or not pdf.startswith(b'%PDF'):
                pdf = None
        except Exception:
            pdf = None
    pdf_name = str(b.get('pdf_name') or '').strip()[:200]
    # a big PDF the Mac already uploaded to R2 (see api_news_inbox_upload_url) — 2026-10-17
    r2_key = str(b.get('pdf_r2_key') or '').strip()[:400]
    r2_sha = str(b.get('pdf_sha256') or '').strip()[:64]
    if r2_key:
        from core import storage
        if not r2_key.startswith('authority-pdfs/') or not storage.object_size(r2_key):
            r2_key = ''                                           # not uploaded / not ours → ignore
    conn = get_db()
    try:
        NS.ensure_news_inbox_tables(conn)
        from pg_admin.data.big_files import ensure_cols as _bf_cols
        _bf_cols(conn)
        from pg_admin.ai_redraft import ensure_cols as _ai_cols
        _ai_cols(conn)
        row = conn.execute("SELECT id, status, draft_json, notice_date, news_id, reviewed_by, COALESCE(redraft_requested, FALSE) AS redraft, "
                           "(pdf_data IS NOT NULL OR COALESCE(pdf_r2_key,'') <> '' OR pdf_doc_id IS NOT NULL) AS has_pdf "
                           "FROM pg_news_inbox WHERE source_code = ? AND item_key = ?", (code, key)).fetchone()
        if row:
            # Known notice — only fill in what's missing (a draft / PDF from a later run), or
            # take the fresh draft the founder asked for (Re-draft with AI).
            sets, vals = [], []
            if draft and (not row['draft_json'] or row['redraft']):
                sets += ["draft_json = ?", "drafted_at = CURRENT_TIMESTAMP", "redraft_requested = FALSE"]
                if row['redraft']:
                    sets += ["redraft_status = 'done'", "redraft_error = ''", "redraft_at = CURRENT_TIMESTAMP"]
                vals.append(json.dumps(draft))
            elif draft and (draft.get('document') or draft.get('events')) and row['draft_json']:
                # a draft from before documents were filed: add ONLY the missing document
                # classification, nothing else in the reviewed draft changes (2026-10-13)
                try:
                    old = json.loads(row['draft_json']) or {}
                except Exception:
                    old = {}
                if isinstance(old, dict) and (not old.get('document') or
                                              (draft.get('registration_documents') and not old.get('registration_documents')) or
                                              (draft.get('events') and not old.get('events'))):
                    if draft.get('document'):
                        old.setdefault('document', draft['document'])
                    if draft.get('events'):
                        old.setdefault('events', draft['events'])
                    if draft.get('registration_documents'):
                        old.setdefault('registration_documents', draft['registration_documents'])
                    sets.append("draft_json = ?"); vals.append(json.dumps(old))
            if pdf and not row['has_pdf']:
                sets += ["pdf_data = COALESCE(pdf_data, ?)", "pdf_name = COALESCE(NULLIF(pdf_name,''), ?)"]
                vals += [pdf, pdf_name]
            elif r2_key and not row['has_pdf']:
                sets += ["pdf_r2_key = ?", "pdf_sha256 = ?", "pdf_size = ?", "pdf_name = COALESCE(NULLIF(pdf_name,''), ?)"]
                vals += [r2_key, r2_sha, int(b.get('pdf_size') or 0), pdf_name]
            if (pdf or r2_key) and not row['has_pdf'] and row['status'] != 'seen' and not draft \
                    and "redraft_requested = TRUE" not in sets:
                # the PDF arrived AFTER the notice was drafted (from its title only) → re-read it:
                # the next run re-drafts from the real PDF before anything is final (founder 2026-10-18)
                sets.append("redraft_requested = TRUE")
            if (pdf or r2_key) and not row['has_pdf'] and row['status'] == 'dismissed' \
                    and (row['reviewed_by'] or '') == HOLD_BY:
                # held because its file wasn't online — the PDF is here now → back to New, re-drafted
                # from the real PDF at the next run (founder 2026-10-17)
                sets = [x for x in sets if x != "redraft_requested = TRUE"]
                sets += ["status = 'new'", "history_note = ?", "redraft_requested = TRUE"]
                vals.append('The PDF is now online on the authority site — brought back to New automatically.')
            if b.get('force_events') and draft and draft.get('events') and row['draft_json'] and not sets:
                # corrected calendar dates for an already-received notice (operator back-check, 2026-10-14):
                # replace ONLY the draft's events; the calendar merge then updates the entries in place
                try:
                    old = json.loads(row['draft_json']) or {}
                except Exception:
                    old = {}
                if isinstance(old, dict):
                    old['events'] = draft['events']
                    sets.append("draft_json = ?"); vals.append(json.dumps(old))
            if b.get('revive') and row['status'] == 'seen' and draft:
                # a notice set aside as "already seen" on a source's first run, brought back on
                # the founder's request (2026-10-13) — it lands in New like any fresh notice
                sets.append("status = 'new'")
                if "draft_json = ?" not in sets:
                    sets += ["draft_json = ?", "drafted_at = CURRENT_TIMESTAMP"]; vals.append(json.dumps(draft))
                row = dict(row); row['status'] = 'new'
            if not row['notice_date'] and row['status'] != 'posted' and _issued(draft):
                # the website listed it without a date → use the date printed on the notice (2026-10-17)
                sets += ["notice_date = ?", "notice_date_source = 'notice'"]; vals.append(_issued(draft))
            if sets:
                conn.execute(f"UPDATE pg_news_inbox SET {', '.join(sets)} WHERE id = ?", vals + [row['id']])
                conn.commit()
                new_file = bool((pdf or r2_key) and not row['has_pdf'])
                if draft and draft.get('events'):
                    _auto_calendar(conn, row['id'])
                if row['status'] != 'seen':
                    from pg_admin.data.auto_docs import file_safely
                    file_safely(conn, row['id'], release=new_file)    # a newly arrived PDF is kept once
                elif new_file:
                    from pg_admin.data.archive import archive_seen
                    archive_seen(conn, row['id'])                    # a 'seen' notice's PDF is kept too (2026-11-08)
                if new_file and row['news_id']:
                    _attach_to_news(conn, row['news_id'], pdf, r2_key, pdf_name, inbox_id=row['id'])
            return jsonify({'ok': True, 'id': row['id'], 'result': 'updated' if sets else 'known'})
        it = {'item_key': key, 'title': title, 'url': url, 'kind': kind, 'notice_date': nd}
        if status == 'new' and NS.is_repeat(conn, code, it):
            status = 'seen'                                       # site re-posted an earlier notice
        nd_src = ''
        if not nd and _issued(draft):
            nd, nd_src = _issued(draft), 'notice'                 # undated on the site → date on the notice
        new_id = conn.execute(
            "INSERT INTO pg_news_inbox (source_code, authority_code, item_key, title, raw_title, url, kind, "
            "notice_date, status, draft_json, drafted_at, pdf_data, pdf_name) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id",
            (code, src['authority_code'], key, title, str(b.get('raw_title') or title)[:800], url, kind, nd,
             status, json.dumps(draft) if draft else None, None, pdf, pdf_name)).fetchone()['id']
        if draft:
            conn.execute("UPDATE pg_news_inbox SET drafted_at = CURRENT_TIMESTAMP WHERE id = ?", (new_id,))
        if nd_src:
            conn.execute("UPDATE pg_news_inbox SET notice_date_source = ? WHERE id = ?", (nd_src, new_id))
        if r2_key and not pdf:
            conn.execute("UPDATE pg_news_inbox SET pdf_r2_key = ?, pdf_sha256 = ?, pdf_size = ? WHERE id = ?",
                         (r2_key, r2_sha, int(b.get('pdf_size') or 0), new_id))
        conn.commit()
        if status == 'new' and draft and draft.get('events'):
            _auto_calendar(conn, new_id)
        doc_res = None
        if status == 'new' and (draft or pdf or r2_key):      # no draft → still archived (2026-10-22)
            from pg_admin.data.auto_docs import file_safely
            doc_res = file_safely(conn, new_id, release=True)    # PDF → authority Documents (hidden), kept once
        elif status == 'seen' and (pdf or r2_key):              # repeat / baseline notice: its PDF is kept too
            from pg_admin.data.archive import archive_seen
            doc_res = archive_seen(conn, new_id)
        return jsonify({'ok': True, 'id': new_id, 'result': status, 'document': doc_res})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("news ingest: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def api_news_inbox_heartbeat():
    """The Mac reports each run (even when nothing is new) so the inbox shows it's alive."""
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    b = request.get_json(silent=True) or {}
    conn = get_db()
    try:
        NS.ensure_news_inbox_tables(conn)
        for r in (b.get('sources') or []):
            code = r.get('source')
            if code not in NS.SOURCES:
                continue
            conn.execute("INSERT INTO pg_news_scrape_runs (source_code, ok, found, new_count, error, trigger) "
                         "VALUES (?,?,?,?,?,?)",
                         (code, bool(r.get('ok')), int(r.get('found') or 0), int(r.get('new') or 0),
                          str(r.get('error') or '')[:400], 'mac'))
        conn.commit()
        return jsonify({'ok': True})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("news heartbeat: %s", e)
        return jsonify({'ok': False}), 500
    finally:
        conn.close()


def api_news_inbox_upload_url():
    """POST /api/pg/news-inbox/upload-url {source_code, item_key, sha256, name, size} (X-News-Key) →
    {put_url, key}: a signed link the Mac PUTs a big PDF to (straight into R2 — too big to send
    through the portal), then it calls /ingest with pdf_r2_key. (founder 2026-10-17: archive every
    authority PDF whatever its size)"""
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    from core import storage
    from pg_admin.data.big_files import make_key
    b = request.get_json(silent=True) or {}
    code = (b.get('source_code') or '').strip()
    sha = ''.join(ch for ch in str(b.get('sha256') or '').lower() if ch in '0123456789abcdef')[:64]
    if code not in NS.SOURCES or len(sha) != 64:
        return jsonify({'ok': False, 'error': 'need source_code + sha256'}), 400
    if not storage.is_configured():
        return jsonify({'ok': False, 'error': 'storage_not_configured'}), 503
    key = make_key(NS.SOURCES[code].get('authority_code') or code, sha, str(b.get('name') or 'notice.pdf'))
    have = storage.object_size(key)
    url = None if have else storage.presigned_put_url(key, 'application/pdf', 3600)
    if not have and not url:
        return jsonify({'ok': False, 'error': 'could_not_sign'}), 502
    return jsonify({'ok': True, 'key': key, 'put_url': url, 'already': bool(have)})


# Course-name tables a rename must keep in step (the cut-off rows, the college master's course list,
# and doctors' saved choice items that point at those rows).
_COURSE_TABLES = (('pg_cutoffs', 'course'), ('pg_college_course', 'course'), ('pg_choice_items', 'course'))


def api_maint_course_rename():
    """POST /api/pg/maint/course-rename {from, to, apply} (X-News-Key) — fix a wrongly-named course in the
    cut-off data (e.g. 'M.D. Fecal Microbiota Transplantation' = MD (FMT) Forensic Medicine, founder
    2026-10-21). Without apply=true it only COUNTS the matching rows (preview); with apply=true it renames
    exactly those rows in every course table above and logs it. `to` must already be an existing course
    name, so a typo can't invent a new speciality. (2026-10-21)"""
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    b = request.get_json(silent=True) or {}
    old = str(b.get('from') or '').strip()
    new = str(b.get('to') or '').strip()
    apply = b.get('apply') is True
    if not old or not new or old == new:
        return jsonify({'ok': False, 'error': 'need from + to (different)'}), 400
    conn = get_db()
    try:
        if not conn.execute("SELECT 1 FROM pg_cutoffs WHERE course = ? LIMIT 1", (new,)).fetchone():
            return jsonify({'ok': False, 'error': f'"{new}" is not an existing course name'}), 400
        counts = {}
        for t, col in _COURSE_TABLES:
            try:
                counts[t] = int(conn.execute(f"SELECT COUNT(*) AS n FROM {t} WHERE {col} = ?", (old,)).fetchone()['n'])
            except Exception:
                conn.rollback(); counts[t] = None
        # a college whose course catalogue ALREADY lists the target course keeps that line; its old
        # mis-named line is left for review (never a duplicate on the college page)
        try:
            dup = int(conn.execute(
                "SELECT COUNT(*) AS n FROM pg_college_course c WHERE c.course = ? AND EXISTS ("
                "SELECT 1 FROM pg_college_course x WHERE x.master_id = c.master_id AND x.course = ?)",
                (old, new)).fetchone()['n'])
        except Exception:
            conn.rollback(); dup = None
        if apply:
            for t, col in _COURSE_TABLES:
                if not counts.get(t):
                    continue
                if t == 'pg_college_course':
                    conn.execute("UPDATE pg_college_course SET course = ? WHERE course = ? AND NOT EXISTS ("
                                 "SELECT 1 FROM pg_college_course x WHERE x.master_id = pg_college_course.master_id "
                                 "AND x.course = ?)", (new, old, new))
                else:
                    conn.execute(f"UPDATE {t} SET {col} = ? WHERE {col} = ?", (new, old))
            if b.get('drop_duplicates') is True and dup:
                # founder-approved (2026-10-21): the mis-named line of a college that ALREADY lists the
                # target course is a duplicate → remove it (the correct line stays)
                conn.execute("DELETE FROM pg_college_course WHERE course = ? AND EXISTS ("
                             "SELECT 1 FROM pg_college_course x WHERE x.master_id = pg_college_course.master_id "
                             "AND x.course = ?)", (old, new))
                counts['pg_college_course_duplicates_removed'] = dup
            conn.execute("CREATE TABLE IF NOT EXISTS pg_course_rename_log (id SERIAL PRIMARY KEY, old_name TEXT, "
                         "new_name TEXT, counts TEXT, done_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
            conn.execute("INSERT INTO pg_course_rename_log (old_name, new_name, counts) VALUES (?,?,?)",
                         (old, new, json.dumps(counts)))
            conn.commit()
            try:
                from pg_admin import perf
                perf._VER.update(at=0, v=None)          # course lists rebuild on the next request
            except Exception:
                pass
        return jsonify({'ok': True, 'applied': apply, 'from': old, 'to': new, 'rows': counts,
                        'college_course_already_listed': dup})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("course rename: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def api_news_inbox_undated():
    """GET /api/pg/news-inbox/undated (X-News-Key) — unpublished notices the website listed without
    a date (New / Documents only), so the Mac can read the date printed on each PDF. (2026-10-17)"""
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    conn = get_db()
    try:
        NS.ensure_news_inbox_tables(conn)
        from pg_admin.data.big_files import ensure_cols as _bf_cols
        _bf_cols(conn)
        rows = [{'id': r['id'], 'source_code': r['source_code'], 'item_key': r['item_key'], 'title': r['title'],
                 'url': r['url'], 'kind': r['kind'], 'status': r['status'], 'pdf': bool(r['has_pdf']),
                 'found': str(r['first_seen_at'] or '')[:10]}
                for r in conn.execute("SELECT id, source_code, item_key, title, url, kind, status, first_seen_at, "
                                      "(pdf_data IS NOT NULL OR pdf_doc_id IS NOT NULL) AS has_pdf FROM pg_news_inbox "
                                      "WHERE notice_date IS NULL AND status IN ('new','document') "
                                      "ORDER BY id").fetchall()]
        return jsonify({'ok': True, 'count': len(rows), 'items': rows})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("news undated: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def api_news_inbox_set_date():
    """POST /api/pg/news-inbox/set-date {id, date: YYYY-MM-DD, quote} (X-News-Key) — fill in the date
    printed on the notice for an UNPUBLISHED, UNDATED inbox notice. Never overwrites a date the
    website gave, never touches a posted notice. (founder 2026-10-17)"""
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    b = request.get_json(silent=True) or {}
    try:
        iid = int(b.get('id') or 0)
    except (TypeError, ValueError):
        iid = 0
    v = _issued({'issued_on': {'date': b.get('date')}})
    if not iid or not v:
        return jsonify({'ok': False, 'error': 'need id + a valid past date'}), 400
    quote = str(b.get('quote') or '').strip()[:300]
    conn = get_db()
    try:
        NS.ensure_news_inbox_tables(conn)
        row = conn.execute("SELECT id, status, notice_date, draft_json FROM pg_news_inbox WHERE id = ?", (iid,)).fetchone()
        if not row:
            return jsonify({'ok': False, 'error': 'not found'}), 404
        if row['notice_date'] or row['status'] not in ('new', 'document'):
            return jsonify({'ok': True, 'result': 'unchanged'})
        try:
            dr = json.loads(row['draft_json'] or '{}') or {}
        except Exception:
            dr = {}
        if isinstance(dr, dict) and dr:
            dr['issued_on'] = {'date': v.isoformat(), 'quote': quote}
            conn.execute("UPDATE pg_news_inbox SET draft_json = ? WHERE id = ?", (json.dumps(dr), iid))
        conn.execute("UPDATE pg_news_inbox SET notice_date = ?, notice_date_source = 'notice' "
                     "WHERE id = ? AND notice_date IS NULL", (v, iid))
        conn.commit()
        return jsonify({'ok': True, 'result': 'dated', 'date': v.isoformat()})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error("news set-date: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def admin_news_key_check():
    """Admin-only: is NEWS_INGEST_KEY set, and its fingerprint (sha256 prefix + length) — to
    match against the Mac's copy without ever showing the key. (2026-10-08)"""
    from core.users import get_user
    import hashlib
    u = get_user()
    if not (u and u.get('is_admin')):
        return jsonify({'ok': False, 'error': 'forbidden'}), 403
    raw = os.environ.get('NEWS_INGEST_KEY') or ''
    k = raw.strip()
    return jsonify({'ok': True, 'configured': bool(k), 'length': len(k), 'raw_length': len(raw),
                    'fingerprint': hashlib.sha256(k.encode()).hexdigest()[:12] if k else ''})


def api_news_inbox_status():
    """GET /api/pg/news-inbox/status?authority=<code> (X-News-Key) — READ-ONLY check of what the
    pipeline produced for an authority: inbox notices, calendar steps, documents (incl. waiting)
    and exactly what the website receives from /api/pg/authority/<code>. (2026-10-13)"""
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    from pg_admin.authorities import get_authority
    code = (request.args.get('authority') or '').strip().lower()
    if not get_authority(code):
        return jsonify({'ok': False, 'error': 'unknown authority'}), 400
    srcs = [c for c, s in NS.SOURCES.items() if s.get('authority_code') == code]
    out = {'ok': True, 'authority': code}
    conn = get_db()
    try:
        inbox = []
        for r in conn.execute("SELECT id, status, title, notice_date, news_id, draft_json, (pdf_data IS NOT NULL) AS has_pdf "
                              "FROM pg_news_inbox WHERE source_code IN (" + ','.join(['?'] * len(srcs)) + ") "
                              "AND status <> 'seen' ORDER BY notice_date DESC NULLS LAST, id DESC", srcs).fetchall() if srcs else []:
            try: d = json.loads(r['draft_json'] or '{}') or {}
            except Exception: d = {}
            inbox.append({'id': r['id'], 'status': r['status'], 'title': (r['title'] or '')[:120],
                          'date': str(r['notice_date'] or ''), 'news_id': r['news_id'], 'pdf': bool(r['has_pdf']),
                          'events': len(d.get('events') or []), 'doc': (d.get('document') or {}).get('category')})
        out['inbox'] = inbox
        out['calendar'] = [{'round': r['round'], 'event': r['event'], 'label': r['label'], 'start': str(r['start_date']),
                            'end': str(r['end_date'] or ''), 'active': r['is_active']}
                           for r in conn.execute("SELECT round, event, label, start_date, end_date, is_active FROM "
                                                 "pg_counselling_events WHERE authority_code = ? ORDER BY start_date",
                                                 (code,)).fetchall()]
        out['documents'] = [{'id': r['id'], 'category': r['category'], 'title': (r['title'] or '')[:120],
                             'published': r['is_published'], 'waiting': r['rp'], 'main': r['is_main'],
                             'file': bool(r['file_name']), 'auto': r['auto_inbox_id']}
                            for r in conn.execute("SELECT id, category, title, is_published, COALESCE(review_pending,FALSE) AS rp, "
                                                  "COALESCE(is_main,FALSE) AS is_main, file_name, auto_inbox_id "
                                                  "FROM pg_authority_docs WHERE authority_code = ? ORDER BY category, id",
                                                  (code,)).fetchall()]
        out['news'] = [{'id': r['id'], 'heading': (r['heading'] or '')[:120], 'published': r['is_published'],
                        'deleted': bool(r['deleted_at']), 'state': r['state'], 'scope': r['scope']}
                       for r in conn.execute("SELECT id, heading, is_published, deleted_at, state, scope FROM pg_news "
                                             "ORDER BY id DESC LIMIT 60").fetchall()
                       if (code == 'mcc' and r['scope'] == 'all_india') or
                          (code != 'mcc' and (r['state'] or '').lower() == (get_authority(code)['state'] or '').lower())]
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        out['db_error'] = str(e)[:300]
    finally:
        conn.close()
    # what the website actually gets (server-internal call, same as the site would see)
    from flask import current_app
    try:
        with current_app.test_client() as c:
            for path in (f'/api/pg/authority/{code}', '/api/pg/counselling-status', '/api/pg/calendar'):
                r = c.get(path, query_string={'authority': code}, environ_overrides={'pg.internal_check': True})
                body = r.get_json(silent=True) or {}
                if path.startswith('/api/pg/authority/'):
                    body = {'main_brochure': body.get('main_brochure'),
                            'document_groups': [{'category': g.get('category'), 'n': len(g.get('documents') or []),
                                                 'titles': [x.get('title') for x in (g.get('documents') or [])][:6]}
                                                for g in (body.get('document_groups') or [])],
                            'news': len(body.get('news') or []), 'keys': sorted(body.keys()),
                            'seat_matrix': body.get('seat_matrix')}
                out['api:' + path] = {'status': r.status_code, 'body': body}
            r = c.get('/api/pg/authorities', query_string={'all': '1'}, environ_overrides={'pg.internal_check': True})
            out['api:/api/pg/authorities?all=1'] = {'status': r.status_code, 'authorities': [
                {'code': x.get('code'), 'has_content': x.get('has_content'), 'watched': x.get('watched'),
                 'covers': len(x.get('covers_states') or [])}
                for x in ((r.get_json(silent=True) or {}).get('authorities') or [])]}
    except Exception as e:
        out['api_error'] = str(e)[:300]
    return jsonify(out)


def api_seatmatrix_dump():
    """GET /api/pg/news-inbox/seatmatrix-dump?body=<counselling_body> (X-News-Key) — READ-ONLY export of
    stored seat-matrix rows, to compare a newer official PDF against what is online. Staging tool
    (2026-10-21), like cutoffs-dump."""
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    body = (request.args.get('body') or '').strip()
    conn = get_db()
    try:
        if request.args.get('facets'):         # call /api/pg/seat-matrix/facets internally (read-only check)
            from flask import current_app
            with current_app.test_client() as tc:
                r = tc.get('/api/pg/seat-matrix/facets', query_string={'body': request.args.get('facets')},
                           environ_base={'pg.internal_check': True})
                f = r.get_json() or {}
            return jsonify({'ok': True, 'totals': f.get('totals'), 'quotas': f.get('quotas'),
                            'dnb_courses': [c for c in (f.get('courses') or []) if 'DNB' in c.upper()],
                            'source_total': (f.get('source') or {}).get('total_seats'),
                            'available': [(a['counselling_body'], a['total_seats']) for a in f.get('available') or []],
                            'round': f.get('round'), 'rounds': f.get('rounds'), 'has_pdf': f.get('has_pdf')})
        if request.args.get('rankxlsx'):          # Rankings Excel check: sheet names + first rows (staging, 2026-11-28)
            import io, openpyxl
            from pg_admin.routes import rankings_v2 as _rv2
            data, fname = _rv2.build_xlsx(conn, request.args.get('rankxlsx'), request.args.get('list') or 'govt',
                                          request.args.get('category') or '', request.args.get('speciality') or '')
            if data is None:
                return jsonify({'ok': False})
            wb = openpyxl.load_workbook(io.BytesIO(data))
            return jsonify({'ok': True, 'file': fname, 'sheets': wb.sheetnames,
                            'first': [[c for c in r] for r in wb.worksheets[0].iter_rows(max_row=9, values_only=True)]})
        if request.args.get('rankings'):          # College Rankings engine check, read-only (staging, 2026-11-28)
            auth = request.args.get('rankings').strip().lower()
            sp, lk, ck_ = request.args.get('speciality') or '', request.args.get('list') or '', request.args.get('category') or ''
            sel = {lk: ck_} if (lk and ck_) else None
            if auth == 'mcc':
                from pg_admin.routes import rankings as _rk
                d = _rk.rankings_data(conn, sp, sel)
            else:
                from pg_admin.routes import state_rankings as _srk
                d = _srk.rankings_data(conn, auth, sp, sel)
            return jsonify({'ok': True, 'data': d})
        if (request.args.get('resget') or '').startswith(('/api/pg/results', '/api/pg/predictor', '/api/pg/cutoff-explorer',
                                                         '/api/pg/fees', '/api/pg/rankings', '/api/pg/seat-matrix/facets')):   # read-only API check (2026-11-11/29)
            from flask import current_app
            qs = {k: v for k, v in request.args.items() if k not in ('resget', 'n')}
            with current_app.test_client() as tc:
                r = tc.get(request.args.get('resget'), query_string=qs, environ_base={'pg.internal_check': True})
                f = r.get_json() or {}
            if isinstance(f.get('rows'), list):
                f['rows'] = f['rows'][:int(request.args.get('n') or 5)]
            return jsonify({'ok': True, 'status': r.status_code, 'data': f})
        if request.args.get('rowsof'):          # first rows of /api/pg/seat-matrix (read-only check, 2026-11-11)
            from flask import current_app
            qs = {k: v for k, v in request.args.items() if k not in ('rowsof',)}
            qs['body'] = request.args.get('rowsof')
            with current_app.test_client() as tc:
                r = tc.get('/api/pg/seat-matrix', query_string=qs, environ_base={'pg.internal_check': True})
                f = r.get_json() or {}
            return jsonify({'ok': True, 'total_matched': f.get('total_matched'), 'seats_matched': f.get('seats_matched'),
                            'rows': (f.get('rows') or [])[:int(request.args.get('n') or 5)]})
        if request.args.get('smraw'):           # stored seat-matrix rows of one body, every column, read-only (2026-11-30)
            rows = conn.execute("SELECT * FROM pg_seat_matrix WHERE counselling_body=? AND academic_year=? ORDER BY sl_no, id",
                                [request.args.get('smraw'), request.args.get('year') or '2026-27']).fetchall()
            out = [{k: (v if v is None or isinstance(v, (int, float, str, bool)) else str(v)) for k, v in dict(r).items()}
                   for r in rows]
            return jsonify({'ok': True, 'n': len(out), 'rows': out})
        if request.args.get('nameaudit'):       # every printed college name → which College Database entry it shows as, read-only (2026-11-30)
            from pg_admin.data import clean_names as _CN
            look = _CN.lookup_fn(conn)
            kinds = {r['id']: r['kind'] for r in conn.execute(
                "SELECT id, COALESCE(kind,'medical') AS kind FROM pg_college_master").fetchall()}
            mem = {r['raw_key']: r['std_name'] for r in conn.execute(
                "SELECT raw_key, std_name FROM pg_name_memory WHERE kind='college' AND status='ok' "
                "AND COALESCE(std_name,'')<>''").fetchall()}
            agg = {}

            def put(src, auth, prog, raw, alt, n, seats=0):
                cid, clean = look(raw)
                if cid is None and alt:
                    cid, clean = look(alt)
                if cid is None and mem.get(_CN.norm(raw)):
                    cid, clean = look(mem[_CN.norm(raw)])
                k = (src, auth, prog, raw)
                a = agg.setdefault(k, {'where': src, 'authority': auth, 'program': prog, 'printed': raw,
                                       'std': alt or '', 'college_id': cid, 'college_clean': clean if cid else '',
                                       'kind': kinds.get(cid) if cid else '', 'rows': 0, 'seats': 0})
                a['rows'] += int(n or 0)
                a['seats'] += int(seats or 0)
            try:
                for r in conn.execute(
                        "SELECT m.counselling_body AS b, COALESCE(m.section,'') AS sec, m.college_name AS raw, "
                        "MAX(COALESCE(m.cutoff_institute,'')) AS alt, MAX(m.course_name) AS c1, COUNT(*) AS n, "
                        "SUM(COALESCE(m.seats,0)) AS s, BOOL_OR(COALESCE(m.course_name,'') LIKE 'DNB%%') AS dnbc "
                        "FROM pg_seat_matrix m JOIN pg_seat_matrix_source s ON s.counselling_body=m.counselling_body "
                        "AND s.academic_year=m.academic_year WHERE COALESCE(s.superseded,0)<>1 "
                        "AND COALESCE(m.college_name,'')<>'' GROUP BY 1,2,3").fetchall():
                    put('Seat matrix', r['b'], 'DNB' if (r['sec'] == 'dnb' or r['dnbc']) else 'MD/MS/Diploma',
                        r['raw'], r['alt'], r['n'], r['s'])
                for r in conn.execute(
                        "SELECT r.authority_code AS a, COALESCE(r.section,'') AS sec, "
                        "COALESCE(NULLIF(r.institute_raw,''), r.institute) AS raw, MAX(COALESCE(r.institute,'')) AS alt, "
                        "COUNT(*) AS n FROM pg_results r LEFT JOIN pg_results_source s ON s.authority_code=r.authority_code "
                        "AND s.academic_year=r.academic_year AND s.round=r.round WHERE COALESCE(s.is_hidden,0)=0 "
                        "AND COALESCE(NULLIF(r.institute_raw,''), r.institute,'')<>'' GROUP BY 1,2,3").fetchall():
                    put('Allotment results', r['a'], 'DNB' if r['sec'] == 'dnb' else 'MD/MS/Diploma',
                        r['raw'], r['alt'], r['n'])
                for r in conn.execute(
                        "SELECT COALESCE(authority,'') AS a, institute AS raw, COUNT(*) AS n, "
                        "BOOL_OR(COALESCE(course,'') LIKE 'DNB%%') AS dnbc FROM pg_cutoffs "
                        "WHERE COALESCE(institute,'')<>'' GROUP BY 1,2").fetchall():
                    put('2025 cut-offs', r['a'], 'DNB' if r['dnbc'] else 'MD/MS/Diploma', r['raw'], '', r['n'])
            except Exception as e:
                conn.rollback()
                return jsonify({'ok': False, 'error': str(e)[:300], 'partial': len(agg)})
            return jsonify({'ok': True, 'n': len(agg), 'items': list(agg.values())})
        if request.args.get('namemapdiff'):     # clean-name lookup: old vs new (medical beats DNB + twins), read-only (2026-11-30)
            from pg_admin.data import clean_names as _CN
            old, new = _CN._build(conn, legacy=True), _CN._build(conn)
            kinds = {r['id']: r['kind'] for r in conn.execute(
                "SELECT id, COALESCE(kind,'medical') AS kind FROM pg_college_master").fetchall()}
            pairs = {}
            for k in set(old) | set(new):
                o, n = old.get(k), new.get(k)
                if (o or (None,))[0] != (n or (None,))[0]:
                    p = pairs.setdefault((o and o[0], n and n[0]), {
                        'old_id': o and o[0], 'old_name': o and o[1], 'old_kind': o and kinds.get(o[0]),
                        'new_id': n and n[0], 'new_name': n and n[1], 'new_kind': n and kinds.get(n[0]), 'keys': []})
                    p['keys'].append(k)
            # where those spellings are used (rows), so the preview shows what actually changes on screen
            allk = [k for p in pairs.values() for k in p['keys']]
            use = {}
            if allk:
                for sql, label in (
                        ("SELECT {n} AS k, COUNT(*) AS c FROM pg_results WHERE COALESCE(section,'')<>'dnb' AND {n} = ANY(?) GROUP BY 1", 'results'),
                        ("SELECT {n} AS k, COUNT(*) AS c FROM pg_results WHERE COALESCE(section,'')='dnb' AND {n} = ANY(?) GROUP BY 1", 'results_dnb'),
                        ("SELECT {n} AS k, COUNT(*) AS c FROM pg_seat_matrix WHERE {n} = ANY(?) GROUP BY 1", 'seat_matrix'),
                        ("SELECT {n} AS k, COUNT(*) AS c FROM pg_cutoffs WHERE {n} = ANY(?) GROUP BY 1", 'cutoffs')):
                    cols = {'results': ('institute', 'institute_raw'), 'results_dnb': ('institute', 'institute_raw'),
                            'seat_matrix': ('cutoff_institute', 'college_name'), 'cutoffs': ('institute',)}[label]
                    for c in cols:
                        nexpr = "btrim(regexp_replace(lower(COALESCE(%s,'')), '[^a-z0-9]+', ' ', 'g'))" % c
                        try:
                            for r in conn.execute(sql.format(n=nexpr), [allk]).fetchall():
                                use.setdefault(r['k'], {}).setdefault(label, 0)
                                use[r['k']][label] += int(r['c'])
                        except Exception as e:
                            conn.rollback()
                            use.setdefault('_err', {})[label] = str(e)[:200]
            out = []
            for p in pairs.values():
                u = {}
                for k in p['keys']:
                    for lab, c in (use.get(k) or {}).items():
                        u[lab] = u.get(lab, 0) + c
                p['rows'] = u
                out.append(p)
            out.sort(key=lambda p: (-sum(p['rows'].values()), str(p['old_name'])))
            return jsonify({'ok': True, 'changed_keys': len(allk), 'pairs': len(out), 'err': use.get('_err'),
                            'list': out})
        if request.args.get('audit'):           # pipeline health check by part, read-only (2026-11-06)
            return jsonify(_pipeline_audit(conn, request.args.get('audit'), request.args.get('auth') or ''))
        if request.args.get('sources') == '1':  # seat-matrix source files and their flags (read-only)
            rows = [{k: (str(v) if v is not None and not isinstance(v, (int, bool, str)) else v) for k, v in dict(r).items()}
                    for r in conn.execute(
                        "SELECT counselling_body, academic_year, COALESCE(authority_code,'') AS authority_code, "
                        "COALESCE(section,'') AS section, COALESCE(superseded,0) AS superseded, COALESCE(sort_order,0) AS sort_order, "
                        "row_count, college_count, total_seats, source_file_name, uploaded_at "
                        "FROM pg_seat_matrix_source ORDER BY academic_year, counselling_body").fetchall()]
            return jsonify({'ok': True, 'rows': rows})
        if request.args.get('access') == '1':  # full_news_access for team / desk / internal accounts (read-only)
            from pg_admin.data import entitlements as _ent
            out = []
            for r in conn.execute(
                    "SELECT u.id, COALESCE((to_jsonb(u)->>'is_team_member')::int,0) AS team, "
                    "COALESCE((to_jsonb(u)->>'desk_access')::int,0) AS desk, "
                    "EXISTS (SELECT 1 FROM pg_pgcp_invitations i WHERE i.status <> 'cancelled' AND i.client_type='internal' "
                    "AND RIGHT(regexp_replace(COALESCE(i.mobile,''),'[^0-9]','','g'),10) = "
                    "RIGHT(regexp_replace(COALESCE(u.mobile,''),'[^0-9]','','g'),10) "
                    "AND RIGHT(regexp_replace(COALESCE(u.mobile,''),'[^0-9]','','g'),10) <> '') AS internal "
                    "FROM pg_users u").fetchall():
                r = dict(r)
                if not (r['team'] or r['desk'] or r['internal']):
                    continue
                plan, _s = _ent.effective_plan(conn, r['id'])
                out.append({'user_id': r['id'], 'team': r['team'], 'desk': r['desk'], 'internal': r['internal'],
                            'plan': (plan or {}).get('code'), 'full_news_access': _ent.full_news_access(conn, r['id'])})
            return jsonify({'ok': True, 'rows': out})
        if request.args.get('plans') == '1':   # plans + how many active subscribers, by category (read-only)
            rows = [dict(r) for r in conn.execute(
                "SELECT p.code, p.name, p.plan_kind, COALESCE(p.is_active,1) AS active, "
                "(SELECT COUNT(*) FROM pg_subscriptions s WHERE s.plan_id = p.id AND s.status = 'active') AS subs, "
                "(SELECT COUNT(*) FROM pg_subscriptions s WHERE s.plan_id = p.id AND s.status = 'active' "
                " AND s.source = 'internal_auto') AS internal_subs, "
                "(SELECT string_agg(feature_code, ',') FROM pg_plan_features f WHERE f.plan_id = p.id "
                " AND f.feature_code = 'dash_news_follow' AND COALESCE(f.value_type,'off') <> 'off') AS news_follow "
                "FROM pg_plans p ORDER BY p.id").fetchall()]
            return jsonify({'ok': True, 'rows': rows})
        if request.args.get('docs'):           # one authority's documents (read-only, no file bytes)
            rows = []
            for r in conn.execute(
                    "SELECT id, category, title, doc_date, COALESCE(is_published, TRUE) AS is_published, "
                    "COALESCE(review_pending, FALSE) AS review_pending, COALESCE(to_jsonb(d)->>'archive_only','false') AS archive_only, "
                    "auto_inbox_id, auto_kind, (file_data IS NOT NULL OR COALESCE(to_jsonb(d)->>'file_r2_key','') <> '') AS has_file, "
                    "uploaded_at FROM pg_authority_docs d WHERE authority_code = ? ORDER BY id",
                    (request.args.get('docs'),)).fetchall():
                rows.append({k: (str(v) if v is not None and not isinstance(v, (int, bool, str)) else v)
                             for k, v in dict(r).items()})
            return jsonify({'ok': True, 'rows': rows})
        if request.args.get('inbox_since'):    # inbox rows first seen since a date + their news (read-only)
            rows = []
            for r in conn.execute(
                    "SELECT i.id, i.source_code, i.status, i.title, i.news_id, (i.draft_json IS NOT NULL) AS drafted, "
                    "i.reviewed_by, i.reviewed_at, i.first_seen_at, n.heading AS news_heading, n.is_published AS news_published, "
                    "n.published_at AS news_published_at FROM pg_news_inbox i LEFT JOIN pg_news n ON n.id = i.news_id "
                    "WHERE i.first_seen_at >= ? OR i.reviewed_at >= ? ORDER BY i.id",
                    (request.args.get('inbox_since'), request.args.get('inbox_since'))).fetchall():
                rows.append({k: (str(v) if v is not None and not isinstance(v, (int, bool, str)) else v)
                             for k, v in dict(r).items()})
            return jsonify({'ok': True, 'rows': rows})
        if request.args.get('cal'):            # one authority's calendar rows (read-only, 2026-10-22)
            rows = []
            for r in conn.execute("SELECT id, round, event, label, start_date, end_date, is_active, news_id, inbox_id "
                                  "FROM pg_counselling_events WHERE authority_code = ? ORDER BY start_date, id",
                                  (request.args.get('cal'),)).fetchall():
                rows.append({k: (str(v) if v is not None and not isinstance(v, (int, bool, str)) else v)
                             for k, v in dict(r).items()})
            return jsonify({'ok': True, 'rows': rows})
        if request.args.get('dupes') == '1':   # PDF copies stored more than once (read-only, 2026-10-22)
            q = lambda sql: dict(conn.execute(sql).fetchone())
            out = {
                'docs': q("SELECT COUNT(*) AS n, COALESCE(SUM(octet_length(file_data)),0) AS bytes "
                          "FROM pg_authority_docs WHERE file_data IS NOT NULL"),
                'news_with_own_pdf': q("SELECT COUNT(*) AS n, COALESCE(SUM(octet_length(pdf_data)),0) AS bytes "
                                       "FROM pg_news WHERE pdf_data IS NOT NULL"),
                'news_pdf_same_as_a_doc': q("SELECT COUNT(*) AS n, COALESCE(SUM(octet_length(n.pdf_data)),0) AS bytes "
                                            "FROM pg_news n WHERE n.pdf_data IS NOT NULL AND EXISTS (SELECT 1 FROM "
                                            "pg_authority_docs d WHERE d.file_data IS NOT NULL AND "
                                            "md5(d.file_data) = md5(n.pdf_data))"),
                'inbox_with_pdf': q("SELECT COUNT(*) AS n, COALESCE(SUM(octet_length(pdf_data)),0) AS bytes "
                                    "FROM pg_news_inbox WHERE pdf_data IS NOT NULL"),
                'inbox_pdf_same_as_its_doc': q("SELECT COUNT(*) AS n, COALESCE(SUM(octet_length(i.pdf_data)),0) AS bytes "
                                               "FROM pg_news_inbox i WHERE i.pdf_data IS NOT NULL AND EXISTS (SELECT 1 "
                                               "FROM pg_authority_docs d WHERE d.file_data IS NOT NULL AND "
                                               "md5(d.file_data) = md5(i.pdf_data))"),
                'docs_duplicated_within_docs': q("SELECT COUNT(*) AS n, COALESCE(SUM(b),0) AS bytes FROM (SELECT "
                                                 "md5(file_data) AS h, COUNT(*) - 1 AS n, (COUNT(*) - 1) * "
                                                 "MAX(octet_length(file_data)) AS b FROM pg_authority_docs WHERE "
                                                 "file_data IS NOT NULL GROUP BY md5(file_data) HAVING COUNT(*) > 1) x"),
            }
            for v in out.values():
                v['mb'] = round(int(v['bytes'] or 0) / 1048576, 1); v['bytes'] = int(v['bytes'] or 0)
            return jsonify({'ok': True, **out})
        if request.args.get('dq') == '1':      # data-quality drill-down (staging tool, read-only)
            unlinked = [dict(r) for r in conn.execute(
                "SELECT counselling_body, college_code, college_name, course_name, quota, category_code, seats "
                "FROM pg_seat_matrix WHERE COALESCE(section,'') NOT IN ('', 'nmc_initial') "
                "AND COALESCE(cutoff_course,'')='' LIMIT 20").fetchall()]
            dupes = [dict(r) for r in conn.execute(
                "SELECT c.master_id, m.college_name AS college, c.course, COUNT(*) AS n, "
                "COUNT(DISTINCT COALESCE(c.course_level,'')||'|'||COALESCE(c.course_stream,'')||'|'||"
                "COALESCE(c.seat_intake,'')||'|'||COALESCE(c.course_category,'')) AS variants "
                "FROM pg_college_course c LEFT JOIN pg_college_master m ON m.id = c.master_id "
                "WHERE COALESCE(c.course,'')<>'' GROUP BY c.master_id, m.college_name, c.course HAVING COUNT(*) > 1 "
                "ORDER BY n DESC LIMIT 25").fetchall()]
            tot = conn.execute("SELECT COUNT(*) AS groups, COALESCE(SUM(n-1),0) AS extra, "
                               "COALESCE(SUM(CASE WHEN variants=1 THEN n-1 ELSE 0 END),0) AS identical_extra FROM ("
                               "SELECT COUNT(*) AS n, COUNT(DISTINCT COALESCE(course_level,'')||'|'||COALESCE(course_stream,'')"
                               "||'|'||COALESCE(seat_intake,'')||'|'||COALESCE(course_category,'')) AS variants "
                               "FROM pg_college_course WHERE COALESCE(course,'')<>'' GROUP BY master_id, course "
                               "HAVING COUNT(*) > 1) d").fetchone()
            return jsonify({'ok': True, 'unlinked': unlinked, 'dupes': dupes, 'dupe_totals': dict(tot)})
        bodies = [dict(r) for r in conn.execute(
            "SELECT counselling_body, COUNT(*) AS n, COALESCE(SUM(seats),0) AS seats FROM pg_seat_matrix "
            "GROUP BY counselling_body ORDER BY counselling_body").fetchall()]
        rows = []
        if body:
            from pg_admin.routes.seat_matrix_ingest import _ROW_COLS
            rows = [dict(r) for r in conn.execute(
                "SELECT " + ', '.join(_ROW_COLS) + " FROM pg_seat_matrix "
                "WHERE counselling_body = ? ORDER BY id", (body,)).fetchall()]
            for r in rows:
                for k, v in list(r.items()):
                    if v is not None and not isinstance(v, (int, float, str)):
                        r[k] = float(v) if type(v).__name__ == 'Decimal' else str(v)
        return jsonify({'ok': True, 'bodies': bodies, 'rows': rows})
    finally:
        conn.close()


def _pipeline_audit(conn, part, only=''):
    """Read-only: every 2026 seat matrix, results round, the 2025 comparison, rankings, Desk lists, calendar links,
    stored PDFs and recent news / inbox — one report of what is missing (founder 2026-11-06)."""
    from flask import current_app
    from collections import Counter

    def q(sql, p=()):
        return [dict(r) for r in conn.execute(sql, p).fetchall()]

    def internal(path, qs):
        with current_app.test_client() as tc:
            r = tc.get(path, query_string=qs, environ_base={'pg.internal_check': True})
            return r.status_code, (r.get_json(silent=True) or {})
    out = {'ok': True}
    if part == 'mbbs_colleges':
        # founder 2026-11-20: how many doctors typed an MBBS college, and can it be matched to the College Database?
        # Read-only. Only the typed college TEXT and its count — never names / mobiles / emails.
        tot = q("SELECT COUNT(*) AS n, COUNT(*) FILTER (WHERE COALESCE(TRIM(college),'') <> '') AS with_college "
                "FROM pg_users WHERE COALESCE(is_team_member,0) = 0")[0]
        typed = q("SELECT TRIM(college) AS text, COUNT(*) AS n FROM pg_users WHERE COALESCE(TRIM(college),'') <> '' "
                  "AND COALESCE(is_team_member,0) = 0 GROUP BY TRIM(college) ORDER BY n DESC, 1")
        masters = q("SELECT m.id, m.college_name AS name, COALESCE(m.city,'') AS city, COALESCE(m.state,'') AS state, "
                    "EXISTS (SELECT 1 FROM pg_college_course c WHERE c.master_id = m.id AND c.course_category = 'mbbs') "
                    "AS mbbs, COALESCE((SELECT string_agg(a.alias_name, ' | ') FROM pg_college_alias a "
                    "WHERE a.master_id = m.id), '') AS aliases FROM pg_college_master m WHERE m.kind = 'medical' ORDER BY m.id")
        try:
            has_id = q("SELECT COUNT(*) AS n FROM pg_users WHERE mbbs_college_id IS NOT NULL")[0]['n']
        except Exception:
            conn.rollback(); has_id = None
        return {'ok': True, 'users': tot['n'], 'with_college': tot['with_college'], 'with_college_id': has_id,
                'typed': typed, 'masters': masters}
    sm = q("SELECT counselling_body AS body, COALESCE(authority_code,'') AS auth, COALESCE(section,'') AS section, "
           "COALESCE(superseded,0) AS superseded, row_count, total_seats, (pdf_data IS NOT NULL) AS pdf, "
           "uploaded_at::text AS uploaded FROM pg_seat_matrix_source WHERE academic_year='2026-27' ORDER BY 1")
    for b in (sm if part == 'sm' else []):
        st = conn.execute("SELECT COALESCE(SUM(seats),0) AS seats, COALESCE(SUM(CASE WHEN has_cutoff=1 THEN seats END),0) AS linked, "
                          "COALESCE(SUM(CASE WHEN COALESCE(cutoff_course,'')='' THEN seats END),0) AS no_course "
                          "FROM pg_seat_matrix WHERE counselling_body=? AND academic_year='2026-27'", [b['body']]).fetchone()
        b.update(seats=int(st['seats']), linked_2025=int(st['linked']), course_not_in_2025=int(st['no_course']))
        b['new_reason'] = {r['k']: int(r['n']) for r in conn.execute(
            "SELECT COALESCE(new_reason,'') AS k, SUM(seats) AS n FROM pg_seat_matrix WHERE counselling_body=? "
            "AND academic_year='2026-27' AND COALESCE(has_cutoff,0)=0 GROUP BY 1", [b['body']]).fetchall()}
    out['seat_matrix'] = sm
    if part == 'sm':
        return out
    rounds = q("SELECT authority_code AS auth, round, round_order, status, row_count, matched_rows, "
               "(pdf_data IS NOT NULL) AS pdf, COALESCE(is_hidden,0) AS hidden, published_on "
               "FROM pg_results_source WHERE academic_year='2026-27' ORDER BY authority_code, round_order")
    sm_keys = {}
    for r in conn.execute("SELECT DISTINCT COALESCE(authority_code,'') AS a, college_name, course_name FROM pg_seat_matrix "
                          "WHERE academic_year='2026-27' AND COALESCE(authority_code,'') = ?", [only]).fetchall() if part == 'results' else []:
        sm_keys.setdefault(r['a'], set()).add((r['college_name'], r['course_name']))
    for rd in rounds:
        if part != 'results' or (only and rd['auth'] != only):
            continue
        rows = q("SELECT institute, institute_raw, course, rank, rank_ai, section FROM pg_results WHERE authority_code=? "
                 "AND academic_year='2026-27' AND round=?", [rd['auth'], rd['round']])
        keys = sm_keys.get(rd['auth'], set())
        md = [x for x in rows if x['section'] != 'dnb']
        rd.update(no_institute=sum(1 for x in md if not x['institute']), no_course=sum(1 for x in rows if not x['course']),
                  no_rank=sum(1 for x in rows if not x['rank']), no_rank_ai=sum(1 for x in rows if not x['rank_ai']),
                  not_in_matrix=sum(1 for x in md if x['institute'] and (x['institute'], x['course']) not in keys) if keys else None,
                  not_in_matrix_eg=sorted({f"{x['institute']} | {x['course']}" for x in md if keys and x['institute']
                                           and (x['institute'], x['course']) not in keys})[:5],
                  college_not_in_matrix=dict(Counter(f"{x['institute']} <= {x['institute_raw']}" for x in md if keys and x['institute']
                                                     and x['institute'] not in {k[0] for k in keys})))
        if request.args.get('compare') == '1':
            code, js = internal('/api/pg/results/cutoffs', {'authority': rd['auth'], 'round': rd['round'], 'page_size': 1})
            rd['compare_2025'] = js.get('reason_counts') if code == 200 else f'HTTP {code}'
            rd['compare_groups'] = js.get('group_counts') if code == 200 else None
        cal = q("SELECT id, event, news_id FROM pg_counselling_events WHERE authority_code=? AND is_active "
                "AND (round=? OR round='') AND event IN ('result','other') AND news_id IS NOT NULL", [rd['auth'], rd['round']])
        rd['calendar_news_ids'] = sorted({c['news_id'] for c in cal})
    out['results_rounds'] = rounds
    if part == 'results':
        return out
    if part == 'rankings':
        from pg_admin.routes import state_rankings as srk
        tabs = [a['authority'] for a in srk.authorities(conn)]
        d = srk.rankings_data(conn, only) if only else None
        def shape(v):
            if isinstance(v, list):
                return [shape(x) for x in v[:8]] if v and isinstance(v[0], dict) else len(v)
            if isinstance(v, dict):
                return {k: (len(x) if isinstance(x, list) else (x if not isinstance(x, dict) else '{…}')) for k, x in v.items()}
            return v
        return {'ok': True, 'tabs': tabs, 'data': {k: shape(v) for k, v in (d or {}).items()}}
    code, js = internal('/api/pg/rankings', {'authority': 'mcc'})
    tabs = js.get('authorities') or []
    out['ranking_tabs'] = [t.get('authority') if isinstance(t, dict) else t for t in tabs]
    try:
        kinds = {r['kind'] for r in conn.execute("SELECT kind FROM pg_team_college_lists WHERE LEFT(COALESCE(kind,''),6)='state:'").fetchall()}
        out['desk_state_lists_missing'] = sorted({b['auth'] for b in sm if b['section'] == 'state' and not b['superseded']}
                                                 - {k[6:] for k in kinds})
    except Exception as e:
        conn.rollback(); out['desk_state_lists_missing'] = f'err {e}'
    # results loaded but the seat list behind them is missing (AP CQ R1 + Punjab, 2026-11-18): per authority, every
    # visible results round must have a seat-matrix body (Round 1 = full matrix, Round N = its vacancy list)
    try:
        import re as _re
        have = {}
        for r in conn.execute("SELECT COALESCE(authority_code,'') AS a, COALESCE(round_no,1) AS n FROM pg_seat_matrix_source "
                              "WHERE academic_year='2026-27' AND COALESCE(superseded,0) IN (0,2) "
                              "AND COALESCE(section,'') <> 'nmc_initial'").fetchall():
            have.setdefault(r['a'], set()).add(int(r['n']))
        gaps = []
        for rd in rounds:
            if rd['hidden']:
                continue
            m = _re.search(r'(\d+)', rd['round'] or '')
            n = int(m.group(1)) if m and _re.match(r'\s*round', rd['round'] or '', _re.I) else None
            if rd['auth'] not in have:
                gaps.append({'auth': rd['auth'], 'round': rd['round'], 'problem': 'no seat matrix at all'})
            elif n and n not in have[rd['auth']]:
                gaps.append({'auth': rd['auth'], 'round': rd['round'],
                             'problem': f'no Round {n} seat list (has rounds {sorted(have[rd["auth"]])})'})
        out['results_without_seat_matrix'] = gaps
    except Exception as e:
        conn.rollback(); out['results_without_seat_matrix'] = f'err {e}'
    out['news_recent'] = q("SELECT id, LEFT(heading,90) AS heading, published_at::date::text AS date, is_published, "
                           "(pdf_data IS NOT NULL OR COALESCE(pdf_r2_key,'')<>'' OR authority_doc_id IS NOT NULL) AS has_file, "
                           "inbox_id, COALESCE(state,'') AS state FROM pg_news WHERE deleted_at IS NULL "
                           "AND published_at >= CURRENT_DATE - 7 ORDER BY id")
    out['inbox_open'] = q("SELECT id, source_code, status, LEFT(title,90) AS title, first_seen_at::date::text AS seen, kind, "
                          "(pdf_data IS NOT NULL OR COALESCE(pdf_r2_key,'')<>'' OR pdf_doc_id IS NOT NULL) AS has_pdf FROM pg_news_inbox "
                          "WHERE status='new' ORDER BY id")
    out['inbox_pdf_missing'] = q("SELECT id, source_code, status, LEFT(title,80) AS title, first_seen_at::date::text AS seen "
                                 "FROM pg_news_inbox WHERE kind='pdf' AND pdf_data IS NULL AND COALESCE(pdf_r2_key,'')='' AND pdf_doc_id IS NULL "
                                 "AND first_seen_at >= CURRENT_DATE - 10 ORDER BY id")
    return out


def api_cutoffs_dump():
    """GET /api/pg/news-inbox/cutoffs-dump?year=2025 (X-News-Key) — READ-ONLY export of the stored
    cut-off rows (the same public data the predictor serves) so an updated Excel can be checked
    against what is ONLINE before re-uploading (founder 2026-10-14)."""
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    try:
        year = int(request.args.get('year') or 0)
    except ValueError:
        year = 0
    from pg_admin.routes.predictor_admin import _FIELD_MAP
    cols = [c for _k, c in _FIELD_MAP] + ['authority_type', 'degree_group', 'is_reference', 'closing_rank']
    conn = get_db()
    try:
        rows = [dict(r) for r in conn.execute(
            f"SELECT {', '.join(cols)}, created_at FROM pg_cutoffs WHERE year = ? ORDER BY id", (year,)).fetchall()]
    finally:
        conn.close()
    for r in rows:
        for k, v in list(r.items()):
            if v is not None and not isinstance(v, (int, float, str)):
                r[k] = float(v) if hasattr(v, 'as_integer_ratio') or type(v).__name__ == 'Decimal' else str(v)
    return jsonify({'ok': True, 'year': year, 'count': len(rows), 'columns': cols, 'rows': rows})


def api_news_inbox_snapshot():
    """POST /api/pg/news-inbox/snapshot {source_code, item_key, pdf_b64, name} (X-News-Key) — the Mac's
    PDF print of a web-page notice → kept as a hidden archive-only document of the authority
    (founder 2026-10-22: every notice must stay in our control after the site changes)."""
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    b = request.get_json(silent=True) or {}
    code = (b.get('source_code') or '').strip()
    key = (b.get('item_key') or '').strip()
    try:
        data = base64.b64decode(b.get('pdf_b64') or '')
    except Exception:
        data = b''
    if code not in NS.SOURCES or not key or not data.startswith(b'%PDF') or len(data) > MAX_PDF:
        return jsonify({'ok': False, 'error': 'bad request'}), 400
    conn = get_db()
    try:
        r = conn.execute("SELECT id FROM pg_news_inbox WHERE source_code = ? AND item_key = ?", (code, key)).fetchone()
        if not r:
            return jsonify({'ok': False, 'error': 'unknown notice'}), 404
        from pg_admin.data.archive import archive_snapshot, kick_sync
        res = archive_snapshot(conn, r['id'], data, str(b.get('name') or '')[:200])
        conn.commit()
        if res == 'archived':
            kick_sync()
        return jsonify({'ok': True, 'result': res})
    except Exception as e:
        logging.warning("news snapshot %s/%s: %s", code, key, e)
        try: conn.rollback()
        except Exception: pass
        return jsonify({'ok': False, 'error': str(e)[:200]}), 500
    finally:
        conn.close()


def api_news_inbox_redraft_queue():
    """GET /api/pg/news-inbox/redraft-queue (X-News-Key) — how many notices the team asked to re-draft.
    The Mac's watcher polls this every 2 minutes (cheap, no AI) and starts a run only when it is > 0."""
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    conn = get_db()
    try:
        from pg_admin.ai_redraft import ensure_cols as _ai_cols
        _ai_cols(conn)
        rows = conn.execute("SELECT id, source_code, title FROM pg_news_inbox WHERE COALESCE(redraft_requested, FALSE) "
                            "ORDER BY id").fetchall()
        return jsonify({'ok': True, 'count': len(rows),
                        'items': [{'id': r['id'], 'source_code': r['source_code'], 'title': r['title']} for r in rows]})
    finally:
        conn.close()


def api_news_inbox_stored_pdf():
    """GET /api/pg/news-inbox/stored-pdf?id=<inbox id> (X-News-Key) — the PDF we hold for a notice (inbox copy,
    its Documents file, R2, or the page snapshot), for a re-draft when the authority has removed the file."""
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    try:
        iid = int(request.args.get('id') or 0)
    except ValueError:
        iid = 0
    conn = get_db()
    try:
        from pg_admin.data.big_files import ensure_cols as _bf_cols
        _bf_cols(conn)
        row = conn.execute("SELECT * FROM pg_news_inbox WHERE id = ?", (iid,)).fetchone()
        if not row:
            return jsonify({'ok': False, 'error': 'not found'}), 404
        from pg_admin.ai_redraft import _pdf_bytes
        data = _pdf_bytes(conn, dict(row))
    finally:
        conn.close()
    if not data:
        return jsonify({'ok': False, 'error': 'no stored file'}), 404
    from flask import Response
    return Response(data, mimetype='application/pdf')


_EDITABLE = ('heading', 'summary', 'body_text')


def api_news_edit():
    """GET  /api/pg/news/edit?id=N  (X-News-Key) → the post's heading / summary / body_text as stored.
    POST /api/pg/news/edit  (X-News-Key) {news_id, by, edits: [{field, old, new}] | set: {field: text},
                                          attach_inbox_id: N (only for a news with no file yet),
                                          set_date: 'YYYY-MM-DD', replace_with_inbox_id: N (reissued notice), set_source_url: 'https://…',
                                          key_dates_replace: {old YYYY-MM-DD: new YYYY-MM-DD}}
    Text-only fix of an already-posted news item on the founder's behalf (founder 2026-11-05: "make these changes
    on my behalf"). Touches ONLY heading / summary / body_text — never dates, PDF, publish state or emails; each
    'old' must occur exactly once (else nothing is saved). Every change is logged in pg_news_edit_log (old + new
    text) so it can be undone."""
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    conn = get_db()
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS pg_news_edit_log (id SERIAL PRIMARY KEY, news_id INTEGER, "
                     "field TEXT, old_text TEXT, new_text TEXT, edited_by TEXT, "
                     "edited_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
        conn.commit()
        if request.method == 'GET':
            r = conn.execute("SELECT id, heading, summary, body_text, is_published FROM pg_news "
                             "WHERE id = ? AND deleted_at IS NULL", (request.args.get('id', type=int),)).fetchone()
            return (jsonify({'ok': True, 'news': dict(r)}) if r
                    else (jsonify({'ok': False, 'error': 'no such news'}), 404))
        d = request.get_json(silent=True) or {}
        nid = int(d.get('news_id') or 0)
        who = str(d.get('by') or 'news edit API').strip()[:80]
        r = conn.execute("SELECT heading, summary, body_text FROM pg_news WHERE id = ? AND deleted_at IS NULL",
                         (nid,)).fetchone()
        if not r:
            return jsonify({'ok': False, 'error': 'no such news'}), 404
        cur = {f: r[f] or '' for f in _EDITABLE}
        new = dict(cur)
        for f, txt in (d.get('set') or {}).items():
            if f not in _EDITABLE or not isinstance(txt, str) or not txt.strip():
                return jsonify({'ok': False, 'error': f'cannot set {f!r}'}), 400
            new[f] = txt.strip()
        for e in d.get('edits') or []:
            f, old, rep = e.get('field', 'body_text'), e.get('old') or '', e.get('new')
            if f not in _EDITABLE or not old or not isinstance(rep, str):
                return jsonify({'ok': False, 'error': 'each edit needs field, old and new'}), 400
            if new[f].count(old) != 1:
                return jsonify({'ok': False, 'error': f'{f}: text to replace found {new[f].count(old)} times, '
                                                      f'must be exactly once', 'old': old[:120]}), 400
            new[f] = new[f].replace(old, rep)
        changed = [f for f in _EDITABLE if new[f] != cur[f]]
        iid = int(d.get('attach_inbox_id') or 0)
        if iid:      # a news posted without its file: attach the official PDF archived in the inbox (2026-11-06)
            has = conn.execute("SELECT (pdf_data IS NOT NULL OR COALESCE(pdf_r2_key,'')<>'' OR authority_doc_id IS NOT NULL) "
                               "AS f FROM pg_news WHERE id = ?", (nid,)).fetchone()['f']
            ib = conn.execute("SELECT pdf_data, COALESCE(pdf_r2_key,'') AS r2, COALESCE(pdf_name,'') AS name "
                              "FROM pg_news_inbox WHERE id = ?", (iid,)).fetchone()
            if has:
                return jsonify({'ok': False, 'error': 'this news already has a file — not replaced'}), 400
            if not ib or not (ib['pdf_data'] or ib['r2']):
                return jsonify({'ok': False, 'error': 'that inbox item has no stored PDF'}), 400
            _attach_to_news(conn, nid, bytes(ib['pdf_data']) if ib['pdf_data'] else None, ib['r2'], ib['name'])
            conn.execute("INSERT INTO pg_news_edit_log (news_id, field, old_text, new_text, edited_by) "
                         "VALUES (?,?,?,?,?)", (nid, 'pdf', '', f'attached inbox {iid} ({ib["name"]})', who))
            conn.commit()
            changed.append('pdf')
        # authority REISSUED a corrected notice (KEA 19-11-2026: first copy misprinted as December) — founder
        # 2026-11-19: fix the post's date and point it at the corrected file. Both files stay archived; the old one is
        # only unlinked from this news. Never sends email / WhatsApp. Logged like every other edit.
        # set_state 'Jammu and Kashmir' → re-scope a post that went out as All India by mistake (the J&K '&' spelling
        # bug, founder 2026-11-20). State must be one of the canonical states; never emails / WhatsApps; logged.
        # set_source_url: replace the post's "Official notice" link when the authority removed the file it pointed to
        # (CENTAC re-uploaded #428's notice 2026-11-23 → old Drive link 404). http(s) only; logged; never emails.
        su = d.get('set_source_url')
        if su is not None:
            su = str(su).strip()
            if not su.startswith(('https://', 'http://')) or len(su) > 500 or any(c.isspace() for c in su):
                return jsonify({'ok': False, 'error': 'set_source_url must be one http(s) link'}), 400
            old = conn.execute("SELECT COALESCE(source_url,'') AS u FROM pg_news WHERE id = ?", (nid,)).fetchone()['u']
            if old != su:
                conn.execute("UPDATE pg_news SET source_url = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (su, nid))
                conn.execute("INSERT INTO pg_news_edit_log (news_id, field, old_text, new_text, edited_by) VALUES (?,?,?,?,?)",
                             (nid, 'source_url', old, su, who))
                changed.append('source_url')
        ss = str(d.get('set_state') or '').strip()
        if ss:
            from pg_admin.routes.users_admin import _canonical_states
            if ss not in _canonical_states():
                return jsonify({'ok': False, 'error': f'unknown state {ss!r}'}), 400
            old = conn.execute("SELECT scope, COALESCE(state,'') AS state, COALESCE(body_label,'') AS bl FROM pg_news "
                               "WHERE id = ?", (nid,)).fetchone()
            conn.execute("UPDATE pg_news SET scope = 'state', state = ?, body_label = ?, updated_at = CURRENT_TIMESTAMP "
                         "WHERE id = ?", (ss, ss, nid))
            conn.execute("INSERT INTO pg_news_edit_log (news_id, field, old_text, new_text, edited_by) VALUES (?,?,?,?,?)",
                         (nid, 'scope', f"{old['scope']}|{old['state']}|{old['bl']}", f'state|{ss}|{ss}', who))
            changed.append('scope')
        sd = str(d.get('set_date') or '').strip()
        if sd:
            from datetime import datetime as _dt
            try:
                pub = _dt.strptime(sd, '%Y-%m-%d')
            except ValueError:
                return jsonify({'ok': False, 'error': 'set_date must be YYYY-MM-DD'}), 400
            old = conn.execute("SELECT published_at FROM pg_news WHERE id = ?", (nid,)).fetchone()['published_at']
            conn.execute("UPDATE pg_news SET published_at = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (pub, nid))
            conn.execute("INSERT INTO pg_news_edit_log (news_id, field, old_text, new_text, edited_by) VALUES (?,?,?,?,?)",
                         (nid, 'published_at', str(old or ''), sd, who))
            changed.append('published_at')
        # key_dates_replace {"2026-12-21": "2026-11-21", …}: swap exact date values inside this post's "Important
        # dates" (key_dates JSON) only — the calendar is fixed separately, nothing else changes (2026-11-19)
        kdr = d.get('key_dates_replace') or {}
        if kdr:
            import re as _re
            if not all(_re.match(r'^\d{4}-\d{2}-\d{2}$', str(a)) and _re.match(r'^\d{4}-\d{2}-\d{2}$', str(b))
                       for a, b in kdr.items()):
                return jsonify({'ok': False, 'error': 'key_dates_replace needs {"YYYY-MM-DD": "YYYY-MM-DD"}'}), 400
            raw = conn.execute("SELECT COALESCE(key_dates,'') AS k FROM pg_news WHERE id = ?", (nid,)).fetchone()['k']
            try:
                kd = json.loads(raw or '{}') or {}
            except Exception:
                return jsonify({'ok': False, 'error': 'key_dates is not readable'}), 400
            hits = 0
            for ent in kd.values():
                if isinstance(ent, dict) and ent.get('date') in kdr:
                    ent['date'] = kdr[ent['date']]; hits += 1
            if not hits:
                return jsonify({'ok': False, 'error': 'none of those dates are in this post'}), 400
            conn.execute("UPDATE pg_news SET key_dates = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                         (json.dumps(kd), nid))
            conn.execute("INSERT INTO pg_news_edit_log (news_id, field, old_text, new_text, edited_by) VALUES (?,?,?,?,?)",
                         (nid, 'key_dates', raw, json.dumps(kd), who))
            changed.append('key_dates')
        rid = int(d.get('replace_with_inbox_id') or 0)
        if rid:
            from pg_admin.data.auto_docs import doc_for_inbox
            doc = doc_for_inbox(conn, rid)
            if not doc:
                return jsonify({'ok': False, 'error': 'that inbox item has no filed document to link'}), 400
            old = conn.execute("SELECT authority_doc_id, COALESCE(pdf_name,'') AS n, (pdf_data IS NOT NULL) AS blob, "
                               "COALESCE(pdf_r2_key,'') AS r2 FROM pg_news WHERE id = ?", (nid,)).fetchone()
            nm = (d.get('pdf_name') or '').strip()[:200] or old['n'] or 'notice.pdf'
            # a file stored ON the news row (blob / r2) is served before the linked document; swapping would mean
            # removing that copy, so refuse and leave it to the admin form (nothing is ever deleted here)
            if old['blob'] or old['r2']:
                return jsonify({'ok': False, 'error': 'this news holds its own file copy — use the News admin form'}), 400
            conn.execute("UPDATE pg_news SET authority_doc_id = ?, pdf_name = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                         (doc, nm, nid))
            conn.execute("UPDATE pg_authority_docs SET is_published = TRUE, review_pending = FALSE WHERE id = ?", (doc,))
            conn.execute("INSERT INTO pg_news_edit_log (news_id, field, old_text, new_text, edited_by) VALUES (?,?,?,?,?)",
                         (nid, 'pdf', f"doc {old['authority_doc_id']} blob={bool(old['blob'])} r2={old['r2']}",
                          f'doc {doc} (inbox {rid}, reissued)', who))
            changed.append('pdf')
        if changed and not [f for f in changed if f not in ('pdf', 'published_at', 'key_dates', 'scope', 'source_url')]:
            conn.commit()
            return jsonify({'ok': True, 'changed': changed})
        if not changed:
            return jsonify({'ok': True, 'changed': []})
        for f in [f for f in changed if f not in ('pdf', 'published_at', 'key_dates', 'scope', 'source_url')]:
            conn.execute(f"UPDATE pg_news SET {f} = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (new[f], nid))
            conn.execute("INSERT INTO pg_news_edit_log (news_id, field, old_text, new_text, edited_by) "
                         "VALUES (?,?,?,?,?)", (nid, f, cur[f], new[f], who))
        conn.commit()
        return jsonify({'ok': True, 'changed': changed})
    except Exception as e:
        conn.rollback()
        logging.error("api_news_edit: %s", e)
        return jsonify({'ok': False, 'error': str(e)[:200]}), 500
    finally:
        conn.close()
