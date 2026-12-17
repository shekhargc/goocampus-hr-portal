# Client Dashboard, App (PWA), Push, Live Chat & Welcome Call

> New page, written **2026-12-17**. How a client **gets** here (invite → form → verification) is in
> [client-portal-registration.md](client-portal-registration.md).

## What it is for (plain English)

After registering, a doctor logs in at **goocampus.org/client/login** and sees their own
dashboard. It works like a small app:

- their plan and counsellor;
- payments (what was received, what is due);
- the services delivered so far;
- their documents, agreements and CV;
- the welcome-call booking;
- a **chat** with the Operations team.

They can install it on their phone's home screen as an app and receive **notifications**.

The Operations team sees each client's online status. They answer chats from a shared inbox,
on desktop or in their own mobile app.

## Who uses it and the permissions

| Who | How they get in |
|---|---|
| Client | `client_accounts` login: mobile + password, or WhatsApp/SMS OTP. `@client_required`. Sessions last 30 days |
| Ops team: chat inbox | Operations menu → Client Chat (`/operations/chat`) |
| Ops team: mobile app | `/staff/*` PWA (chat + read-only profiles) |
| Admin: dashboard access, rollout, preview, test client, push test | `is_admin` (the `/admin/client-access` route checks `is_admin` itself) |

### Who can use the dashboard (access + rollout)

`/admin/client-access` (`admin_client_access`) controls access:

1. **Pathway rollout switch** (`client_dashboard_pathways`): a pathway that is OFF shows
   clients a friendly "coming soon" page (`client_dashboard_unavailable.html`). As of Oct 2026
   only Standard Consulting was ON. **Current state: to verify on the page.**
2. **Account status**: only clients **In Process** or **On Hold** keep access. Completed,
   Dropped, Switched and other statuses lose it automatically.
3. **Per-client on/off toggle** (`/admin/client-access/<acct_id>/toggle`). The list also shows
   last login, platform (web/app), online now, and whether push is enabled.

Clients **still registering** are always let through, whatever the rollout switch says, so
they can finish their form (`_client_access_state`). The onboarding gate runs **before** the
rollout check.

## How the dashboard decides what to show

```mermaid
flowchart TD
    L[Client logs in<br/>/client/login] --> D[/client/dashboard/]
    D --> G{_client_gate_status}
    G -->|contract pending| C[/client/contract/]
    G -->|refund pending| R[/client/refund-policy/]
    G -->|welcome call not requested<br/>standard flow| W[/client/welcome-call/]
    G -->|nothing pending| A{Pathway rolled out<br/>and access ON?}
    A -->|no, and not still registering| U[Coming soon page]
    A -->|yes| P{Main registration submitted?}
    P -->|no| O[client_dashboard_onboarding.html<br/>finish photo / form / documents]
    P -->|yes| S[client_dashboard.html<br/>full app shell]
```

The "primary" registration is the newest **non-add-on** registration. A combined client's AMC 1
add-on never becomes primary (bug fixed 2026-09-25).

## The dashboard sections (`templates/client_dashboard.html`)

| Section (`#sec-…`) | What the client sees | Server pieces |
|---|---|---|
| Overview | greeting, plan + counsellor card (from the employee record), journey bar, latest CV card | `client_dashboard`, `_build_client_timeline` |
| My Profile | tabs Personal / Family / Academic with per-section Edit/Save, photo change | `/client/profile/save`, `/client/upload-plab-doc` |
| Payments | instalments: Amount + 18% GST = Total, Received vs Due (₹ or A$). AMC MCQ clients see only instalments paid. "Not receivable" instalments are hidden | `client_dashboard` (inst loop) |
| Service Delivery | collapsible "What's included" (plan deliverables from Packages) + delivered services | `package_services` |
| Documents | uploaded documents and requests from ops (upload straight from a request) | `/client/upload-doc/<reg_id>`, `/client/plab-doc/<id>/file` |
| Agreements | contract (view) + refund policy with agreed date/time in IST | `/client/contract/view`, `/client/refund-policy` |
| Welcome Call | request a slot / confirm a proposed time / see the confirmed call | `/client/welcome-call*` |
| Messages | live chat with Operations, unread dot | `/client/chat/*` |
| Settings | change password, enable notifications, install app, log out | `/client/change-password`, `/client/push/*` |

**Editing rules:**
- Personal and family details lock once Ops has verified.
- **Academic always stays editable** and syncs both ways with the ops profile
  (`core/academic_sync.py`).
- Names are cleaned (no "Dr. Dr."); greetings say "Doctor".

**Journey bar** (`_build_client_timeline`): Welcome Email → Welcome Call → Onboarded → 30-day
Check-in. The check-in is projected on working days, skipping weekends and the holidays table.
The welcome kit was removed from the bar in July 2026.

## Welcome call flow

Columns on `client_registrations`: `wc_status`, `wc_pref_*` (client preference),
`wc_scheduled_date/_time`, `wc_by` (caller), `wc_confirmed`, `wc_confirmed_at`,
`welcome_call_hold`, `wc_hold_note`; plus `onboarding_closed`.

```mermaid
flowchart TD
    S[Sales picks at closure:<br/>standard / hold + reason / already completed] --> V{Ops verified?<br/>and not on hold}
    V -->|no| H[Client sees nothing / 'pending'<br/>held = section hidden]
    H -->|Sales releases hold<br/>/admin/client/&lt;id&gt;/welcome-call/hold| V
    V -->|yes| Q[Client requests a slot<br/>weekdays, 30-min slots 10:00–18:00<br/>/client/welcome-call/request<br/>wc_status=requested]
    Q --> N1[Email: sales member + Ops]
    Q --> O{Ops}
    O -->|confirm| CF[wc_confirmed=1<br/>/admin/client/&lt;id&gt;/welcome-call/confirm]
    O -->|propose another time| PR[wc_status=proposed<br/>/admin/client/&lt;id&gt;/welcome-call/propose]
    PR -->|client confirms<br/>/client/welcome-call/confirm-proposal| CF
    O -->|call already happened offline| AC[/admin/client/&lt;id&gt;/welcome-call/complete<br/>no email to client/]
    CF --> E[Client: branded email + .ics invite<br/>+ app push · Team: notice to sales + ops + caller]
    CF --> CO[After the call: Complete onboarding<br/>/admin/client/&lt;id&gt;/onboarding/complete<br/>onboarding_closed=1]
    AC --> CO
```

Rules:
- The **hold** card lives on the Sales tab of `/admin/client/<id>` and the booking card on the
  Operations tab. Only the lead's sales member can hold or release.
- A proposed or confirmed call cannot be re-held.
- `.ics` invites are built by `_welcome_call_ics` (IST → UTC). There is no Google Calendar
  integration.
- The shared sender `_notify_welcome_call_confirmed(reg_id)` is used both by ops-confirm and by
  client-confirm-proposal.

## Contract / refund onboarding gate

The client must agree to the **contract** (only if sales uploaded one) and then the **refund
policy** before the dashboard unlocks. This applies to registrations with `onboarding_gated=1`
(created from 2026-07-09). Full detail in
[client-portal-registration.md](client-portal-registration.md#3-post-submit-gate-contract--refund-policy--welcome-call).
Agreements are stored in `client_agreements` (type `contract` / `refund_policy`, typed name, time, IP).

## PWA: installable app

- Manifest `/client/manifest.webmanifest`: icons 192/512/maskable with white backgrounds; the
  icon file names are versioned to beat the iOS icon cache.
- Service worker `/client/sw.js`: scope `/client/`, offline shell, push handlers.
- An **Install app** button (Android prompt, iPhone "Add to Home Screen" how-to) on the login
  page and the dashboard. `/get-app` shows a QR code and install guide.
- The Ops team has its own PWA under `/staff/` (`/staff/manifest.webmanifest`, `/staff/sw.js`,
  `/staff/chat`, `/staff/clients`, `/staff/client/<reg>`, `/staff/settings`) with its own push.

## Web push notifications

- VAPID keys are **generated automatically** and stored in the `push_config` table, so nothing
  needs pasting.
- Client subscriptions are stored in `client_push_subscriptions`
  (`/client/push/key`, `/client/push/subscribe`, `/client/push/unsubscribe`).
- Sending is done by `send_client_push(conn, account_id, title, body, url, tag)` in app.py.
- Triggers today:
  - welcome call confirmed;
  - **document requested** by ops;
  - **instalment approved** ("Payment received");
  - **chat reply** from ops.
- On iPhone, push works only when the app is **installed** to the home screen (iOS 16.4+).
- Test page: `/admin/push-test` (admin; to verify it still exists).

## Live chat (client ↔ Operations)

- Messages are stored in `client_chat_messages`, keyed by client `account_id`, with full history.
- **Client side**: Messages section. It polls `/client/chat/messages` every few seconds and
  sends with `/client/chat/send`; `/client/chat/unread` drives the unread dot. iOS inputs don't zoom.
- **Ops side**: shared inbox `/operations/chat` (live unread badge from
  `/operations/chat/unread-count`), one thread per client at `/operations/chat/<account_id>`.
  **Every ops reply is stamped with the employee's name.** An ops reply sends a push to the client.
- **Presence**: the dashboard sends a heartbeat (`/client/heartbeat`), which updates
  `client_accounts.last_seen_at`. Online = seen in the last 2 minutes. A badge shows on all 6
  ops profiles (`_client_presence_badge.html`, `/operations/presence/by-reg/<reg>`).

## Resume / CV

- **Only the team uploads** CVs; clients cannot.
- Each upload is a new **version** in `client_resumes` (registration_number, client_id, pathway,
  version, r2_key, filename, uploaded_by, notes, uploaded_at). Files are in R2. Nothing is ever deleted.
- **Ops profile panel** (`_ops_client_resume.html`) on the AMC, Consulting, UAE, Portfolio and Training profiles. The UK/PLAB profile (`ops_plab_dashboard.html`) does **not** include it yet; the hero View CV button is on all pathways:
  - upload a new version with an optional note
    (`/operations/client/<client_id>/resume/upload`);
  - view or download the latest or any version (`.../resume/view[/<version>]`, `.../resume/download[/<version>]`).
  - The profile hero shows **View CV** when one exists.
- **Client dashboard**: a "Your Resume / CV" card with the **latest only**
  (`/client/resume/view`, `/client/resume/download`).
- **Hub** `/operations/resumes`: every client with a CV, with type-ahead search.

## Documents on R2

Render (the host) has **no persistent disk**. Anything saved to the server's own folder vanishes
on the next deploy; client documents were lost this way in July 2026. All client files therefore
go to **Cloudflare R2** through `core/storage.py`. That covers photos, documents, contracts,
CVs and contract zip exports.

| Action | Route |
|---|---|
| Client uploads (registration) | `/client/upload-doc/<reg_id>` → `_store_client_upload(...)` → `client_documents.file_path` = R2 key. Re-uploading the same type replaces the old row |
| Client uploads after verify (photo etc.) | `/client/upload-plab-doc` → `plab_client_documents` (falls back to `client_documents` before verification) |
| Client views a file | `/client/doc/<id>/file`, `/client/plab-doc/<id>/file` (own files only) |
| Staff views a registration file | `/admin/client-doc/<id>/file` |
| Contract PDF reader | `/client/contract/file` streams the bytes same-origin (`storage.download_bytes`) so PDF.js works without R2 CORS; `/client/contract/view` = signed link |

At Ops verification, registration documents, photo and contract are **copied** into
`plab_client_documents` for the ops profile (only if not already there).

The R2 bucket and credentials are set by environment variables (names in [DEPLOY.md](../DEPLOY.md)).
The live service once lacked them, and contracts/documents would not load.

## Admin helpers

| Tool | URL | Notes |
|---|---|---|
| View as client (read-only) | `/admin/preview-clients` → `/admin/view-as-client/<acct_id>` (exit `/admin/exit-client-preview`) | every change is blocked while previewing |
| One-click test client | `/admin/test-client` | reversible. **Staging and live share one database**, so delete it after use (`/admin/maintenance/purge-client`). Its login details are in the code; do not copy them into docs |
| Client access / rollout | `/admin/client-access` | see above |

## Main code

app.py: `client_dashboard`, `_client_gate_status`, `_client_access_state`,
`_client_dashboard_allowed`, `admin_client_access`, `client_profile_save`, `client_heartbeat`,
`client_chat_*`, `ops_chat_*` (`/operations/chat*`), `send_client_push`, `client_push_*`,
`client_manifest`, `client_sw`, `client_welcome_call_*`, `admin_client_welcome_call_*`,
`_notify_welcome_call_confirmed`, `_welcome_call_ics`, `_build_client_timeline`,
`build_client_resume_ctx`, `ops_client_resume_*`, `client_resume_*`, `ops_resumes_hub`,
`_store_client_upload`. Also `core/storage.py`, `core/academic_sync.py`.
Templates: `client_dashboard.html`, `client_dashboard_onboarding.html`,
`client_dashboard_unavailable.html`, `client_welcome_call.html`, `client_contract.html`,
`client_refund_policy.html`, `admin_client_access.html`, `ops_chat_inbox.html`,
`ops_chat_thread.html`, `staff_*.html`, `_client_presence_badge.html`,
`_ops_client_resume.html`, `ops_resumes_hub.html`.

## Tables

`client_accounts` (`last_seen_at`, `last_login`, `last_platform`, `is_active`) ·
`client_registrations` (`wc_*`, gate fields) · `client_onboarding` · `client_agreements` ·
`client_documents` · `plab_client_documents` · `client_doc_requests` · `client_chat_messages` ·
`client_push_subscriptions` · `push_config` · `client_dashboard_pathways` · `client_resumes`.
(Staff-app push storage: to verify the table name.)

## Gotchas

- **Never `file.save()` to local disk.** Use R2.
- Logout was once hidden behind the mobile bottom bar. Log out is also in Settings.
- The admin preview's "onboarded" badge uses `BOOL_OR(form_status='submitted')`, so it can still
  mislabel combined clients.
- Client and employee sessions share `session['user_id']`. The `is_client` / `is_active` checks
  prevent cross-account access (security fix 2026-08-19). See
  [access-permissions.md](access-permissions.md).
- The `/admin/client-access` link shows in the Clients sidebar for the `clients / registrations`
  grant, but the route itself requires `is_admin`.

## Changes since July 2026 (dated)

- **2026-07-09/10** Contract + Refund Policy gate with in-portal PDF reader.
- **2026-07-13/14** Hybrid welcome call (client requests, ops confirms, .ics invite).
- **2026-07-16** Welcome call gated until ops-verified; hold; reschedule thread; journey bar without kit; documents moved to R2; mandatory ID upload.
- **2026-07-18** Duplicate documents on the dashboard fixed.
- **2026-07-22** Sales picks welcome-call handling at entry; welcome call mandatory in the standard flow.
- **2026-07-30** SaaS dashboard (Phase 1); admin "view as client"; tabbed editable profile; academic always editable + synced; **PWA** (icons, service worker, install button); **web push**; **live chat** + presence + online badge; test client tool.
- **2026-07-31** Ops mobile app (`/staff`); client dashboard access admin (rollout + per-client toggle + In Process/On Hold only).
- **2026-08-05** Client WhatsApp OTP login; client-login-first homepage; `/get-app` QR page.
- **2026-08-13** Crop-safe app icons; clearer Android install steps.
- **2026-08-19** Security: client sessions can no longer resolve as employees.
- **2026-08-28** Resume/CV: versioned uploads, profile panel, View CV button, dashboard card, Resumes hub.
- **2026-09-23** "Welcome call already completed" action; post-call "Complete onboarding" step.
- **2026-09-25** Dashboard picks the main registration, never the combo add-on.
- **2026-10-08** A$ vs ₹ display; AMC MCQ shows instalments only; new invitees never blocked by "coming soon".
- **2026-11-12** Login OTPs kept server-side.
- **2026-12-16** "Not receivable" instalments hidden from the client's due list and total.
