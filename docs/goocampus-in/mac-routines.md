# Mac-side routines, audits, backups & the season workflow

← [Index](README.md)

**Why a Mac at all?** Government counselling sites (MCC, KEA and others) block cloud/datacenter IP addresses, so
the Render server cannot fetch them. The founder's Mac has an Indian IP and does the fetching. It also does the
heavy PDF reading (PyMuPDF, page images). The portal only receives clean rows through key-protected APIs.

> **If the Mac is off or asleep, nothing new is fetched.** Before the 2026-11 lid-closed incidents, runs silently
> stopped. The Claude app must be open and the Mac awake (keep-awake setting ON).

---

## 1. What runs, where, when

| Job | Where | Schedule | What it does |
|---|---|---|---|
| **goocampus-news-fetch** (Claude scheduled task) | Mac, Claude app | **07:00, 10:00, 13:00, 16:00, 19:00, 22:00 IST** daily (cron `0 7,10,13,16,19,22 * * *`) | `newsfetch.py scan` → Claude drafts each new notice per `DRAFTING.md` → `newsfetch.py push` |
| goocampus-news-fetch-evening | Mac | 18:30 — **disabled** since 2026-10-22 | (old 6:30 PM run) |
| **goocampus-redraft-check** | Mac, Claude app | every 10 min, 07:05–22:55 | `newsfetch.py queue`; if the team pressed Re-draft, re-reads those PDFs and sends fresh drafts |
| WhatsApp sweep | portal (live service only) | every 10 min + 14:00 UTC evening run | welcome / reminder / enquiry / held news WhatsApps (`pg_admin/wa_nudges.py`) |
| Deadline reminders | portal (live only) | 08:00 IST | digest email of today's/closing deadlines — **OFF unless switched on** (`pg_admin/deadline_reminders.py`) |
| R2 archive backup | portal | after each filing / page visit / "Back up now" | `pg_admin/data/archive.py` `kick_sync` |
| Server-side news scrape | portal | 10:00/13:00/18:30/23:00 — **OFF** unless env `NEWS_SERVER_FETCH=1` | not used (sites block Render) |

Other scheduled tasks on the same Mac belong to other projects (12thplus/JoSAA/CLAT archives, jobs document
pre-check). Leave them alone.

**Scheduled-task prompts** live in `~/.claude/scheduled-tasks/<task>/SKILL.md`. They contain **strict command
rules**: only `scan` / `text` / `push` / `queue`, one per call.
- An improvised command triggers a permission prompt nobody answers. That run hangs as "running", and **every
  later run is skipped** until someone presses **Stop** on it.
- A narrow allow-list for these commands is in `/Users/Santosh/Desktop/Claude Code/.claude/settings.local.json`.
- Check run health with the app's scheduled-task run list (last run time / status). Don't assume runs happened.

## 2. The news fetcher (`tools/news_fetcher/`)

```mermaid
flowchart LR
    A["newsfetch.py scan"] --> B["reads every SOURCES entry<br/>(pg_admin/news_scraper.py + news_readers_states.py)"]
    B --> C["GET /known from portal"]
    C --> D["new notices + PDFs → ~/goocampus-news/pending.json, pdf/"]
    D --> E["Claude: newsfetch.py text &lt;id&gt; [a] [b]<br/>(scanned → ~/goocampus-news/img/*.png)"]
    E --> F["draft JSON → ~/goocampus-news/drafts/&lt;id&gt;.json"]
    F --> G["newsfetch.py push → /ingest"]
    G --> H["also: missing PDFs retried, web-page snapshots<br/>(headless Chrome) → /snapshot"]
```

- **Config:** `~/.goocampus/news_ingest.json` = `{portal, key}`. The key equals Render env `NEWS_INGEST_KEY`.
  **Never commit or paste it.** Every Mac tool reads this file.
- **Commands** (run from the portal folder):
  `./venv/bin/python tools/news_fetcher/newsfetch.py scan | push | queue | text <inbox id> [first] [last]`.
- **Drafting rules:** `tools/news_fetcher/DRAFTING.md` (fees, dates self-check, categories, events, re-draft from
  the PDF). Summary in [news-documents-calendar](news-documents-calendar.md#drafting--review-rules-also-in-toolsnews_fetcherdraftingmd).
- **The Mac runs local repo code.** A reader fix works for scheduled fetches **before** any push, but the server
  coverage page only reflects it after a push.
- **Abandoned:** `redraft_watch.sh` + `com.goocampus.redraft-watch.plist` (launchd watcher). macOS privacy (TCC)
  blocks background jobs from reading `~/Desktop`. It was replaced by the `goocampus-redraft-check` task. The plist
  is **not** installed in `~/Library/LaunchAgents` (checked 2026-12-17).

## 3. Loaders: PDF readers (`tools/results`, `tools/seat_matrix`, `tools/merit_lists`)

Each folder has a **README.md** with one section per authority: command, layout quirks, totals checked.
Run them with the **system Python** `/usr/bin/python3` (it has PyMuPDF; the venv does not).

| Folder | Reader output → API (X-News-Key) |
|---|---|
| `tools/results/<state>[_r2].py`, `mcc.py`, `mcc_r2.py` | rows → `POST /api/pg/results/ingest` (start / append / finish for big lists) |
| `tools/results/cutoff_excel.py` | closing-rank Excel for the team (Read me + MD-MS & Diploma + DNB; S.No first) |
| `tools/seat_matrix/<state>[_round2].py`, `common.py` | rows → `POST /api/pg/seat-matrix/ingest` |
| `tools/merit_lists/read_<code>.py` | rank pairs → `POST /api/pg/state-merit/ingest` |
| fees (scratch scripts, per-authority JSON) | → `POST /api/pg/fees/import` |

Posting scripts were mostly one-off helpers (e.g. `~/goocampus-news/routine/post_1129.py`). Copy the pattern:
read the key file, POST JSON, chunk big lists.

## 4. Routine helpers (`~/goocampus-news/routine/` — not in git)

| Script | Use |
|---|---|
| `fetch_all.py <dir>` | pulls `/api/pg/news-inbox/status` for all 35 authorities (`codes.json`) → `all_status.json` (`fetch_all_staging.py` = same via staging) |
| `new_since.py <all_status.json> <inbox_id> <doc_id> <news_id>` | lists inbox / docs / news newer than the last ids you handled, plus unposted items |
| `dl.py <dir> <id…>` | downloads stored inbox PDFs (prints sha256) |
| `news_get.py <id…>` | prints a posted news item's heading + body |
| `getres.py <authority> <round> <out.json>` | dumps loaded results rows (staging dump route) |
| `smdump.py "<body>" <out.json>` | dumps one seat-matrix body |
| `linkcheck.py <dir> [min_id]` | checks every news page, stored PDF and official source link |
| `recheck_ids.py <id,id…>` | re-checks specific news links |
| `watch_in.sh` | polls goocampus.in every 30 s until it answers 200 (outage watch) |
| `audit/snapshot.py <name>` | **whole-pipeline snapshot + diff** (see below) |
| `audit/audit_results.py` | every results round: status vs printed remarks, fresh-but-same-seat, duplicate ranks |
| `audit/verify_all.py` | labels vs remarks, closing ranks recomputed, DNB kept out of MD/MS, unmatched colleges |
| dated folders (`1129`, `1210a`…) | working files of each routine day. **Keep them.** |

Note: several helpers call the **staging** URL `goocampus-hr-portal-staging.onrender.com` for the staging-only dump
routes. Staging shares the live database, so the data is the same.

## 5. Audits after every update (founder rule, 2026-12-10)

```mermaid
flowchart LR
    A["snapshot.py before_MMDD"] --> B[load / push / fix]
    B --> C["snapshot.py after_MMDD<br/>(diff vs newest earlier)"]
    C --> D{"VANISHED or DROPPED lines?"}
    D -- yes --> E[explain each one or fix]
    D -- no --> F["linkcheck.py for news"]
    E --> F --> G[report to founder: what changed, nothing else moved]
```

- `snapshot.py` covers seat-matrix bodies, results rounds, result analysis per round, 2025 cut-offs per authority,
  the fee store, rankings tabs, news/docs/calendar per authority and open inbox items. It takes about 2.5 min.
  Snapshots are saved in `routine/audit/snapshots/`.
- News counts must come from the full website feed. The status endpoint lists only the latest 60 posts, so counts
  "drop" falsely there.
- Dead official links are fixed through `/api/pg/news/edit` (`set_source_url`).

## 6. Backups & "never delete"

- **Every** counselling file downloaded or used locally must also be on the server/R2. That includes merit lists
  with names, mock and final allotments, every revised matrix, brochures and notices.
  - Check by sha256.
  - If a file is missing: `POST /api/pg/news-inbox/upload-url` → PUT the bytes → `POST /ingest` with status
    `seen` (archive-only).
- Local copies stay too: `~/goocampus-news/`, `~/goocampus-news-backups/`, `~/Downloads/PG_2026_merit_lists/`,
  `~/Downloads/PG_2026_fees_extraction/`, team Excels in `~/Downloads/`.
- **Never delete any file** (Downloads and scratch outputs included) without the founder's explicit OK.
  Identical-byte duplicates are simply not stored twice.
- **Candidate names** may exist inside kept source PDFs, but never in the DB, Excel, chat or screens. Never print
  raw text from name-bearing pages. Read page images if needed.

## 7. Result-day checklist (every allotment result, every round, MCC and states)

1. **Spot it:** inbox notice / calendar result date.
   - Fetch the PDF via `dl.py`, or download it and archive it to R2.
   - Run `snapshot.py before_MMDD`.
2. **Read:** run the authority's reader. Round 2+ needs the previous round (`--prev`).
   - It must reproduce the printed totals.
   - fresh / upgraded / retained counts must equal the PDF's remarks.
3. **Load:** `POST /api/pg/results/ingest`. Set the right `status` (provisional/final, as worded by the authority)
   and `revised:true` if it is a corrected re-issue. Chunk big lists.
4. **Match names:** **MD/MS rows with a blank institute must reach 0**. Use `/admin/pg/name-memory`. DNB-only
   names stay as printed.
5. **Seats left:**
   - Load the authority's official next-round **clear vacancy** list as its own seat-matrix body (`superseded=2`,
     `round_no`).
   - Never load the MCC virtual vacancy.
6. **Calendar & notices:**
   - Mark the result step via `/api/pg/calendar/fix` and set any court-hold notice via `/api/pg/results/notice`.
   - Re-post as `final` when the authority says final.
7. **Excel:** `tools/results/cutoff_excel.py <rows.json> ~/Downloads/<Authority>_NEET_PG_2026_Round<N>_Closing_Ranks.xlsx --title "…" [--prev …]`.
   S.No is the first column, and there is no "All allotments" sheet.
8. **Analyse:**
   - Counts by quota/category/status.
   - Closing-rank moves vs 2025 same round and vs our previous round.
   - Seats left and added seats.
9. **News:** draft the news + result email. **Emails/WhatsApp go only on the founder's OK.**
10. **Audit + refresh:**
    - Run `snapshot.py after_MMDD`.
    - Loads made through **staging** do not fire the site refresh, so wait for the 5-min cache or trigger a
      refresh.
    - Brief the website team and ask them to run their full front-end routine: banners, stepper, calendar, results
      pages and wording such as "provisional", "on hold" or "open".
11. **Fees:** if the allotment list prints fees, re-run that authority's fee cross-check
    ([counselling-data §5](counselling-data.md#5-2026-27-fees--the-fee-cross-check-rule)).

## 8. Season start / end checklist

- **New season:**
  - Bump `SEASON_FROM` in `pg_admin/news_scraper.py`.
  - Update per-year URLs in `SOURCES` (Kerala `/pgm<year>`, Chandigarh, HP, MH, RJ…).
  - Re-audit every source against its official site.
  - Load the new NBEMS master result and the merit lists.
  - Plan rounds R1 → R2 → R3 → stray together.
- **Before next season (founder, 2026-11-17):** fuller automation was parked for 2026. Revisit it in this order:
  in-portal checks/alerts → semi-automatic per-authority loaders with review → n8n only as glue.
- **Ideas still open:**
  - detect files re-issued at the same URL (re-hash recent PDFs);
  - an audit for "results loaded but no seat-matrix body";
  - a duplicate-copy clean-up (awaiting founder OK).

## Dated history

- 2026-10-08 Mac fetcher first run.
- 2026-10-14 permission-prompt freeze fixed with an allow-list.
- 2026-10-16 strict command rules; the founder chose to keep fetching on the Mac (not n8n/Render).
- 2026-10-22 every-3-hours schedule + redraft-check task.
- 2026-11-26 routine helpers moved to `~/goocampus-news/routine/` after the scratchpad was wiped.
- 2026-12-10 snapshot audit + linkcheck.
- 2026-12-11–14 the fetcher stopped because of a weekly usage limit (not switched off). Missed items were caught up
  on 12-14.
