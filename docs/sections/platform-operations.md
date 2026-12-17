# Platform Operations — hosting, storage, email, WhatsApp, SMS, health, jobs, recovery

Last updated: **17 Dec 2026**. This is the "keep the lights on" guide for goocampus.org (the portal,
which is also the back end for goocampus.in). Deploy steps are in [DEPLOY.md](../DEPLOY.md).
**No secret values are written here.** They live in the Render dashboard (Environment tab of each
service) or the founder's password manager.

```mermaid
flowchart LR
    U[Staff / clients / partners] --> ORG
    WEB["goocampus.in<br/>(Next.js, separate Render service)"] -- "X-PG-Key / Bearer token" --> ORG
    MAC["Founder's Mac tools<br/>(news fetcher, loaders)"] -- X-News-Key --> ORG
    subgraph Render
      ORG["goocampus.org — LIVE<br/>service goocampus-hr-portal ← branch main"]
      STG["STAGING<br/>goocampus-hr-portal-staging ← branch develop"]
      DB[("ONE shared PostgreSQL<br/>(live AND staging)")]
    end
    ORG --- DB
    STG --- DB
    ORG --> R2[("Cloudflare R2<br/>bucket goocampus-client-docs")]
    ORG --> RS["Resend (email)<br/>sender on goocampus.in domain"]
    ORG --> IB["Infobip (WhatsApp)"]
    ORG --> SMS["TagSolutions (SMS, DLT)"]
    ORG --> RZ["Razorpay (payments)"]
    DNS["DigitalOcean DNS"] -.-> ORG
    DNS -.-> RS
```

---

## 1. Render services

| Env | Render service | Branch | Address |
|---|---|---|---|
| **Live** | `goocampus-hr-portal` (id `srv-d7732b3uibrs73a4fj60`) | `main` | https://goocampus.org (also `goocampus-hr-portal.onrender.com`) |
| **Staging** | `goocampus-hr-portal-staging` (id `srv-d8bd6t4m0tmc73desvb0`) | `develop` | `goocampus-hr-portal-staging.onrender.com` |
| Website | goocampus.in Next.js service (separate repo) | `main` | https://goocampus.in (see the goocampus-in docs) |

- **Both portal services use ONE PostgreSQL database.** A data change made on staging is a live change.
  Staging's boot also runs the table migrations against the real data.
- Python 3.11, region Oregon. Plan: Render **Pro** workspace (25 GB/month outbound bandwidth included).
- **Process:** gunicorn, 2 workers. `gunicorn.conf.py` adds **8 threads per worker** (env
  `GUNICORN_THREADS`; set it to `1` in Render → Environment to go back to one request per worker without
  a code change). `render.yaml` in the repo shows `--workers 2 --timeout 300`, but the real start
  command is the one in the Render dashboard (Render logs have shown 30-second worker timeouts, so
  **check the dashboard value**, to verify).
- **No persistent disk.** Every deploy/restart starts from a clean copy of the code.
- **Auto-deploy from GitHub is unreliable**, so trigger the service's **Deploy Hook** after pushing (hook
  URLs are secret: Render → service → Settings → Deploy Hook).
- **`/healthz`** (no login) returns `{"status":"ok","commit":"<first 12 chars>","branch":"…"}`. Use it to
  prove a new deploy is actually serving (Render keeps serving the old instance during a build).
- **Render Shell** (Render → service → Shell) gives a terminal inside the running service with all env
  vars set. `from db import get_db` then talks to the real database. Use only for read-only checks or
  founder-approved fixes.

### Environment variables (names only)
Set separately on **each** service; there is no shared environment group, so they **drift**. Compare
both services when something works on one but not the other (`/admin/diag/config` shows which
integrations are configured on the server you open it on).

| Group | Variables |
|---|---|
| Core | `DATABASE_URL`, `SECRET_KEY`, `PYTHON_VERSION`, `GUNICORN_THREADS` (optional) |
| Storage (R2) | `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET_NAME`, `R2_ENDPOINT` |
| Email | `RESEND_API_KEY` (only Resend variable the code reads). `GMAIL_USER` / `GMAIL_APP_PASSWORD` exist on the services (legacy, to verify if still used) |
| WhatsApp | `INFOBIP_API_KEY`, `INFOBIP_BASE_URL`, `INFOBIP_SENDER`, `INFOBIP_DLR_URL`, `PG_WA_SENDER`, `PG_WA_INBOUND_KEY`, `NEETPG_WA_NOTIFY` |
| SMS OTP | `SMS_API_USERNAME`, `SMS_API_KEY`, `SMS_SENDER`, `SMS_ROUTE`, `SMS_DLT_TEMPLATE_ID`, `SMS_OTP_TEMPLATE`, optional `SMS_API_URL` |
| goocampus.in link | `PG_API_KEY` (X-PG-Key), `NEWS_INGEST_KEY` (X-News-Key), `SITE_REVALIDATE_URL`, `SITE_REVALIDATE_KEY`, `PG_FILES_PUBLIC` (emergency switch), `GOOCAMPUS_IN_URL`, `GOOCAMPUS_JOBS_URL`, `PG_INDIA_PROXY` |
| Payments | `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` |
| Other | `ANTHROPIC_API_KEY` (news AI drafts), `NEWS_SERVER_FETCH`, `PG_SESSION_ALERTS`, `PG_SESSION_ALERT_EMAILS`, `PAYROLL_FINANCE_EMAIL`, `PORTAL_BASE_URL` / `PORTAL_PUBLIC_URL` |
| Set by Render | `RENDER_SERVICE_NAME`, `RENDER_GIT_COMMIT`, `RENDER_GIT_BRANCH`, `RENDER_EXTERNAL_URL` |

## 2. File storage — Cloudflare R2 ("never save uploads to disk")

**Code:** `core/storage.py` (`is_configured`, `upload_bytes`, `presigned_get_url` (15-minute links),
`download_bytes`, `list_objects`, `make_doc_key`, `delete_object`).

- Bucket **`goocampus-client-docs`** (private). Holds client documents, photos, contracts, CVs, employee
  photos (`employee_photos/<code>.<ext>`), onboarding documents, cash bills, authority PDFs and their
  archive backups, e-book page images.
- **The rule:** never `file.save()` to the server. Render's disk is wiped on every deploy. Before 16 Jul
  2026 client uploads were saved to disk and **were lost**. Correct pattern:
  `storage.is_configured()` → `storage.make_doc_key()` → `storage.upload_bytes()` → save the **bare R2
  key** in the table. Serve through a route that redirects to `storage.presigned_get_url()`. Never link
  the key directly in a template.
- A stored path starting with `/` (or containing `://`) is an old disk path, i.e. the file is gone.
- The R2 Cloudflare account is a company account (owner and login: see the founder's password manager).
  A separate bucket holds the Mac archive backups (12thPlus exam archives).

```mermaid
flowchart LR
    UP[User uploads a file] --> RT[Flask route]
    RT --> C{storage.is_configured?}
    C -- no --> ERR["Show an error<br/>(R2 env vars missing on THIS service)"]
    C -- yes --> PUT["upload_bytes(key) → R2"]
    PUT --> ROW["DB row stores the bare key"]
    V[User opens the file] --> SR[Serving route checks permission]
    SR --> PS["presigned_get_url(key, 15 min)"]
    PS --> R[302 redirect → browser downloads from R2]
```

## 3. Email — Resend

**Code:** `email_utils.py` (`send_email` with back-off/retry on rate limits; `render_branded_email` +
helpers). Every email is sent as **"GooCampus"** from one company address on the `goocampus.in`
domain (`DEFAULT_SENDER` in `email_utils.py`). That address is only a sender, **not** a portal login.

- Resend account: Pro plan (account owner and login: see the founder's password manager).
- **DNS gotcha:** the domain `goocampus.in` is registered at GoDaddy, but its **DNS is hosted at
  DigitalOcean**. Resend needs its DKIM record (`resend._domainkey` TXT), SPF and MX records in
  **DigitalOcean's** DNS. On 4 Aug 2026 those records went missing and **all portal email stopped
  silently**. Most senders only log a warning, and only the onboarding invite shows an error on screen.
- Moving Resend accounts is a cut-over: the DKIM record name is the same for every Resend account, so
  replace the TXT value, verify in Resend, then change `RESEND_API_KEY` on **both** services.
- Most client/team emails are editable templates (`email_templates`, Company → Email Templates). Some are
  seeded **switched off** on purpose (the built-in wording is used while off).
- Test: `/admin/diag/email-test` (admin) does a real send and shows the exact Resend error.

## 4. WhatsApp — Infobip

**Code:** `app.py` (`_send_whatsapp_otp`, `/whatsapp/*` section), `routes/feedback.py` (feedback
invites + `/webhooks/infobip/dlr`), `pg_admin/wa_nudges.py`, `pg_admin/wa_campaigns.py`,
`pg_admin/wa_delivery.py` (goocampus.in automatic messages + delivery report).

- **Templates must be approved in Infobip/Meta first.** Each approved template is entered in the
  register **WhatsApp → Templates** (`/whatsapp/templates`, table `wa_templates`) with its purpose,
  variables and **sender**. "Sync from Infobip" returns 403: the API key can send but cannot read
  templates, so add them by hand.
- **Templates can belong to different sender numbers.** Quick Send uses each template's own `sender`
  column. Sending from the wrong number is silently dropped by WhatsApp.
- **Quick Send** (`/whatsapp/quick-send`, admin): send any approved template to numbers / team / contact
  lists; it counts `{{n}}` placeholders.
- Other pages: `/whatsapp` (dashboard), `/whatsapp/campaigns`, `/whatsapp/contacts`, `/whatsapp/chat`,
  `/whatsapp/delivery` (delivery report: Delivered / Read / Failed per message).
- Delivery reports come back to `/api/wa/dlr/<token>` (every portal WhatsApp carries a notify URL), to
  `/whatsapp/webhook`, and (feedback) `/webhooks/infobip/dlr`. A 10-minute pull fetches missed reports.
  Inbound "Stop updates"/STOP replies arrive at `/api/wa/inbound` (guarded by `PG_WA_INBOUND_KEY`).
- **Accepted ≠ delivered.** HTTP 200 + `PENDING_ENROUTE` only means Infobip took the message.
- goocampus.in automatic messages (welcome, profile reminders, enquiry, news updates) each have their
  own ON/OFF switch and only send from the **live** service (staging is skipped by
  `RENDER_SERVICE_NAME`). Details belong to the goocampus.in docs.

## 5. SMS OTP fallback — TagSolutions (DLT)

**Code:** `sms_utils.py` (`is_configured`, `send_sms_otp`). Used only for **goocampus.in doctor login**,
sent together with WhatsApp (see [logins-and-sessions](logins-and-sessions.md)).

- India requires **DLT registration**: sender header, route `TRANS` (transactional, never promotional),
  and a DLT-approved template whose text must match `SMS_OTP_TEMPLATE` exactly (the code goes in
  `{#var#}`).
- **IP whitelist gotcha:** the provider accepts calls only from whitelisted IPs. Render's outgoing IPs
  **rotate** within ranges shown at Render → service → Connect → Outbound (on 8 Oct 2026 both services
  showed `74.220.48.0/24` and `74.220.56.0/24`). Whitelist the whole ranges, not single IPs.
- If SMS is not configured or blocked, login still works through WhatsApp (either channel is enough).
- Test: `/admin/diag/sms-test?mobile=…` sends a test code and shows the server's outgoing IP.

## 6. System Health dashboard and bandwidth meter

**`/admin/health`** (admin, top-nav "🩺 Health"; code `routes/health.py`, template `admin_health.html`).
It runs live checks each time it is opened, with **no side effects** (never sends real messages):

| Section | Checks |
|---|---|
| Portal / Operations | Database · R2 storage · Resend email (domain verified) · Infobip WhatsApp · OTP generation |
| Client Journey | new registrations · sales verification · ops verification · contract/refund onboarding. Backlogs show amber, never red |
| goocampus.in | site reachable · portal↔site API key · inquiries · doctor sign-ups · profile sync · predictor/cut-off/mentor data · data-quality checks (course names, seat-matrix totals/lines/links, duplicate courses) |
| jobs.goocampus.in | site reachable |

Known quirks: Infobip's balance endpoint answers **403** for a send-only key, which counts as healthy
(only 401 = bad key).

**`/admin/bandwidth`** (admin, linked from Health; code `routes/bandwidth.py`): a WSGI wrapper counts
the bytes every response sends, grouped by day, Render service, path pattern and caller
(`website` / `bot` / `signed_in` / `public`). Written to `bandwidth_daily` once a minute (never per
request). Does not include goocampus.in's own pages or files served straight from R2.

**External uptime monitor:** not set up yet. Suggested: a free monitor (e.g. UptimeRobot) pinging
`https://goocampus.org/healthz`, `https://goocampus.in` and `https://jobs.goocampus.in`.

## 7. Database tables are created by code — boot-time migrations

There is **no migration tool**. Tables and columns are created by `ensure_*` / `seed_*` / `migrate_*`
functions:

- **At boot:** many are called at module level when `app.py` is imported (scattered through the file,
  next to each feature).
- **At first use:** newer modules use a request-time `_ensure(conn)` guarded by a **once-per-process
  flag** (`_READY`), e.g. `routes/hr_payroll.py`, `core/otp_store.py`, `_ensure_employee_onboarding`,
  `_ensure_cash_expenses`.
- One-time data seeds are guarded by a marker row in `_import_markers` (bump the marker value to rerun).

**Rules (learned the hard way):**
1. **Additive only.** `CREATE TABLE IF NOT EXISTS`, `ALTER TABLE … ADD COLUMN IF NOT EXISTS`. Never
   drop or rename. The database is shared with staging and holds production data.
2. **Never run DDL on every request.** On 17 Nov 2026 a results function ran `ALTER TABLE` on each
   call. `ALTER` takes an exclusive lock even when the column exists, the lock queue jammed the shared
   database, and **live and staging both hung**. Any request-path ensure must be: once per process +
   skip columns that already exist + `SET LOCAL lock_timeout '3s'`.
3. **Cold-start caveat:** on a Render cold start the database may not be ready while `app.py` is being
   imported. A boot migration can then fail silently and never retry. If live shows "relation/column
   does not exist" although the code has the DDL, add a guarded request-time ensure for that
   critical path rather than just redeploying.
4. **Slow-query guard:** `db.get_db()` gives every public `GET /api/pg/*` connection a 25-second
   `statement_timeout`, so Postgres cancels runaway queries instead of leaving them running after
   gunicorn kills a worker.

```mermaid
flowchart TD
    D[Deploy / restart] --> I["import app.py"]
    I --> B["module-level ensure_* / seed_* / migrate_*"]
    B -->|DB ready| OK[tables + columns exist]
    B -->|cold start: DB not ready| SK["error swallowed → migration skipped"]
    SK --> RQ["request hits the feature"]
    RQ --> G{"request-time _ensure()<br/>with once-per-process flag?"}
    G -- yes --> OK
    G -- no --> E500["'relation/column does not exist' 500"]
```

## 8. Scheduled jobs and background work

APScheduler runs **inside each gunicorn worker of each service** (live and staging). Jobs that must not
run twice use a database advisory lock, an idempotent "already sent" stamp, or a **live-only** check
(`RENDER_SERVICE_NAME` not ending in `staging`).

| Job | When (IST) | Where | Guard |
|---|---|---|---|
| NEET-PG PDF auto-publish | 10:00, 13:00, 17:00 | `app.py` `start_neetpg_scheduler` | to verify |
| 30-day client check-in emails | 09:00 daily | `app.py` (`process_thirty_day_checkins`) | `thirty_day_checkin_sent_at` stamp; template switch |
| Probation → permanent reminders | 09:15 daily (also when the Confirmations page opens) | `app.py` `_probation_reminder_job` | `confirmation_reminder_sent_at` stamp |
| goocampus.in WhatsApp sweep (welcome, reminders, enquiries, news) | every 10 min | `pg_admin/wa_nudges.py` | advisory lock + live only + per-message switches |
| goocampus.in held-news WhatsApp | 19:30 (cron 14:00 UTC) | `pg_admin/wa_nudges.py` `evening_run` | advisory lock, claims |
| Counselling deadline reminder emails | 08:00 | `pg_admin/deadline_reminders.py` | live only, OFF by default |
| Server-side news scraping | 10:00, 13:00, 18:30, 23:00 | `pg_admin/news_scraper.py` | OFF unless `NEWS_SERVER_FETCH=1` (the founder's Mac does the fetching) |
| Bandwidth flush | every minute | `routes/bandwidth.py` | in-memory per worker |
| Authority-PDF archive backup to R2 | on demand / after loads | `pg_admin/data/archive.py` `sync_backups` | single lock |

Mac-side scheduled tasks (news fetcher every 3 hours, loaders, audits) are documented with the
goocampus.in docs.

## 9. Backups

| What | How | Status |
|---|---|---|
| PostgreSQL | Render-managed Postgres backups (depends on the Render plan; check Render → Database → Backups) | **to verify** retention and restore steps |
| PostgreSQL (manual) | `_backup_db.py` in the repo: JSONL dump of every table (except the regenerable `mbbs_cutoffs`) to a folder on the founder's Mac. Run with `DATABASE_URL` + `STAMP` set | one-off, run by hand |
| Files | Cloudflare R2 (durable). Authority PDFs are additionally copied to `archive/<season>/<authority>/…` inside R2 | automatic |
| Code | GitHub (portal + website repos) | automatic on push |
| Docs | `docs/` in the repo + a copy on the founder's Mac | see [HANDOVER](../HANDOVER.md) |

Recommendation: confirm Render's automatic daily backups are on, and run `_backup_db.py` (or `pg_dump`)
before any risky data change.

## 10. Recovery runbook

### A. "The site is down"
```mermaid
flowchart TD
    S[goocampus.org not loading] --> H{"/healthz answers?"}
    H -- no --> RD[Render dashboard → live service → Events / Logs]
    RD --> DF{Failed deploy?}
    DF -- yes --> RB["Rollback to the previous deploy in Render<br/>(or push a fix + deploy hook)"]
    DF -- no --> LG{"Logs show WORKER TIMEOUT / SIGKILL?"}
    LG -- yes --> DB["Database jam: look for a recent change running DDL per request,<br/>or long queries; restart the service; fix the code"]
    LG -- no --> RS[Restart the service; check Render status page]
    H -- yes --> HB["Open /admin/health → which check is red?"]
```
- Both live **and** staging hanging together = a **database** problem (they share it).
- goocampus.in may still show cached pages while the portal is down.

### B. "Emails are not sending"
1. Open `/admin/diag/email-test` → note the exact Resend error.
2. "domain is not verified" → Resend dashboard → Domains → goocampus.in → re-add the DKIM/SPF/MX records
   in **DigitalOcean DNS** → Verify.
3. "API key" errors → check `RESEND_API_KEY` exists on **this** Render service (`/admin/diag/config`).
4. Rate limits → `send_email` already retries; large blasts may need batching.

### C. "Uploads / documents / photos are missing or won't open"
1. Render Shell: `python3 -c "from core import storage; print(storage.is_configured(), storage.get_bucket_name())"`.
   `False None` → the 5 `R2_*` env vars are missing on that service (happened on live, 3 Jul 2026). Copy
   them from the other service, save, redeploy.
2. A file path stored as `/static/...` = an old disk upload that was wiped. It cannot be recovered;
   ask for a re-upload.
3. A new feature saving to disk = bug. Change it to R2 (section 2).

### D. "OTP not arriving"
See the table in [logins-and-sessions](logins-and-sessions.md#6-common-problems). Tools:
`/admin/diag/otp-test`, `/admin/diag/sms-test`, Render logs (`OTP send whatsapp: ok=…`).

### E. "Works on staging, broken on live" (or the reverse)
Compare the two services' env vars (`/admin/diag/config` on each), and check `/healthz` shows the commit
you expect on each.

## 11. Changes since July 2026

- **2026-07-16** Client uploads moved from disk to R2 (older disk files lost).
- **2026-07-20/21** Request-time ensures added for payment approvals after cold-start migration skips.
- **2026-07-23** `/healthz` deploy-verification endpoint.
- **2026-08-03/04** `/admin/diag/config`, `/admin/diag/email-test`; employee photos to R2; Resend domain re-verified after the DNS records went missing.
- **2026-08-07** `/admin/diag/otp-test`.
- **2026-09-26** System Health dashboard `/admin/health` (v2 with Client Journey + goocampus.in checks).
- **2026-09-28** SMS OTP fallback + `/admin/diag/sms-test`; Render outbound IP whitelisting needed (Oct).
- **2026-10-22** Bandwidth meter `/admin/bandwidth`.
- **2026-11-17** Outage from per-request DDL; fixes: once-per-process ensures + `lock_timeout`; 25 s `statement_timeout` on public `/api/pg/*` reads; gunicorn 8 threads per worker (`gunicorn.conf.py`).
- **2026-11-18** WhatsApp delivery report (`/whatsapp/delivery`, `/api/wa/dlr/<token>`) and template register.
