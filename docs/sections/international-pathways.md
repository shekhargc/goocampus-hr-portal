# International Pathways (goocampus.in dashboard) — portal side

Last updated: **17 Dec 2026** (Level 2 LIVE: portal main aeb338e, website main 6c7bb3d).

A separate **International dashboard** inside goocampus.in, for Indian doctors going abroad:
UAE, Saudi Arabia, Australia, Qatar, Germany, Canada and USA (the UK is on the list but has no guide).
The portal (goocampus.org) owns all data, admin pages and APIs. The website (goocampus.in, Next.js, the
`goocampus-pg` repo) only renders screens. Both go live together.

## Who can see it (the switch)

| Setting (pg_kv) | Values | Effect |
|---|---|---|
| `intl_mode` | `pilot` (now) · `all` · `off` | pilot = only the numbers in `intl_pilot` (founder's test number) |
| `intl_pilot` | mobiles | who sees it in pilot mode |
| each guide's **Live** tick (`pg_ebooks.is_active`) | on/off | gates the public catalogue, the dashboard list and buying |

**Go-live for everyone = two things together:** `intl_mode` → `all` AND tick **Live** on every guide and
the bundle (admin → E-books & Pathways). No code push needed. Public country pages (/uae, /usa …) stay
404 until then.

## The doctor's journey

```mermaid
flowchart TD
    A[goocampus.in/login] -->|choose International pathways| B[WhatsApp + SMS OTP]
    B --> C[Choose a country]
    C --> D[Country Overview - free]
    D --> D1[Ways in: routes + approx. total cost]
    D --> D2[Journey phases, licensing bodies, documents]
    D --> D3[Guide - chapter 1 free, Rs 999 + GST or bundle]
    D --> E[Start my plan: short questions]
    E --> E1[Indian MBBS college search / FMG country + university dropdown]
    E --> E2[Internship, PG, experience, target emirate/province/Land, timeline, docs held]
    E --> F[Personal plan]
    F --> F1[Steps accordion - auto-ticks e.g. CV uploaded]
    F --> F2[Documents checklist - multi upload e.g. one letter per job]
    F --> F3[One cost range for the route + duration]
    F --> F4[Request support / Report an error / Talk to us]
    F --> G[My Documents, Portfolio auto-filled, CV builder, Conferences]
```

## What the team sees (admin → goocampus.in Admin → International Pathways)

```mermaid
flowchart LR
    S[Doctor: Request support] --> R1[Pathway Support Requests]
    X[Doctor: Report an error] --> R2[Info Corrections]
    R1 --> T[Team calls / Sales follow-up]
    R2 --> U[Team fixes content, marks Fixed / Not an error]
    A1[E-books & Pathways] --> P[guides, chapters, prices, switch, planner stages]
    A2[Pathway Costs] --> Q[cost items per route; doctor sees only the rounded range]
    A3[Conferences] --> V[events; bulk tick + Show to doctors / Hide]
```

| Admin page | URL | Permission |
|---|---|---|
| Pathway Support Requests | `/admin/pg/pathway-requests` | grant `pathway_requests` |
| Info Corrections (error reports) | `/admin/pg/pathway-reports` | grant `pathway_requests` |
| E-books & Pathways | `/admin/pg/ebooks` | admin |
| Pathway Costs (+ disclaimer text) | `/admin/pg/pathway-costs` | admin |
| Conferences & Events (bulk show/hide) | `/admin/pg/conferences` | admin |

## Code + tables

| Area | File | Tables |
|---|---|---|
| Guides, secure reader, orders, switch | `pg_admin/ebooks.py`, `tools/ebooks/prepare.py` (Mac) | pg_ebooks, pg_ebook_chapters, pg_ebook_pages, pg_ebook_access, pg_ebook_orders, pg_ebook_progress, pg_ebook_views |
| Planner (stages, routes, onboarding, plan) | `pg_admin/pathway_planner.py` | pg_pathway_stages, pg_pathway_regulators, pg_pathway_profile, pg_pathway_progress |
| Level 2 extras: costs, disclaimer, error reports, FMG list, portfolio seed | `pg_admin/pathway_extras.py` | pg_pathway_cost_routes, pg_pathway_cost_items, pg_pathway_reports, pg_foreign_colleges, pg_kv `intl_disclaimer` |
| Support requests | `pg_admin/pathway_support.py` | (support requests table) |
| Documents, portfolio, CV, conferences | `pg_admin/career_vault.py` | pg_portfolio, pg_conferences, pg_conference_saves |

Registration chain: `ebooks.register` → `pathway_planner.register` → `pathway_extras.register`.
Level 2 tables are created in the planner's once-per-process `ensure` (never on a request path).

### Key rules
- **Durations are months** in the portal (Canada research was in weeks; the loader converts).
- **USA planner country code = `usmle`** (the guide's code).
- Routes: `gp`, `specialist`, `residency`, plus Germany `kp` (knowledge exam, default) and `review`.
  Default route per country: USA residency, Germany kp, Canada residency.
- Targets: UAE emirates, Canada provinces, the 16 German Länder (+ undecided). Qatar, Saudi, Australia and
  USA are single-target.
- Qatar residency route hidden (only for doctors already in Qatar). Saudi/UAE residency follow the same idea.
- Stage text (`what`) max 1200 characters on import.

### Cost model
Each cost item has `in_min` / `in_max` ticks. The **lower figure** = the sum of `inr_min` for the items
ticked in_min (what every doctor must pay). The **upper figure** = the sum of `inr_max` for the items
ticked in_max (adds things only some need: prep courses, attestation, BLS). The doctor sees a rounded
"About ₹X – ₹Y", what it covers, and "Not included: GooCampus services". Items the team edits in admin are
never overwritten by a re-import. UAE before an emirate is chosen = the range across all emirates.
GooCampus service prices: not yet (a 25-service × 7-country list with an empty price column is ready in
`~/goocampus-intl-backups/level2_2026-12-17/costs_existing/service_cost_catalogue.md`).

## Service APIs (website ↔ portal)

| API | Auth | Purpose |
|---|---|---|
| `GET /api/pg/pathway?country=` (+`generic=1`) | doctor session via website | plan / overview: stages, documents (count, multi), cost_estimate, disclaimer, profile.education |
| `POST /api/pg/pathway/onboard`, `/profile` | doctor | answers; accepts mbbs_college_id, foreign_college_id, mbbs_year, pg_degree/speciality/institution |
| `POST /api/pg/pathway/report` | doctor | error report (≤20 a day) |
| `GET /api/pg/foreign-colleges` | X-PG-Key | FMG countries → universities |
| `GET /api/pg/career/conferences` | doctor | events + countries (incl. India) |
| `/api/pg/pathway/stages/import`, `/regulators/import`, `/costs/import`, `/stages/patch` | X-News-Key (Mac tools) | content loads |
| `/api/pg/foreign-colleges/import`, `/api/pg/career/conferences/import` | X-News-Key | lists (conferences land hidden) |

## Content loads (Mac) and backups
All research, loaders and old versions live in `~/goocampus-intl-backups/` (never deleted):
- `level2_2026-12-17/` — BRIEF, per-country research (qatar, germany, canada, usa), costs, foreign_mbbs list,
  `load_level2.py`, WEBSITE_BRIEF.
- `ebooks_src/<country>/corrected_<date>/` — every corrected guide version, upload with
  `prepare.py <code> <folder> --rev r<date>` (old page images kept).
- `guide-changelog/` — what changed in each guide, why, and the official source (shared with the team).
- `conferences_2027/` — India conference research (re-run around Mar–Apr 2027).

## History
| Date | What went live |
|---|---|
| 2026-11-18 | UAE pathway + secure e-book reader (pilot only) |
| 2026-12-09 | Saudi + Australia pathways, common Portfolio |
| 2026-12-15 | Level 1: chapter 1 free, ₹999 + GST per guide, bundle, support requests, new countries, public page APIs |
| 2026-12-17 | Level 2: Qatar/Germany/Canada/USA planners, pathway costs, disclaimer, error reports, FMG university list (842), CV auto-step, multi-upload, portfolio auto-fill, one admin section, India 2027 conferences (54) + bulk show/hide, Canada/Germany/UAE guide corrections |

## Open items
- Switch International on for everyone (founder's call).
- GooCampus service prices (team).
- Official answers to ask in writing: India MoHFW Statement of Need (USA), CaRMS 2026 vs 2027 criteria,
  Qatar DHP and the 6-year MBBS rule, Bavaria translation rule.
- Re-run conference research Mar–Apr 2027; the 2022–24 NBEMS FMGE reports to extend the FMG list.
