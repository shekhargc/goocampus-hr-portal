# GooCampus — Handover Guide (START HERE)

Last updated: **17 Dec 2026**.

This is the single starting point for anyone taking over GooCampus's technology, whether a new developer,
an agency, or a future AI assistant. It covers **goocampus.org** (the company portal) and **goocampus.in** (the
doctor website), including **NEET PG** and **International Pathways**. 12thPlus is a separate product and is
documented separately (later).

> Copies of these docs live in three places: GitHub (this repo, `docs/`), the founder's Mac
> (`~/Desktop/Claude Code/GooCampus-Handover-Docs/`, refreshed with each update, plus dated zip copies), and the working
> copy on the Mac.

---

## 1. The three systems

```mermaid
flowchart LR
    subgraph Public
      D[Doctors / students]
    end
    subgraph Web["goocampus.in (Next.js on Render)"]
      W[Public SEO pages + doctor dashboards<br/>NEET PG + International]
    end
    subgraph Portal["goocampus.org (Flask + Postgres on Render)"]
      P[Company portal: Sales, Ops, HR, Finance, Clients]
      A[goocampus.in Admin + /api/pg/* APIs<br/>all doctor data lives here]
      DB[(PostgreSQL<br/>shared by live + staging)]
      R2[(Cloudflare R2 files)]
    end
    subgraph Mac["Founder's Mac (scheduled tools)"]
      M[News fetcher every 3 h, PDF readers/loaders,<br/>e-book prepare, audits, backups]
    end
    D --> W
    W -- server-to-server, X-PG-Key --> A
    P --- DB
    A --- DB
    A --- R2
    M -- X-News-Key --> A
    A -- revalidate hook --> W
    C[Clients of GooCampus] --> P
    S[Staff] --> P
```

| System | What | Code | Hosting | Docs |
|---|---|---|---|---|
| **goocampus.org** | Internal portal (staff + clients + partners) AND the back end / admin for goocampus.in | GitHub `shekhargc/goocampus-hr-portal` | Render: live = `main`, staging = `develop`, ONE shared Postgres | [README](README.md), [EXPLAINER](EXPLAINER.md), [ARCHITECTURE](ARCHITECTURE.md), [MAP](MAP.md) |
| **goocampus.in** | Public NEET PG site + doctor dashboards (NEET PG, International) | GitHub `shekhargc/goocampus-pg` | Render (main = live; no website staging) | [goocampus-in/](goocampus-in/README.md), [website](goocampus-in/website.md) |
| **Mac tools** | Scrapers, loaders, audits, e-book prep, backups | portal `tools/`, `~/goocampus-news`, `~/goocampus-intl-backups` | Founder's Mac (scheduled tasks) | [mac-routines](goocampus-in/mac-routines.md) |

⛔ **goocampus.ai** is a separate, older live production system (also used by 12thPlus/partners). Do not touch it.

## 2. Where to read next

| If you need… | Read |
|---|---|
| A plain-English tour (non-technical) | [EXPLAINER.md](EXPLAINER.md) |
| How the portal is built + conventions | [ARCHITECTURE.md](ARCHITECTURE.md) |
| Where any feature's code/tables live | [MAP.md](MAP.md) |
| Deploying, domains, env vars, recovery | [DEPLOY.md](DEPLOY.md), [platform-operations](sections/platform-operations.md) |
| How every kind of user logs in | [logins-and-sessions](sections/logins-and-sessions.md) |
| Sales → client → operations spine | [sales](sections/sales.md), [client-portal-registration](sections/client-portal-registration.md), [operations](sections/operations.md), [payments-refunds](sections/payments-refunds.md), [client-dashboard](sections/client-dashboard.md) |
| HR, payroll, people | [hr-leave-attendance](sections/hr-leave-attendance.md), [payroll](sections/payroll.md), [employee-onboarding](sections/employee-onboarding.md), [cash-expenses](sections/cash-expenses.md) |
| Permissions | [access-permissions](sections/access-permissions.md) |
| goocampus.in NEET PG (data, news, desk) | [goocampus-in/](goocampus-in/README.md) |
| International Pathways | [international-pathways](sections/international-pathways.md) |
| The website (framework, design, SEO, screenshots) | [goocampus-in/website.md](goocampus-in/website.md), [website-flows](goocampus-in/website-flows.md) |

## 3. Accounts and services (names only — credentials are NOT in these docs)

All secret values live in the **Render dashboard → Environment** of each service, or in the founder's
password manager. Mac tools read their keys from a private file in the founder's home folder (never commit it).

| Service | Used for |
|---|---|
| **Render** | hosts the portal (live + staging) and the website; Postgres database; deploy hooks |
| **GitHub** (`shekhargc`) | code for portal and website |
| **Cloudflare R2** (bucket `goocampus-client-docs`) | every uploaded file: client documents, photos, CVs, authority PDFs, e-book page images |
| **DigitalOcean DNS** | DNS for the domains |
| **Resend** | all portal emails (domain must stay verified in DNS) |
| **Infobip** | WhatsApp templates/messages (template sender per template) |
| **SMS provider (DLT-registered)** | SMS OTP fallback for goocampus.in login |
| **Razorpay** | doctor payments (plans, sessions, e-books, events) |
| **Google Analytics 4** | website analytics, shown in the portal dashboard |

## 4. How work is done (process)

```mermaid
flowchart LR
    Dev[Change on branch develop] --> Stg[Push develop → deploy staging<br/>test on staging]
    Stg --> OK{Founder says yes?}
    OK -- yes --> Main[Copy the SAME change to main<br/>cherry-pick, never copy whole files]
    Main --> Live[Deploy live + check /healthz]
    Live --> Web[Website pushes its matching change, if any]
    Live --> Audit[Run audits / snapshot before+after data loads]
```

House rules that keep things safe:
1. **Staging and live share one database.** A data change on staging is a live change.
2. **The founder approves every push** to staging and live.
3. **Never modify or delete old production data** without showing it first and getting a yes. Never delete files
   (every downloaded counselling document is kept).
4. **Tables are created/changed only at startup** (`ensure_*` functions), never on each request.
5. **Uploads go to R2, never the server disk** (Render's disk is wiped on every deploy).
6. **Every client/doctor name shows as "Dr. Name".** Form fields must match the founder's Excel specs.
7. **No fee amounts in public NEET news.** News is drafted only after reading the actual PDF.
8. After a deploy, Render's auto-deploy is unreliable: **trigger the deploy hook** (see DEPLOY.md / Render dashboard).

## 5. Who did what (working model up to Dec 2026)

Work was done by AI sessions (Claude) under the founder's direction, each owning an area:
- **Portal Dashboard (main)** — goocampus.in back end + International Pathways; the ONLY session that promotes
  to live.
- **HR, Employees & Dashboard** and **Operations** — their portal sections; push to staging, then hand over.
- **goocampus.in website** — the Next.js site; pushes the website after the portal is live.
- Archive sessions (NEET-UG, JoSAA, CLAT, KCET/COMEDK) — data archives on the Mac only.

A human team taking over can follow the same split.

## 6. Where the backups and data files are (founder's Mac)

| Folder | What |
|---|---|
| `~/goocampus-news/` | news fetcher, drafts, audit snapshots (`routine/audit/`) |
| `~/goocampus-intl-backups/` | International research, loaders, every guide version, change logs |
| `~/Desktop/GooCampus College Dashboard/` | NEET counselling files, e-book sources |
| `~/goocampus-ug-archive`, `~/goocampus-josaa-archive`, `~/goocampus-clat-archive`, `~/goocampus-kcet-comedk-archive` | exam archives (12thPlus later) |
| `~/Desktop/Claude Code/GooCampus-Handover-Docs/` | a copy of these docs |

All authority PDFs are also backed up in R2 by the portal.

## 7. If something breaks

See the runbook in [platform-operations](sections/platform-operations.md) and the recovery section of
[DEPLOY.md](DEPLOY.md). Quick checks:
- Portal alive? open `https://goocampus.org/healthz` (shows branch + commit).
- System Health board: goocampus.org `/admin/health` (green/amber/red per check).
- Emails stopped? check the Resend domain is still verified in DNS.
- Uploads/documents not opening? check the R2 env vars exist on the live Render service.
