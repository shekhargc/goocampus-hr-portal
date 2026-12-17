# goocampus.in — NEET-PG platform: back end & data pipeline (handover)

> **Who this is for:** a new team taking over the goocampus.in NEET-PG platform without Claude.
> Read this page first, then the area page you need. Everything here was checked against the code on
> **2026-12-17**. Anything marked **"to verify"** was not confirmed in code.

## The one-paragraph version

**goocampus.in** is the public website and doctor dashboard for Indian doctors going through NEET-PG
counselling. It is a Next.js site that **holds no data**. All data, all admin screens and all APIs live in the
**Flask portal** (`goocampus.org`, repo `goocampus-portal`), mostly in the **`pg_admin/`** module. The team runs it
from **goocampus.org → "goocampus.in Admin"** (`/admin/pg/*`). A third piece runs on the **founder's Mac**. It
fetches official notices from 35 counselling-authority websites (they block cloud servers) and reads the official
PDFs (seat matrices, results, merit lists, fees). It then posts them into the portal through key-protected APIs.

## The 3 systems

```mermaid
flowchart LR
    subgraph WEB["① goocampus.in — Next.js on Render (repo goocampus-pg)"]
      PUB["Public pages<br/>news · results · seat matrix · dates"]
      DASH["Doctor dashboard<br/>predictor · choice lists · My Allotments"]
      DESKUI["Counselling Desk<br/>(team login on the same site)"]
      REVAL["/api/revalidate<br/>(page cache refresh)"]
    end
    subgraph ORG["② goocampus.org — Flask portal (repo goocampus-portal)"]
      API["/api/pg/* service APIs<br/>X-PG-Key (+ doctor Bearer token)"]
      INGEST["Loader APIs<br/>X-News-Key"]
      ADMIN["/admin/pg/* — goocampus.in Admin<br/>(team, signed in)"]
      DB[("Postgres — pg_* tables<br/>shared by LIVE + STAGING")]
      R2[("Cloudflare R2<br/>big PDFs · archive · photos")]
      JOBS["Background jobs (live only)<br/>WhatsApp sweep · reminders · email sends"]
    end
    subgraph MAC["③ Founder's Mac (Indian IP)"]
      FETCH["News fetcher<br/>tools/news_fetcher/newsfetch.py<br/>+ Claude scheduled tasks"]
      LOAD["PDF readers / loaders<br/>tools/results · seat_matrix · merit_lists"]
      AUDIT["~/goocampus-news/routine<br/>snapshot.py · linkcheck.py · helpers"]
    end
    GOV["35 authority websites<br/>MCC + state bodies"]

    PUB & DASH & DESKUI -->|server-side fetch| API
    API --> DB
    ADMIN --> DB
    INGEST --> DB
    DB --- R2
    JOBS --> DB
    ADMIN -. "after a data change<br/>(site_refresh.py)" .-> REVAL
    INGEST -. same .-> REVAL
    GOV -->|scraped from India| FETCH
    FETCH -->|notices + AI drafts + PDFs| INGEST
    LOAD -->|rows| INGEST
    AUDIT -->|read-only checks| INGEST
```

**Keys (names only, values live in Render env / `~/.goocampus/news_ingest.json`):**

| Header / env var | Who sends it | Unlocks |
|---|---|---|
| `X-PG-Key` = portal env `PG_API_KEY` (website calls its copy `PORTAL_API_KEY`) | goocampus.in server | every `/api/pg/*` read API + document files |
| `Authorization: Bearer <token>` | goocampus.in, for a signed-in doctor | doctor-specific APIs (profile, choice lists, My Allotments…) |
| `X-News-Key` = portal env `NEWS_INGEST_KEY` | Mac tools only | inbox ingest, results/seat-matrix/merit/fee loads, calendar fix, news edit, audits |
| `X-Revalidate-Key` = portal env `SITE_REVALIDATE_KEY` (+ `SITE_REVALIDATE_URL`) | portal → website | instant page refresh after data changes |

## Pages in this folder

| Page | What it covers |
|---|---|
| [doctors-and-plans.md](doctors-and-plans.md) | Sign-up/OTP, profile rules, Registered Doctors admin + categories, profile sync/history, plans/features/entitlements/coupons, Razorpay, PGCP packages + instalments, follow-ups CRM, WhatsApp, analytics, doctor feedback |
| [counselling-data.md](counselling-data.md) | College master, 2025 cut-offs + rank bridge, predictor, seat matrices, 2026 fees, results + My Allotments, DNB, rankings, **the load pipeline** |
| [news-documents-calendar.md](news-documents-calendar.md) | News Inbox + drafting rules, documents + archive + R2 + file lock, counselling calendar/tracker, 35 authority sections, news emails |
| [desk-events-mentors.md](desk-events-mentors.md) | Counselling Desk, choice sets, recommended lists, events/tickets, mentors + session requests, Management/NRI inquiries |
| [mac-routines.md](mac-routines.md) | What runs on the Mac, schedules, how to run by hand, audits, backups, the result-day checklist |
| [data-model.md](data-model.md) | Every main `pg_*` table in one line |
| [website.md](website.md) | The website itself: Next.js stack, routes, rendering/caching, SEO, how it calls the portal, design system, gotchas, screenshots |
| [website-flows.md](website-flows.md) | Flowcharts: login, NEET-PG dashboard, International dashboard, lead capture, events, mentor booking, Mgmt/NRI |
| [../sections/international-pathways.md](../sections/international-pathways.md) | International Pathways (abroad countries, guides, costs, conferences) |

**Related docs (not rewritten here):**
[international-pathways](../sections/international-pathways.md) (abroad pathways, e-books, career file) ·
[paid-sessions](../sections/paid-sessions.md) (₹4,999 one-to-one session) ·
[mock-tests](../sections/mock-tests.md) (exam engine) · [DEPLOY](../DEPLOY.md) · [MAP](../MAP.md).

## Ground rules every new team member must know

1. **Staging and live share ONE database.** Anything you load or click on staging is live data at once.
   Test with read-only tools or the "Test" buttons (one address / one phone), never by posting dummy content.
2. **Never delete.** Every downloaded counselling file is kept (Mac + R2). Data rows are hidden
   (`is_active=0`, `superseded=1`, `archive_only`, soft-delete), not removed. Ask the founder before any deletion.
3. **Never change old data.** Read it, show the change, get a yes, then apply. 2025 cut-offs (`pg_cutoffs`) are
   never edited by 2026 work.
4. **No candidate names in the database, chat, Excel or screens.** Readers drop names/roll numbers as they read.
   Roll numbers are kept only in the NBEMS master result and merit-list rank bridge.
5. **Deploy cadence:** build on `develop` → staging → promote to `main` (live) only with the founder's OK; trigger
   the Render deploy hook after pushing (auto-deploy is flaky). See [DEPLOY](../DEPLOY.md).
6. **Routine data loads (results, seat matrices, vacancy lists, merit lists) need no permission.** They are the
   job. Code pushes, emails/WhatsApp blasts and deletions do need it.
7. **After every load:** audit (snapshot before/after), make the site refresh, and tell the website team
   what went live ([mac-routines](mac-routines.md)).

## Where the code is

| Area | Files |
|---|---|
| Route registration (every URL) | `pg_admin/__init__.py` (`register_pg_admin`) — start here |
| Shared API helpers | `pg_admin/routes/api.py` (`_authorized`, `file_key_block`, `_pg_user_by_token`, `smart_name_clause`, `PG_PROFILE_BLUEPRINT`) |
| Table DDL | `pg_admin/data/*_tables.py` + `ensure_*` functions in the feature modules |
| Admin templates | `pg_admin/templates/pg_admin/*.html` (sidebar: `pg_admin_base.html`) |
| Website lead form → CRM | `app.py` `api_pg_lead` (`POST /api/pg/lead`, ~L42474) |
| Mac tools | `tools/news_fetcher/`, `tools/results/`, `tools/seat_matrix/`, `tools/merit_lists/` (each has a README) |
| Mac routine helpers | `~/goocampus-news/routine/` (not in git) |

**Access:** almost every `/admin/pg/*` page is **true-admin only**, checked inside the view. Only Registered
Doctors, Events, Management/NRI Inquiries and Doctor Feedback can be granted to staff (Access Master →
`goocampus_in`).

## Big dated milestones

| Date | What went live |
|---|---|
| 2026-07-20/24 | Website lead form → CRM; `pg_admin` module; WhatsApp OTP login for doctors |
| 2026-07-29 → 08-04 | Plans, coupons, entitlements; profile sync; Razorpay checkout |
| 2026-08-12/13 | College DB + predictor + favourites; mentor directory |
| 2026-09-18 → 09-30 | Unified college master; PGCP plans/gating/choice lists; GST at checkout; seat matrix + news |
| 2026-10-06 → 10-22 | 35 authority sections; News Inbox + Mac fetcher (all states); calendar/tracker; Document Archive; Desk; rankings |
| 2026-10-24 → 11-30 | 2026 results per round, name memory, My Allotments, rank bridge, Round 2/3, clean college names |
| 2026-11-12 → 12-10 | 2026-27 fee store (20 authorities); WhatsApp nudges/news; profile history; snapshot audit |
| 2026-12-02 | DNB closing ranks section; fetcher coverage audit |
