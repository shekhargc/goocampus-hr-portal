# News, documents & the counselling calendar

← [Index](README.md). The Mac side of this flow (schedules, commands) is in [mac-routines](mac-routines.md).

Doctors use goocampus.in so they never miss a counselling deadline. Three linked things make that work:
- **news**: short announcements;
- **documents**: the official files, stored once and never lost;
- **the calendar**: every round's dates per authority, which drives the stage tracker and reminders.

---

## 1. News Inbox (scraper → review → publish)

**What & why.** Official notices are picked up automatically from all authority websites, drafted by AI on the
founder's Claude subscription, and **reviewed by a human before anything is published**. Nothing auto-publishes.

**Who uses it.** The Mac fetcher (automatic); the founder/admin reviews and publishes.

```mermaid
flowchart TD
    S["Mac: newsfetch.py scan<br/>(every 3 h, 7 AM–10 PM IST)"] --> K["GET /api/pg/news-inbox/known<br/>(what the portal already has + need_pdf/redraft lists)"]
    K --> N{New notice in this season?}
    N -- no --> X[stop]
    N -- yes --> D["Claude reads the PDF (scanned → page images)<br/>writes draft per DRAFTING.md:<br/>heading, summary, article, key dates,<br/>calendar events, document category"]
    D --> P["newsfetch.py push → POST /api/pg/news-inbox/ingest"]
    P --> IB[(pg_news_inbox)]
    IB --> AD["auto_docs.file_from_inbox<br/>PDF filed to authority Documents (hidden, waiting)"]
    IB --> CAL["calendar.sync_from_inbox<br/>events merged into pg_counselling_events"]
    IB --> R["Admin reviews /admin/pg/news-inbox<br/>(⚠ looks similar, date warnings, reviewer note)"]
    R -->|Add to News| NF["/admin/pg/news form prefilled"]
    R -->|Re-draft| RQ["redraft queued → Mac re-drafts within ~10 min"]
    R -->|Dismiss| DS[dismissed (bulk possible)]
    NF --> PUB[(pg_news published)] --> OUT["Website news + email + WhatsApp"]
```

- **Code:**
  - `pg_admin/news_scraper.py`: `SOURCES` registry, readers, `in_season`, `SEASON_FROM`, `fetch_pdf`.
  - `pg_admin/news_readers_states.py`: per-site readers (`DISPATCH`).
  - `pg_admin/routes/api_news_ingest.py` and `pg_admin/routes/news_inbox_admin.py`.
  - `pg_admin/data/date_check.py`: dates in the text vs the dates found.
  - `pg_admin/ai_redraft.py`: instant server re-draft. It is dormant unless `ANTHROPIC_API_KEY` is set.
- **Admin:**
  - `/admin/pg/news-inbox`: New / Documents-only / Posted / Dismissed, authority tabs, Check now, bulk dismiss.
  - `/admin/pg/news-coverage`: per source, read OK / error / stale for 26 h+, last notice, date warnings.
  - `/admin/pg/diag/news-key`: key fingerprint check.
- **Mac-facing APIs (X-News-Key):**
  - `/api/pg/news-inbox/known`, `/ingest`, `/heartbeat`, `/redraft-queue`.
  - `/stored-pdf`, `/upload-url` (R2 for big files), `/snapshot` (web-page prints).
  - `/undated` + `/set-date`, `/hold`, `/review`.
  - `/status?authority=`: a read-only view of the inbox, calendar, docs and news.
  - `/api/pg/news/edit`: fix the text of posted news; logged in `pg_news_edit_log`, never emails.
- **Tables:** `pg_news_inbox`, `pg_news_scrape_runs`.
- **Season rule:** every notice of the **current season** is news, however old. `SEASON_FROM = 2026-07-01`.
  **Bump it each year.** Titles naming only past years are set aside.
- **Server-side scraping is OFF.** `start_scheduler()` runs only when env `NEWS_SERVER_FETCH=1`, because
  government sites block Render's IP. Fetching happens on the Mac. `PG_INDIA_PROXY` exists for a future India
  proxy.

### What becomes news vs document-only (founder 2026-10-22)

| Type | News? | Document? |
|---|---|---|
| Schedules, registration/choice-filling notices, extensions, holds | ✅ | ✅ (if a file) |
| Seat matrices, fee structures, allotment results | ✅ short news | ✅ |
| Merit lists, eligible lists, vacancy lists, forms, split copies | ❌ | ✅ |

### Drafting & review rules (also in `tools/news_fetcher/DRAFTING.md`)

1. **Re-read the PDF.** Never draft from a link title.
   - A PDF that arrives late automatically sets `redraft_requested`.
   - Scanned PDFs are read as page images (`newsfetch.py text <id>` saves them to `~/goocampus-news/img/`).
   - A draft saying "PDF not downloaded" is not final.
2. **No fee amounts** in public news, summaries, headings, schedule tables or calendar labels. Point to "the Fees
   section after logging in". Process charges a candidate must pay to take part (registration fee, security
   deposit) may stay.
3. **Final-result status:** when an authority declares a round's result final, re-post that round as `final`. This
   is routine and needs no ask.
4. **Date self-check:** every date in the PDF must land on the right round + step + time. Reuse an existing calendar
   step's exact round/event names, or duplicates appear.
5. A changed re-upload = an **update** that names the change. Only identical files are duplicates. An earlier
   version is superseded.
6. Reviewer remarks go only in `review_note`, never in doctor-facing text.
7. **Not read yet = cannot publish.** The form refuses undrafted notices.
8. Routine wording fixes are done directly via `/api/pg/news/edit`. They are not handed back to the founder as
   to-dos.

## 2. News publishing & emails

- **Admin:** `/admin/pg/news`, the post form with these fields:
  - Counselling Authority (`__all__` = MCC/all-India, or `state:<State>`);
  - heading, summary, body;
  - key dates, schedule table, official link, PDF or linked document;
  - bulletin tick, which makes the PDF the authority's main brochure (max 3 labelled mains).
  - It also has Edit, soft delete + restore, and permanent delete (purge).
- **Website APIs:**
  - `/api/pg/news?scope=mcc|home|others`, token-aware: home + followed states.
  - `/api/pg/news/<id>/pdf` (locked), `/api/pg/news/deadlines`, `/api/pg/news/states`.
  - `/api/pg/news/follows` (GET/POST/DELETE).
  - RIMS Imphal news reaches all the North-East states it covers.
- **Emails** (`pg_admin/news_email.py`, `pg_admin/news_digest.py`):
  - Doctors' audience: all | state | none, plus a separate **"also team members"** tick. The team gets the news
    email only when ticked.
  - "⚡ Send now" (single blast) or "📬 Add to the combined email". The combined email goes only when someone
    presses **Send combined email now**, with one email per person.
  - Subject leads with the nearest closing date. Free doctors see an upgrade banner.
  - The ✉️ Test button sends the free + paid views to one address. **Never test by posting dummy news, because
    the DB is shared.**
  - Resend limit is 2/sec (0.4 s sleep). Sends run in a background thread.
  - Tables: `pg_news`, `pg_news_follows`, `pg_news_digest_batches`, `pg_news_edit_log`.
- **WhatsApp** rides with the news email ([doctors-and-plans §9](doctors-and-plans.md#9-whatsapp-messages)).

## 3. Authority sections (35 authorities)

- **Registry:** `pg_admin/authorities.py`, `AUTHORITIES` (code, name, state, homepage, kind). Codes are stable
  and are **never renumbered or reused**.
  - There are 35 active authorities. `ggsipu` (Delhi) is in `REMOVED`, because MCC counsels all of Delhi.
  - `rims_imphal` covers the NE states through `covers_states`.
  - **Names come from code**, so renaming an authority needs a code push.
  - The same 35 codes are in `~/goocampus-news/routine/codes.json`.
- **North-East map:** Assam = own DME. Tripura/Manipur/Mizoram/Arunachal = own body + RIMS.
  Meghalaya/Nagaland/Sikkim = RIMS only. MCC applies to everyone.
- **Admin:**
  - `/admin/pg/authorities?code=<code>`: documents by category, a waiting box for AI-filed docs (Publish /
    Publish all / Remove), main brochures and "📰 Post as news & email".
  - `/admin/pg/authority-docs/<id>/file`.
- **Website APIs:**
  - `/api/pg/authorities` (`?all=1`): authorities with content, per-item `locked` for free doctors.
  - `/api/pg/authority/<code>`: `document_groups`, news, seat matrix, `main_brochures`.
  - `/api/pg/authority-docs/<id>/file` (locked).
- **Categories (`DOC_CATEGORIES`):** brochure, registration, formats_annexures, fee_structure, seat_matrix,
  merit_list, results, other. A doc may be a file, a typed list (`body_text`, e.g. registration checklists) or
  both.
- **Table:** `pg_authority_docs`.

## 4. Documents: store once, archive everything, lock files

```mermaid
flowchart LR
    IN[Inbox PDF / web page] --> SAME{"same bytes already stored?<br/>(sha256 per authority)"}
    SAME -- yes --> LINK["link only<br/>(pdf_doc_id, no copy)"]
    SAME -- no --> DOC["pg_authority_docs<br/>(BYTEA, or R2 if &gt; 20 MB)"]
    DOC --> VIS{news-worthy?}
    VIS -- yes --> WAIT[waiting to publish] --> PUBD[published]
    VIS -- no --> ARC["archive_only (hidden)"]
    DOC --> BK["R2 backup<br/>archive/&lt;season&gt;/&lt;authority&gt;/&lt;category&gt;/…"]
    PUBD --> NEWS["News links to the doc<br/>(pg_news.authority_doc_id)"]
```

- **Founder rules:** every PDF from every authority is kept in our storage, whatever its size, because authority
  sites delete files later. **Never delete.** Deleting an in-use or auto-fetched doc turns it into `archive_only`.
  Revised versions are separate files and are all kept.
- **Code:**
  - `pg_admin/data/auto_docs.py`: `file_from_inbox`, `file_safely`, `release_inbox_copy`, `doc_for_inbox`.
  - `pg_admin/data/archive.py`: `sync_backups`, `kick_sync`, `archive_seen`, `archive_snapshot`.
  - `pg_admin/data/big_files.py`: R2 keys, signed redirects, `serve_authority_doc`.
  - `pg_admin/data/main_brochures.py`.
- **Admin:** `/admin/pg/archive` (filters, ZIP built in the background to R2 `exports/archive/`, Back up now).
  API: `POST /api/pg/archive/backfill`, `GET /api/pg/archive/status` (X-News-Key).
- **Doc → news, single file** (2026-10-22): "Post as news & email" on a document opens the news form. The news
  **points to** the stored document and never copies it. A cleanup of old duplicate copies is **pending founder
  OK**.
- **File lock** (since 2026-10-16): `/api/pg/seat-matrix/pdf`, `/api/pg/news/<id>/pdf`,
  `/api/pg/authority-docs/<id>/file` and `/api/pg/neetpg-pdfs/<id>/file` need **X-PG-Key**
  (`file_key_block()`).
  - The website streams them through its own login-checked routes, so forwarded links don't open for outsiders.
  - **Emergency switch:** Render env `PG_FILES_PUBLIC=1` makes them public with no deploy.
  - **Any new doctor file endpoint must use `file_key_block()`.**
  - Kept public on purpose: news article text (SEO), registration checklists, seat-matrix summaries, dates.
- **R2:** bucket shared by staging + live ([Cloudflare R2 notes in DEPLOY](../DEPLOY.md)).

## 5. Counselling calendar, stage tracker & reminders

**What & why.** One row per authority × round × step (registration, choice filling, result, reporting…). It feeds
the website's stage tracker, round tabs, "upcoming deadlines", the dates page and reminder emails.

```mermaid
flowchart TD
    A["AI draft events<br/>(sync_from_inbox, once per draft)"] --> M["merge_events<br/>key = authority + round + event (+label for 'other')<br/>(+ side tag: In-service / MQ / NRI / All India seats)"]
    B["Dates typed in the news form<br/>(apply_news_dates)"] --> M
    C["Manual edit /admin/pg/calendar<br/>or POST /api/pg/calendar/fix"] --> M
    M --> T[(pg_counselling_events + pg_counselling_event_log)]
    T --> S["/api/pg/counselling-status<br/>(rounds → steps done/live/upcoming, on_hold,<br/>next_deadline, headline; ?template=1 = full flow with 'dates awaited')"]
    T --> CAL["/api/pg/calendar · /api/pg/news/deadlines"]
    T --> REM["deadline_reminders.py — 8 AM IST digest<br/>(OFF by default, live only)"]
```

- **Code:** `pg_admin/data/calendar.py` (`merge_events`, `side_tag`, `clean_events`, `duplicate_steps`,
  `apply_news_dates`, `norm_round`), `pg_admin/routes/calendar_admin.py`, `pg_admin/routes/api_news.py`
  (`counselling_status`), `pg_admin/deadline_reminders.py`.
- **Admin:**
  - `/admin/pg/calendar`: edit/add; remove = soft (`is_active` false), using FORM data, not JSON.
  - Tidy duplicates; "news dates not in calendar yet".
  - Reminders toggle + preview.
- **Merge rules:**
  - Same dates → unchanged.
  - A newer-or-equal notice with different dates → update in place, with a "Date changed — was …" tag.
  - An older notice → skipped.
  - Manual / hidden rows change only for a strictly newer notice.
- **Status rules:**
  - A step label containing **"on hold"** marks the step and round on hold, and later steps "subject to hold".
  - A step whose source notice is newer than the hold is firm.
  - "Completed" needs the final round's (Mop-up/Stray) allotment.
  - A round with a loaded result list gets its result step marked done.
- **Gotchas (all seen in 2026):**
  - A second notice with the **same event type** (e.g. MQ vs CQ choice filling, PIN vs tuition payment)
    overwrites the first. Give side lists event `other` with their own label, or rely on `side_tag`.
  - An extension giving only an end date loses the range. Fix via `calendar/fix` to the old range, then the new
    one. `clear_revised:1` drops a stale "Date changed" tag.
  - `calendar/fix` **without an id** links `news_id` to every row with the same round+event+start. Prefer fixing
    by id.
  - `ensure_calendar_table()` COMMITs. Never call it inside a savepoint.
  - **Calendar `note` is public** on the website. Write it for doctors: no internal references, no fee amounts.

## 6. Doc/news coverage audit

- **2026-12-02:** whole sections had been missed (Bihar home page, UP ticker, Haryana JSON feed, J&K second page,
  and others). Fixed with `extra_postback_pages`, `extra_json_feeds` and `_merge_pages`.
- **Re-audit every source at each season start:** official site vs `/known`.
- **Same-URL re-issues** (e.g. a KEA PDF replaced at the same address) are **not detected yet**. Compare the sha
  by hand when a notice looks wrong.

## Dated history (this area)

- 2026-09-30 news + seat matrix.
- 2026-10-05 news scopes.
- 2026-10-06 authority sections + news email.
- 2026-10-08/09 inbox + Mac fetcher + AI drafts + calendar.
- 2026-10-13 all 35 sources, auto-filed docs, merge rules.
- 2026-10-16 file lock.
- 2026-10-17 R2 for big PDFs + hold-until-PDF.
- 2026-10-22 schedule every 3 h, coverage page, Document Archive, single-file news.
- 2026-10-27 team-only email tick.
- 2026-11-03 combined email.
- 2026-11-18 on-hold flag.
- 2026-11-26 no fees in news.
- 2026-11-29 side tags.
- 2026-12-02 coverage audit.
- 2026-12-08 hold firmness + public notes.
