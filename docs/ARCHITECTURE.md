# GooCampus Portal — Architecture

Last updated: **17 Dec 2026**. The single source of truth for how the GooCampus internal + client
portal is built. Start here (or at [HANDOVER.md](HANDOVER.md)), then jump to [MAP.md](MAP.md) to find
the code for any section, or a `sections/*.md` file for a deep dive.

> **What this app is:** an internal operations + sales + HR portal for GooCampus (an education-services
> company helping Indian doctors pursue international medical pathways: PLAB/UK, AMC/Australia, UAE,
> USMLE consulting, etc.), a **client-facing portal** where clients register, upload documents, pay and
> give feedback, a **partner portal**, and the **back end (API + admin) for the goocampus.in doctor
> website** (NEET-PG predictor, counselling news, mock tests, plans).

---

## 1. Tech stack

| Layer | Choice |
|---|---|
| Language | Python 3.11 |
| Web framework | **Flask 2.3** (server-rendered Jinja2 templates, not an SPA) |
| App server | **gunicorn**, 2 workers × 8 threads (`gunicorn.conf.py`, env `GUNICORN_THREADS`) |
| Database | **PostgreSQL** on Render (one database shared by live + staging) |
| DB access | thin wrapper in `db.py`: `get_db()` returns a connection whose `.execute(sql, params)` translates `?` → `%s` and uses a `RealDictCursor` (rows behave like dicts: `row['col']`). GET `/api/pg/*` requests get a 25-second statement timeout |
| File storage | **Cloudflare R2** (S3-compatible), `core/storage.py`, short-lived signed links. **The server disk is wiped on every deploy**: never save uploads to `static/` |
| Email | **Resend** (`email_utils.py`), one company sender address on the goocampus.in domain |
| WhatsApp | **Infobip** (approved templates, delivery reports, inbound) |
| SMS | TagSolutions DLT (`sms_utils.py`), OTP fallback for goocampus.in login |
| Payments | Razorpay (goocampus.in doctor plans); client payments are recorded, not collected online |
| AI | Anthropic API (news redrafting and a few admin helpers; `pg_admin/ai_redraft.py`) |
| Background jobs | APScheduler inside the web process (see [platform-operations](sections/platform-operations.md#8-scheduled-jobs-and-background-work)) |
| Hosting | **Render**: two web services (live + staging) |
| Frontend | Server-rendered Jinja templates + vanilla JS + inline styles. No build step. |

**No frontend build, no ORM, no microservices.** One Flask app (`app.py`, **about 56,600 lines** as of
Dec 2026) plus a growing set of extracted modules (`routes/`, `college/`, `pg_admin/`, `exam_engine/`).

---

## 2. Big picture

```mermaid
flowchart TD
    subgraph Clients["Client-facing (goocampus.org)"]
        CL[Client Portal<br/>register · form · docs · contract · pay · chat · feedback]
    end
    subgraph Staff["Internal staff portal (goocampus.org, login)"]
        SALES[Sales]
        OPS[Operations<br/>6 pathways]
        HR[HR · Leave · Attendance ·<br/>Payroll · Cash]
        FIN[Finance]
        PKG[Products & Packages]
        FB[Feedback]
        WA[WhatsApp]
        PART[Partners]
        COL[Colleges / Predictor]
        KRA[KRA]
        PGA[goocampus.in Admin]
    end
    WEB["goocampus.in website<br/>(separate Next.js app)"] -->|"/api/pg/* with X-PG-Key"| PGA
    CL -->|register-from-invite| DB[(PostgreSQL)]
    SALES -->|close lead → invite client| CL
    CL -->|submit| VERIFY[Sales-verify → Ops-verify]
    VERIFY -->|creates| OPS
    SALES & OPS & HR & FIN & PKG & FB & WA & PART & COL & KRA & PGA --> DB
    OPS -->|delivery/read reports| WA
    WA -->|Infobip| DB
```

**The core business flow** (the spine of the whole app):

```mermaid
flowchart LR
    A[Sales lead] -->|won/closed| B[Client invitation<br/>email + WhatsApp link]
    B --> C[Client registers<br/>goocampus.org/register]
    C --> D[Client fills form<br/>personal + academic + docs]
    D --> E[Sales Verification<br/>fill balance/plan details]
    E --> F[Ops Verification<br/>verify → go live]
    F --> G[plab_clients<br/>the master client record]
    G --> H[Operations delivery<br/>stages, payments, coaching, exams…]
    G --> I[Feedback<br/>stage-wise, anonymous]
```

- **`client_registrations`** = the in-flight registration (invite → submitted).
- **`plab_clients`** = the master, ops-side client record (created at ops-verify).
  Despite the "plab" name it holds **all pathways** (scoped by a `pathway` column).

---

## 3. Domains & deployment

See [DEPLOY.md](DEPLOY.md) and [platform-operations](sections/platform-operations.md). Summary:

- **Live portal: `https://goocampus.org`**: staff portal, client login, registration, feedback,
  partner portal, and the `/api/pg/*` API for goocampus.in. Also at `goocampus-hr-portal.onrender.com`.
- **`goocampus.in` is a DIFFERENT app** (public doctor website, Next.js, separate repo + Render
  service). It reads and writes through the portal's `/api/pg/*`. Never use it for portal/client links.
- **Render services (shared DB):** live `srv-d7732b3uibrs73a4fj60` ← `main`; staging
  `srv-d8bd6t4m0tmc73desvb0` ← `develop`.
- Auto-deploy is flaky → after `git push`, trigger the deploy hook; check `/healthz` shows the new commit.

---

## 4. Code layout

```
goocampus-portal/
  app.py                 # ~56.6k lines — the monolith: most routes + most table DDL
                         #   (ensure_* functions create/migrate tables at boot)
  db.py                  # get_db() connection wrapper (? → %s, RealDictCursor, API timeout)
  email_utils.py         # Resend send_email() + retry/backoff
  sms_utils.py           # SMS OTP (TagSolutions DLT)
  gunicorn.conf.py       # workers/threads
  _backup_db.py          # manual JSONL dump of the database
  core/
    auth.py              # @login_required / @client_required / @admin_required / sales guards
    users.py             # get_user(), current user helpers
    otp_store.py         # server-side login OTPs (login_otp_codes) — never in the cookie
    helpers.py           # misc helpers (hash_password, …)
    lookups.py           # lookup_options helpers
    registration.py      # per-pathway reg-number generator
    storage.py           # Cloudflare R2 upload/download/signed links
  routes/
    hr_payroll.py, hr_payroll_import.py   # Payroll & Payslips
    health.py            # /admin/health System Health board
    bandwidth.py         # /admin/bandwidth outbound-bytes meter
    feedback.py, feedback_seed.py         # Client Feedback system
    verification_queues.py, internal_transfers_completion.py, instalment_closures.py
    operations/          # Operations module (per-pathway + per-subsection), incl. finance_registrations.py
  college/               # College Portal + Medical Predictor + NEET-PG
  pg_admin/              # goocampus.in back end: /api/pg/* + "goocampus.in Admin" screens,
                         #   news scraper, WhatsApp nudges, deadline reminders, archive, e-books
  exam_engine/           # mock tests for goocampus.in
  tools/                 # offline scripts (seat matrices, results, audits) run from a Mac
  templates/             # ~470 Jinja templates
  static/                # CSS, JS, images
  docs/                  # ← you are here
```

**Why the monolith + modules split:** the app began as one `app.py`. Sections are being
**progressively extracted** into modules. New work should go in a module; older sections still live in
`app.py`. All modules are registered near the end of `app.py` (`register_operations_modules`,
`register_hr_payroll`, `register_health`, `register_bandwidth`, the feedback, college, pg_admin and
exam_engine registrations).

Watch out for macOS duplicate files with a `" 2"` / `" 3"` suffix (e.g. `app 2.py`): they are copies,
not live code. Never edit them; never commit them.

---

## 5. Startup / migrations

There is **no migration tool** (no Alembic). Instead:

- `app.py` runs **`ensure_*()` / `seed_*()` / `migrate_*()` functions at boot** that
  `CREATE TABLE IF NOT EXISTS`, `ALTER TABLE … ADD COLUMN IF NOT EXISTS`, and seed lookup/config rows.
  One-time jobs are guarded by `_import_markers` / `app_migrations`.
- Newer modules create their tables **on first use** with an `_ensure()` guarded by a once-per-process
  flag (`_READY`).

**Rules learned the hard way:**
- **Never run DDL (`ALTER`/`CREATE`) on every request.** On 17 Nov 2026 a per-request `ALTER` on a big
  table locked it and hung live + staging. Run DDL once per process.
- On a Render cold start the database can be unreachable for a moment and a boot migration can silently
  skip. Make migrations idempotent and re-runnable, and check new columns exist after a deploy.
- Staging and live share the database, so **staging's boot runs migrations on production data**.
- **Never back-fill or modify old production data** to fit a new rule (founder rule): new rules apply
  going forward.

---

## 6. The staff sections + client portal

| Section | URL root | What it does | Deep dive |
|---|---|---|---|
| **Dashboard** | `/dashboard` | Landing / overview | — |
| **Sales** | `/sales` | Leads, closures, targets, verification, revenue report | [sales](sections/sales.md) |
| **Operations** | `/operations` | 6 pathways, client delivery, receipts, refunds | [operations](sections/operations.md), [payments-refunds](sections/payments-refunds.md) |
| **HR** | `/hr…`, `/admin/…leave…`, `/wfh`, `/official-travel` | Leave, WFH, travel, attendance, holidays, employees, confirmations | [hr-leave-attendance](sections/hr-leave-attendance.md), [employee-onboarding](sections/employee-onboarding.md) |
| **Payroll** | `/hr/payroll`, `/my-payslips` | Salaries, monthly run, payslips | [payroll](sections/payroll.md) |
| **Cash Expenses** | `/hr/cash-expenses`, `/hr/cash-pool` | Petty-cash ledger | [cash-expenses](sections/cash-expenses.md) |
| **KRA** | `/kra` | Goals / ratings per employee | [hr-leave-attendance](sections/hr-leave-attendance.md#8-kra-key-result-areas) |
| **Finance** | `/finance` | Budget, revenue, product economics, client registrations audit | [finance](sections/finance.md) |
| **Partners** | `/partners`, `/partner` | Partner accounts, leads, partner portal | [partners-college](sections/partners-college.md) |
| **Colleges** | `/college`, predictor | College Portal, Medical Predictor, NEET-PG | [partners-college](sections/partners-college.md) |
| **Company** | `/company`, `/admin/access-master` | Access Master, holidays, calendar, org chart, locations | [access-permissions](sections/access-permissions.md) |
| **WhatsApp** | `/whatsapp` | Campaigns, chat, contacts, templates, delivery (Infobip) | [feedback](sections/feedback.md), [platform-operations](sections/platform-operations.md) |
| **Clients** | `/admin/clients`, Feedback | Client management + the Feedback system | [feedback](sections/feedback.md) |
| **Client Portal** | `/client/*`, `/register`, `/feedback/<token>` | Client-facing: register, form, docs, contract, dashboard | [client-portal-registration](sections/client-portal-registration.md), [client-dashboard](sections/client-dashboard.md) |
| **Products & Packages** | `/products`, `/admin/packages` | Product catalogue + per-plan packages/services | [packages-products](sections/packages-products.md) |
| **goocampus.in Admin** | `/admin/pg/…`, `/api/pg/…` | Back end of the doctor website | [goocampus-in](sections/goocampus-in.md), [international-pathways](sections/international-pathways.md), [mock-tests](sections/mock-tests.md) |
| **Platform** | `/healthz`, `/admin/health`, `/admin/bandwidth`, `/admin/diag/*` | Health checks, bandwidth, diagnostics | [platform-operations](sections/platform-operations.md) |

Also: **country landing pages** (public lead pages): `/germany-pathway`, `/russia`, `/georgia`,
`/vietnam`, `/uzbekistan`, `/jss-mauritius`, which capture leads into `*_leads` tables.

---

## 7. Access control & logins (security backbone)

- **Four user worlds:** employees (`employees`), clients (`client_accounts`), partners (`partners`) on
  goocampus.org, which all share `session['user_id']` and are told apart by the `is_client` /
  `is_partner` flags; and goocampus.in doctors (`pg_users`, token-based, via `/api/pg/*`).
- Login methods: WhatsApp OTP (codes stored server-side in `login_otp_codes`, never in the cookie)
  and passwords; sessions last 30 days. Full detail: [logins-and-sessions](sections/logins-and-sessions.md).
- **Decorators** (`core/auth.py`): `@login_required` (active employee), `@client_required`,
  `@admin_required` (admin or anyone with an Access Master grant), sales guards.
- **Access Master** = per-section / per-subsection permission grid, enforced on every mapped route by a
  before-request hook. **Admins bypass all checks** (a permission gap is invisible to the founder but
  breaks for a normal user). Full detail: [access-permissions](sections/access-permissions.md).

---

## 8. Key cross-cutting conventions & gotchas

- **DB rows are dicts:** `row['col']`, `fetchone()['id']` (RealDictCursor), never `row[0]`.
- **`%` in SQL collides with param substitution.** `LIKE 'inst%'` throws `IndexError`. Escape as `%%`,
  bind the pattern as a `?` param, or filter in Python.
- **Swallowed query errors must `conn.rollback()`** or the whole transaction aborts.
- **Timezone:** Postgres stores UTC; display IST (UTC+5:30, no DST).
- **Text date columns** (`ops_call_notes.call_date`, `plab_clients.registration_date`): never order
  or compare as dates; use `created_at` / `id`.
- **Pathway scoping:** ops tables use `COALESCE(pathway,'plab') = ?`; any INSERT must set `pathway`.
- **GST:** 18%. Packages stored **ex-GST**; instalments entered **incl-GST** and split ÷1.18.
- **FY:** April → March everywhere (leave, payroll, finance, KRA).
- **Nav has separate admin vs non-admin branches**: add menu items to BOTH.
- **Uploads go to R2**, never the local disk.
- **Doctor/client names** render as "Dr. <name>" through `dr_name` / `format_dr_name`.
- See [DATA-MODEL.md](DATA-MODEL.md) for tables.

---

## 9. Changes since July 2026 (architecture-level)

- **2026-07-23** `/healthz` deploy check.
- **2026-08-03/04** Employee onboarding; employee photos + docs moved to R2 (disk is ephemeral).
- **2026-08-19** Session hardening: `is_active` and user-type checks on every request; forced password change; session key rotation.
- **2026-11-12** Login OTP codes moved out of the cookie into the server-side `login_otp_codes` table (security fix).
- **Sep–Oct 2026** goocampus.in back end grows inside the portal (`pg_admin/`, `exam_engine/`, `/api/pg/*`); System Health board (`/admin/health`).
- **2026-10-22** Bandwidth meter after hitting Render's monthly outbound limit.
- **2026-11-12** Payroll module (`routes/hr_payroll*.py`).
- **2026-11-17** Outage from per-request DDL → rule "DDL once per process"; gunicorn threads; 25 s API statement timeout.
- **Dec 2026** Handover docs: [HANDOVER.md](HANDOVER.md), logins, platform operations, payroll, cash expenses.
