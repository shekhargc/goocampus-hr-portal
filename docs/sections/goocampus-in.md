# goocampus.in — the doctor platform (NEET-PG)

> **The full handover documentation now lives in [`docs/goocampus-in/`](../goocampus-in/README.md)**
> (rewritten 2026-12-17). This page is a short summary with links.

`goocampus.in` is a **separate public website** (Next.js on Render, repo `goocampus-pg`, its own Claude session)
for Indian doctors going through NEET-PG counselling. It offers:
- news and dates for 35 counselling authorities;
- seat matrices, results and closing ranks;
- a college predictor and choice lists;
- mentors, events and paid plans.

It is **not** the internal portal (`goocampus.org`).

**One brain:** the website holds no data. All data and business logic live on the portal, mostly in the
`pg_admin/` module. The site calls the portal's `/api/pg/*` APIs. The team manages everything at
**goocampus.org → goocampus.in Admin** (`/admin/pg/*`). A Mac-side routine fetches official notices and PDFs,
because the government sites block cloud servers.

```mermaid
flowchart LR
    IN["goocampus.in<br/>Next.js — pages + doctor dashboard"] -->|"X-PG-Key (+ doctor Bearer token)"| API["goocampus.org /api/pg/*"]
    MAC["Founder's Mac<br/>news fetcher + PDF readers"] -->|X-News-Key| ING["goocampus.org loader APIs"]
    API --> DB[("Postgres pg_* tables<br/>(live + staging share it)")]
    ING --> DB
    ADMIN["/admin/pg/* admin"] --> DB
    DB -. "site_refresh.py" .-> IN
```

## Still-valid essentials

- **Auth:** doctors sign in with a **WhatsApp (+SMS) OTP** (`/api/pg/otp/send`, `/api/pg/otp/verify`). This
  returns a 30-day Bearer token, and there is one device per doctor. The website keeps it in an httpOnly cookie.
  There is no email login.
- **Every** `/api/pg/*` call carries `X-PG-Key` (= portal env `PG_API_KEY`; the site calls it `PORTAL_API_KEY`).
  Doctor-specific calls also carry `Authorization: Bearer <token>`.
- **Profile sync:** the website's Edit Profile and `/admin/pg/users/<id>` are the same `pg_users` row, drawn from
  `PG_PROFILE_BLUEPRINT` in `pg_admin/routes/api.py`. Add a field there and it appears on the site.
- **Plans & entitlements:** `pg_admin/data/entitlements.py` (`check` / `consume`, period-bucketed). The contract
  is in `pg_admin/PRICING_API_CONTRACT.md`.
- **Razorpay:** `POST /api/pg/checkout/create-order` + `/verify`. The secret stays on goocampus.org
  (`RAZORPAY_KEY_ID` / `RAZORPAY_KEY_SECRET`), and the site gets the public key id in the reply.
- **Leads:** website enquiries go through `POST /api/pg/lead` (`app.py api_pg_lead`). Management/NRI enquiries go
  to `/admin/pg/mgmt-inquiries`; the rest go to Sales → Inquiries.
- **Results rounds:** Round 2+ rows carry fresh / upgraded / retained. Retained rows never count in closing ranks.
  Details: [counselling-data](../goocampus-in/counselling-data.md#7-results-per-round--my-allotments).

## Where to read next

| Topic | Page |
|---|---|
| Sign-in, profile, Registered Doctors, plans, coupons, Razorpay, PGCP packages, CRM, WhatsApp, analytics, feedback | [doctors-and-plans](../goocampus-in/doctors-and-plans.md) |
| College master, cut-offs, rank bridge, predictor, seat matrices, fees, results, My Allotments, DNB, rankings | [counselling-data](../goocampus-in/counselling-data.md) |
| News Inbox, drafting rules, documents/archive/R2/file lock, calendar & tracker, 35 authorities, news emails | [news-documents-calendar](../goocampus-in/news-documents-calendar.md) |
| Counselling Desk, choice lists, recommended lists, events, mentors, Management/NRI inquiries | [desk-events-mentors](../goocampus-in/desk-events-mentors.md) |
| Mac routines, schedules, audits, backups, result-day checklist | [mac-routines](../goocampus-in/mac-routines.md) |
| All `pg_*` tables | [data-model](../goocampus-in/data-model.md) |
| Abroad pathways, e-books, career file | [international-pathways](international-pathways.md) |
| Paid one-to-one counselling session | [paid-sessions](paid-sessions.md) |
| Mock tests / exam engine | [mock-tests](mock-tests.md) |
