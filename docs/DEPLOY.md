# Deployment & Infrastructure Runbook

Last updated: **17 Dec 2026**. Everything you need to deploy, host and operate the GooCampus portal
(goocampus.org), and to recover if the Claude account is unavailable. For hosting details, storage,
email, WhatsApp, SMS, health checks, scheduled jobs and the full recovery runbook, see
[sections/platform-operations.md](sections/platform-operations.md).

> **No secrets in this file.** Deploy-hook URLs, API keys and passwords are **(stored in Render
> dashboard / founder's password manager)**. Earlier versions of this file contained the deploy-hook
> keys. They are in the git history, so **regenerate both deploy hooks** in Render (service → Settings →
> Deploy Hook → Regenerate) and keep the new ones only in the password manager.

---

## Render services (shared PostgreSQL)

| Env | Service name | Service ID | Branch | URL |
|---|---|---|---|---|
| **Live** | `goocampus-hr-portal` | `srv-d7732b3uibrs73a4fj60` | `main` | https://goocampus.org · https://goocampus-hr-portal.onrender.com |
| **Staging** | `goocampus-hr-portal-staging` | `srv-d8bd6t4m0tmc73desvb0` | `develop` | https://goocampus-hr-portal-staging.onrender.com |

- Both services share **one PostgreSQL database**, so a data change on staging affects live, and
  staging's boot runs table migrations against production data.
- Python 3.11 web services, region Oregon, gunicorn (2 workers × 8 threads via `gunicorn.conf.py`;
  `GUNICORN_THREADS=1` reverts to one request per worker). The real start command is set in the Render
  dashboard (`render.yaml` in the repo is older, to verify).
- **No persistent disk**: anything written to the server's disk disappears on the next deploy. Files go
  to Cloudflare R2.
- The goocampus.in website is a **separate** Render service from a separate repo (see the goocampus.in docs).

## Domains

- **`goocampus.org`** = the portal: staff login, client login (`/client/login`), registration invites,
  feedback links (`/feedback/<token>`), partner portal, and the `/api/pg/*` back end for goocampus.in.
  Render custom domain with SSL. `www.goocampus.org` redirects to it.
- **`goocampus.in`** = the public doctor website (Next.js). It does **not** serve portal pages. Never
  put portal/client/feedback links on goocampus.in. The portal's email sender address is on this
  domain (Resend).
- **`jobs.goocampus.in`** = careers site (checked by System Health).
- DNS for the domains is hosted on **DigitalOcean** (the `goocampus.in` domain is registered at
  GoDaddy but its nameservers point to DigitalOcean). Email (Resend) DNS records must be in DigitalOcean.

---

## Who may deploy (working rules)

- **The founder approves every push** (staging and live). Batch work; push at most about twice a day.
- Only **one** session/person promotes to live (the "Portal Dashboard" main session, as of Nov 2026).
  Other sessions push to staging only, then hand over a list of commits, what changed, what was
  checked, and any new tables/columns.
- `develop` contains work that is on staging only. **Never copy all of develop to main** unless every
  change on it is approved for live.

## Deploying

Render's GitHub auto-deploy is **unreliable**, so after every push **trigger the Deploy Hook** for
that service. Hook URLs: **(stored in Render dashboard / founder's password manager)**; Render →
service → Settings → Deploy Hook. Calling the hook (`curl -s "<hook URL>"`) starts a build. A deploy
takes about 3–5 minutes.

### 1. Staging (develop)
```bash
git checkout develop && git pull --rebase origin develop     # keep everyone's commits
git add <only your files>        # never `git add -A` (macOS " 2" duplicate files got committed once)
git commit -m "…"
git push origin develop
curl -s "<STAGING deploy hook URL>"
# wait, then confirm the new commit is serving:
curl -s https://goocampus-hr-portal-staging.onrender.com/healthz   # {"status":"ok","commit":"<sha12>","branch":"develop"}
```

### 2. Live (main) — current method: cherry-pick the approved commits
`main` and `develop` have **different histories** (main gets its own copies of commits), so this is
not a fast-forward.
```bash
git fetch origin
git checkout main && git reset --hard origin/main
git cherry-pick <sha1> <sha2> …          # ONLY the commits the founder approved for live
# resolve conflicts if any; re-run quick checks (python -m py_compile on changed .py files)
git push origin main
curl -s "<LIVE deploy hook URL>"
curl -s https://goocampus.org/healthz    # poll until "commit" = main's new SHA (not develop's)
git checkout develop
```
Older alternative (only when **all** of develop is approved): `git read-tree -u --reset develop` on
main, commit, confirm `git diff --quiet develop` prints nothing, push. If you edit files on main after
staging them, **re-add them and check what is staged** before committing.

### 3. Verify the deploy
- `/healthz` (no login) shows the commit actually serving. Render keeps serving the old instance during
  a build, so a plain "200 OK" is not proof.
- Then open `/admin/health` (admin) and check everything is green/amber.
- If the change added tables/columns: they are created at boot or first use (`ensure_*`). Watch the
  Render logs for errors.

---

## Environment variables (set in Render → service → Environment)

Each service has its **own** copy (no shared environment group), so values drift. The full list of
names and what they are for is in [platform-operations §1](sections/platform-operations.md#environment-variables-names-only).
The essentials:

| Var | Purpose |
|---|---|
| `DATABASE_URL` | Postgres connection (Render-managed) |
| `SECRET_KEY` | session signing key (always set it: the code has a fallback default) |
| `RESEND_API_KEY` | all portal email (Resend) |
| `INFOBIP_API_KEY`, `INFOBIP_BASE_URL`, `INFOBIP_SENDER`, `INFOBIP_DLR_URL` | WhatsApp (Infobip) |
| `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET_NAME`, `R2_ENDPOINT` | file storage (Cloudflare R2, bucket `goocampus-client-docs`) |
| `SMS_*` (6) | SMS OTP fallback for goocampus.in login (TagSolutions, DLT) |
| `PG_API_KEY`, `NEWS_INGEST_KEY`, `SITE_REVALIDATE_URL`, `SITE_REVALIDATE_KEY` | goocampus.in ↔ portal |
| `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` | doctor payments |

> Live was once missing all 5 R2 variables (contracts/documents would not open). If storage, email or
> WhatsApp misbehaves on only one environment, compare its variables with the other
> (`/admin/diag/config`). **Never paste secrets into code, docs or chat**; set them in the Render
> dashboard.

---

## Render web shell (live database access)

Render → service → **Shell** opens a terminal inside the running service with all env vars set.
```bash
python3 <<'PY'
from db import get_db
c = get_db()
print(c.execute("SELECT COUNT(*) AS n FROM plab_clients").fetchone()['n'])
PY
```
Use for read-only checks and founder-approved fixes. **Never modify or delete existing production
data without showing it to the founder first.** During a deploy the shell may reconnect to the new
instance (reload the page). Render logs: Render → service → Logs.

---

## Recovery checklist (starting fresh / Claude unavailable)

1. Get access to: GitHub (portal + website repos), Render (workspace with both services + database),
   Cloudflare (R2), Resend, Infobip, the SMS provider, Razorpay, DigitalOcean (DNS), GoDaddy (domain
   registrar). Credentials: founder's password manager.
2. Clone the portal repo. Live = `main`, staging = `develop`. Read `docs/HANDOVER.md`, then `docs/MAP.md`.
3. Render already builds both services from GitHub. Push + call the deploy hook to deploy.
4. Tables self-create on boot / first use (`ensure_*`), so a fresh database scaffolds itself, but
   **production data lives only in the Render Postgres**. Check Render database backups
   (and see `_backup_db.py` for a manual JSONL dump).
5. If you ever create a new service, set every env var listed above (values from each provider's
   dashboard).
6. For outages, follow the runbook in [platform-operations §10](sections/platform-operations.md#10-recovery-runbook).

## Changes since July 2026
- **2026-07-23** `/healthz` endpoint for deploy verification; Render Pro plan; batch deploys about twice a day with founder approval.
- **2026-11-12** Only the main session promotes to live; other sessions push staging and hand over.
- **2026-11-17** gunicorn threads (`gunicorn.conf.py`, `GUNICORN_THREADS`).
- **Dec 2026** Promotion to live by cherry-picking approved commits (develop carries staging-only work). Deploy-hook keys removed from this file (regenerate them).
