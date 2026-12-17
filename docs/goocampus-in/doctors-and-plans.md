# Doctors, plans & payments

← [Index](README.md). The paid one-to-one session has its own page: [paid-sessions](../sections/paid-sessions.md).

This page covers everything about the **doctor as a customer**: how a doctor signs in, the profile, how the
team sees and categorises doctors, plans and what they unlock, payments, the follow-up CRM, WhatsApp/email
contact, usage analytics and feedback.

---

## 1. Sign-in (WhatsApp/SMS OTP)

**What & why.** A doctor signs in on goocampus.in with a mobile number and a one-time code. No passwords, no
email login. First sign-in = sign-up.

**Who uses it.** Doctors; team members (same login, flagged as team).

```mermaid
sequenceDiagram
    participant D as Doctor
    participant W as goocampus.in
    participant P as Portal /api/pg/otp/*
    participant M as WhatsApp (Infobip) + SMS (TagSolutions)
    D->>W: enters mobile
    W->>P: POST /api/pg/otp/send (X-PG-Key)
    P->>P: store code in pg_otps (5-min)
    P->>M: send WhatsApp + SMS in parallel
    Note over P,M: replies when either is accepted, or after 5 s
    D->>W: enters code
    W->>P: POST /api/pg/otp/verify
    P->>P: match pg_users by LAST 10 digits (oldest row) or create one
    P->>P: new session_token (old device signed out), log pg_login_log
    P->>P: internal client? auto-grant Premium (auto_grant_internal_premium)
    P-->>W: token (30 days) + profile_complete / missing[]
```

- **Code:** `pg_admin/routes/api.py` (`api_pg_otp_send`, `api_pg_otp_verify`, `_pg_user_by_token`,
  `_bearer_token`), `app._send_otp_fast`, `sms_utils.py`, `pg_admin/routes/api_pgcp.py`
  (`auto_grant_internal_premium`).
- **Tables:** `pg_users` (`session_token`), `pg_otps`, `pg_team_sessions` (extra tokens for team), `pg_login_log`.
- **Rules / gotchas**
  - **One device per doctor** (since 2026-10-31). A new sign-in replaces `session_token`, so the old device's
    calls fail. **Team members** (`is_team_member=1`) may use several devices (`pg_team_sessions`).
  - `/api/pg/entitlements` answers `200 logged_in:false` for a dead token (never 401). The website signs the
    doctor out after two of those. A **401 means the site's X-PG-Key is wrong**, not the doctor.
  - SMS works only when the server's outbound IP is whitelisted by TagSolutions. Render egresses from
    `74.220.48.0/24` **and** `74.220.56.0/24`; both ranges must be whitelisted. WhatsApp alone still works.
  - Diagnostics (admin): `/admin/diag/sms-test?mobile=`, `/admin/diag/otp-test?mobile=`,
    `/admin/pg/diag/plan?mobile=` or `?token=`.
- **Env:** `INFOBIP_API_KEY`, `INFOBIP_BASE_URL`, `SMS_*` (six vars, see DEPLOY), `PG_API_KEY`.

## 2. Profile, completeness & profile sync

**What & why.** The doctor's Edit Profile on goocampus.in and the team's doctor page on goocampus.org are the
**same `pg_users` row**. The form is drawn from one field list, the **blueprint**, so adding a field in the portal
makes it appear on the website with no website change.

- **Blueprint:** `PG_PROFILE_BLUEPRINT` in `pg_admin/routes/api.py`. Speciality-interest fields come from
  `pg_admin/data/speciality_interest.py`: course preference MD/MS | DNB | Both, three speciality priorities and
  the fee each would pay per year.
- **APIs:** `GET/POST /api/pg/profile` (X-PG-Key + Bearer). GET returns `{fields, values}`. POST saves only
  blueprint keys.
- **Required fields (code, 2026-12-17):** `PROFILE_REQUIRED = ('name','state','neet_pg_rank')`. Accounts created
  before `PROFILE_RANK_REQUIRED_FROM` (18 Nov 2026 IST) count as complete with name + state. Responses carry
  `profile_complete`, `missing[]`, `name_missing`.
- **Pop-ups the website shows** (server decides when):
  - **Profile pop-up**, free doctors only. Team, Desk, paid/granted plans and PGCP invitees are exempt
    (`profile_gate=false`).
  - **Guidance pop-up**, "complete your profile…": `POST /api/pg/guidance-nudge`
    (`pg_admin/data/guidance_nudge.py`). It also records `profile_shown` / `profile_closed`.
  - **NEET scorecard**, asked once and optional, never mandatory: `GET/POST /api/pg/scorecard`
    (`pg_admin/data/neet_scorecard.py`). Files go to R2 `neet-scorecards/`. The switch is `pg_kv scorecard_gate_on_at`.
  - **Rank confirmation**, one self-correction allowed: see
    [counselling-data → My Allotments](counselling-data.md#7-results-per-round--my-allotments).

```mermaid
flowchart TD
    A[OTP sign-in] --> B[Dashboard opens at once]
    B --> C{Free doctor and profile incomplete?}
    C -- no --> D[Use the dashboard]
    C -- yes --> E[Profile pop-up: name + state, rank optional]
    E --> D
    D --> F{Opens College Predictor without a rank?}
    F -- yes --> G[Edit Profile ?for=predictor, then back with rank prefilled]
    F -- no --> H[Predictor runs]
```

- **History of the rules** (they changed often, so the code is the source of truth):
  - 2026-10-19: sign-up never blocked.
  - 2026-10-20: state required after login.
  - **2026-11-17:** "dashboard first, then profile". Name and state are required, and the rank only for the
    Predictor.
  - 2026-12-04: scorecard made optional, asked once.
  - 2026-12-07: pop-up opens immediately, with no close button.
- **State must always be a dropdown** of the canonical 28 states + 8 UTs (`_canonical_states()` in
  `users_admin.py`). Free-text state broke home-state matching.
  - Clean-up tool: `/admin/diag/pg-states`.
  - Home-state lock backfill: `/admin/pg/diag/home-state`.
- **Names display as "Dr. <name>"** via `format_dr_name` / `| dr_name`. Never store "Dr." in the field.
  Team members show without "Dr.".

## 3. Registered Doctors admin (`/admin/pg/users`)

**What & why.** The team's master list of every doctor who signed in. Grantable to staff via Access Master
(`goocampus_in → users`, also `events`).

**Categories** (mutually exclusive, priority **team > internal > paid > free**, `_category_case()` in
`pg_admin/routes/users_admin.py`):

| Category | Rule |
|---|---|
| team | `pg_users.is_team_member = 1` (explicit flag, never guessed from mobile) |
| internal | a non-cancelled `pg_pgcp_invitations` row with `client_type='internal'`, matched on last-10 mobile |
| paid | active subscription on a priced plan with `price_paid > 0` (plan_kind `paid` or `counselling`) |
| free | everything else |

**Main screens & tabs**
- `/admin/pg/users`: list with type, profile and registration-date filters. It also has a lead-status filter, a
  NEET-qualified column (score ≥ 262, `NEET_QUALIFY_SCORE`), seat-allotment capsules per authority and Excel export.
- `/admin/pg/users/<id>`: doctor profile with plan, saved colleges, counselling states, choice lists, allotments,
  follow-up thread ("Lead History"), profile history and the PGCP banner.
- CRM tabs: `/followups`, `/interested`, `/visits`, `/did-not-pick-up`, `/contacted`, `/converted`
  ([section 8](#8-follow-up-crm-shared-thread)).
- `/admin/pg/users/not-qualified`: not qualified or no rank/score, not allotted, ordered by own activity.
- `/admin/pg/users/activity-log`: logins, logouts, profile changes, one row per doctor, with Excel.
- `/admin/pg/users/speciality-match`: maps old typed specialities onto the dropdown list (preview → Apply).
- `/admin/pg/users/name-from-inquiries`: fills **blank** names from enquiry forms (preview → Apply).
- `/admin/pg/users/whatsapp`: WhatsApp switches/campaigns ([section 9](#9-whatsapp-messages)).
- `/admin/pg/users/paid-sessions`: see [paid-sessions](../sections/paid-sessions.md).
- Actions on a doctor:
  - Save: `/<id>/save`, logged in `pg_profile_edit_log`.
  - Grant plan (`/<id>/grant-plan`), reset usage, cancel subscription.
  - Mark team (`/<id>/set-team`), give Desk access (`/<id>/set-desk`), block.
  - Add a staff member as team: `/admin/pg/users/add-employee` + `/employee-search`.
- Diagnostics: `/admin/pg/diag/team-link` (team accounts ↔ active employees), `/admin/diag/pg-scores` (fill blank
  NEET scores from the result sheet).

**Rules / gotchas**
- **Score fill rule:** fill only a **blank** score where the rank exists. Never "correct" a mismatch, never touch
  score-only rows. Fills are logged as source `result_sheet`.
- Granting a counselling plan to a non-team doctor also creates a PGCP invitation (`ensure_paid_invitation`), so
  the onboarding form opens. Team members get access but no invitation.
- Everything a doctor saves (favourites, states, news follows, choice lists) must be visible on their admin
  profile. This is a founder principle.

## 4. Profile history & activity

- `pg_admin/data/profile_history.py`: `log_changes`, `timeline`, `summary`. It has no own table and reads
  `pg_login_log` (since 2026-10-27), `pg_user_events` (event `logout`) and `pg_profile_edit_log`.
- Doctor-side edits are logged only since **2026-12-03** (earlier ones cannot be recovered).
- Shown on `/admin/pg/users/<id>#history` and `/admin/pg/users/activity-log`.

## 5. Plans, features & entitlements

**What & why.** A **plan** switches on a set of **features**. The website asks the portal what the doctor may
see. Nothing is hard-coded on the site.

| Plan code | Kind | Price (live, 2026-10) |
|---|---|---|
| `pgcp_free` | free (entitlements anchor; old `free` plan retired, kept hidden, never delete) | ₹0 |
| `pgcp_starter` | counselling | ₹29,499 incl. taxes (gst 0) |
| `pgcp_standard` | counselling | ₹99,999 + 18% GST ("Most chosen") |
| `pgcp_premium` | counselling | ₹1,99,999 + 18% GST |

- **Features:** `dash_*` are dashboard gates, e.g. `dash_choice_list`, `dash_extra_state`, `dash_all_states`,
  `dash_cutoff_explorer`, `dash_college_fees`, `dash_choice_home` and `dash_news_follow`. `pgcp_*` are
  counselling services.
- **Engine:** `pg_admin/data/entitlements.py`. It has `effective_plan`, `check`, `consume`, `summary`, and
  `full_news_access`, which gives every non-free plan, team member and Desk account all-state news. Usage is
  bucketed by `period_key`, so there is no reset cron.
- **Only the choice list is hard-enforced** server-side (403 `not_entitled`). Other sections are display-gated by
  the website.
- **Free doctors** may build ONE home-state choice list themselves. They get no auto-build, and the team cannot
  edit it.
- **Authority access:** free doctors see MCC + their home state (+ RIMS for the North-East). Everyone else sees all
  states (`api_authorities._doctor_access`).
- **Admin:**
  - `/admin/pg/plans`: plan designer, GST %, duplicate, toggle.
  - `/admin/pg/plan-features`: the tick grid.
  - `/admin/pg/plans/compare.json`.
- **Website APIs:**
  - `GET /api/pg/plans`, which includes `gst_percent` and `price_incl_gst`.
  - `GET /api/pg/entitlements`, with plan + features at the top level.
  - `POST /api/pg/entitlements/consume`.
  - `GET /api/pg/choice-entitlement`.
  - Contract: `pg_admin/PRICING_API_CONTRACT.md`.
- **Tables:** `pg_plans`, `pg_features`, `pg_plan_features`, `pg_subscriptions`, `pg_usage_items`.

> ⚠️ **Gotcha — saving a plan rewrites its feature matrix.** The form must carry the full matrix. Since
> 2026-10-01 `plan_save` leaves features alone if no `feat_*` fields are sent. Edit plans only through the modal
> UI. Never re-run the one-time PGCP seed to "restore" — the founder edited the live matrix.

## 6. Coupons & Razorpay checkout

```mermaid
flowchart LR
    A[Doctor picks plan + coupon] --> B["POST /api/pg/coupons/validate<br/>(read-only price)"]
    B --> C["POST /api/pg/checkout/create-order<br/>payable = (price − discount) × (1 + GST%)"]
    C -->|coupon covers all| F[subscription active, no charge]
    C --> D[Razorpay popup on website]
    D --> E["POST /api/pg/checkout/verify<br/>HMAC check → pg_subscriptions + burn coupon + pg_orders paid"]
    E --> G[entitlements unlock at once]
```

- **Coupons** (`/admin/pg/coupons`): fixed or %, with cap, minimum, validity, limits and first-time-only. A coupon
  can be limited to particular plans (`pg_coupon_plans`).
  - Maths: `pg_admin/data/coupons.py` (`compute_discount`, `validate`, `redeem`).
  - Ledger: `pg_coupon_redemptions`.
  - Coupon dates are compared in IST.
- **Checkout:** `api_pg_checkout_create_order` / `api_pg_checkout_verify` in `pg_admin/routes/api.py`. Calls the
  Razorpay REST API with `requests` and checks the signature with stdlib HMAC. Verify is idempotent. Ledger table:
  `pg_orders` (stores `gst`).
- **The secret stays on the portal.** `RAZORPAY_KEY_ID` + `RAZORPAY_KEY_SECRET` are set on the goocampus.org
  service only. The website gets the public key id from the create-order reply.
- **Health check:** `/admin/pg/pay-test?amount=` makes a real ₹-order and verifies the signature without creating a
  subscription. Razorpay is set so the **customer bears the gateway fee**.
- **History:**
  - 2026-08-04 checkout live.
  - 2026-09-24 verified with a live ₹1 payment.
  - 2026-09-30 GST added on top at payment.

## 7. PGCP packages, onboarding & instalments (team-sold plans)

**What & why.** When the team sells counselling in person, the price is negotiated and often paid in parts.
**Online** purchase is always full payment. **Team invites** carry a package.

```mermaid
flowchart TD
    I["Team creates invite<br/>/admin/pg/pgcp/create<br/>client_type paying | internal"] --> E[Branded invite email]
    E --> L[Doctor signs in with same mobile]
    L --> O["4-step onboarding form<br/>GET/POST /api/pg/pgcp/onboarding + /submit"]
    I --> P["Package: list price − discount/coupon,<br/>GST plus | inclusive, final override"]
    P --> Pay["Record instalments<br/>/admin/pg/pgcp/&lt;id&gt;/payments"]
    Pay --> S{balance}
    S -- "0" --> Paid[status paid]
    S -- ">0" --> PP["part_paid = FULL plan access"]
    PP --> Bal["Doctor: Settings → Balance due → Pay now<br/>/api/pg/my-plan-payments/balance/*"]
```

- **Code:** `pg_admin/data/pgcp_package.py` (`compute_package`, `add_payment`, `summary`, `refresh_status`, legacy
  rule), `pg_admin/routes/pgcp_admin.py`, `pg_admin/routes/api_pgcp.py`, `pg_admin/routes/my_payments.py`.
- **Admin:**
  - `/admin/pg/pgcp`: invites, progress, submissions, client search over `plab_clients`.
  - `/admin/pg/pgcp/<id>/payments`.
  - `/admin/pg/payments` (+ `/export`): all PG money, team packages + online.
- **APIs:** `/api/pg/pgcp/onboarding[/submit]`, `GET /api/pg/my-plan-payments`, and
  `/api/pg/my-plan-payments/balance/create-order` + `/verify`. These use `pg_pgcp_balance_orders`, **not**
  `pg_orders`.
- **Tables:** `pg_pgcp_invitations`, `pg_pgcp_onboarding`, `pg_pgcp_payments`, `pg_pgcp_payment_log` (append-only),
  `pg_pgcp_balance_orders`.
- **Rules:**
  - Internal clients (other GooCampus pathways) get Premium free, auto-granted on sign-in with source
    `internal_auto`.
  - The ~50 legacy invites read as before until the team records a payment.
- **Self-test:** `GET /api/pg/desk/selftest?only=pgcp` (X-News-Key, counts only).

## 8. Follow-up CRM (shared thread)

**What & why.** One follow-up history per **person**, keyed by last-10 mobile **or** email. It is shared between
the Registered-Doctor profile, Sales → Inquiries and Management/NRI Inquiries, so a call logged in one place shows
everywhere.

- **Code:** `pg_admin/followups.py` (`add_followup`, `current_state`, `statuses_for`, `crm_rows`, `crm_counts`,
  `week_bucket`); views in `users_admin.py`; Sales side in `app.py` (`sales_inquiry_*`).
- **Statuses:** New (automatic) / Did not pick up / Contacted / Follow-up / Interested / Not Interested / Converted.
  Next follow-up = date + time slot.
- **Tabs:** Follow-ups and Interested are grouped by week (Overdue / This / Next / Later). Office Visits,
  Converted ("Plan converted to" + "Converted by") and the rest are flat lists.
- **Table:** `pg_followups` (current state is derived from the latest entry; no state table).
- **Gotcha:** "Converted by" = whoever set the status, not the counsellor/lead owner.

## 9. WhatsApp messages

**What & why.** Automatic WhatsApp messages from Meta-approved templates, sent through Infobip. Each message type
has its own ON/OFF switch and audience.

| Message | Template | When |
|---|---|---|
| Welcome | `welcometogoocampus` | once, when a new doctor has name + state |
| Profile reminder | `gc_profile_incomplete_v2` (v1 retired) | 15 min and 24 h after sign-up if name/state missing (max 2) |
| Enquiry | `gc_enquiry_account` | once per mobile after any website enquiry (`POST /api/pg/lead`) |
| News update | `gc_daily_account_update` (**Marketing** category → Meta frequency caps) | with the news email: first email of the day sends at once, later ones held to ~7:30 pm IST. Free doctors at most once per 48 h. |

- **Code:** `pg_admin/wa_nudges.py` (10-min sweep, 14:00 UTC evening run, live service only, advisory locks,
  `TEMPLATE_BUTTONS`), `wa_campaigns.py` ("who gets it" + group sends), `wa_delivery.py` (delivery reports),
  `wa_registry.py` (template register seed).
- **Admin:**
  - `/admin/pg/users/whatsapp`: switches, audience, test send, opt-outs.
  - `/admin/pg/users/whatsapp/send`: send any approved template to a filtered group (preview + confirm count,
    max 5,000).
  - `/whatsapp/delivery`: delivery report.
  - `/whatsapp/templates`: the register of approved templates.
- **Endpoints:** `/api/wa/inbound?k=` (STOP → opt-out; env `PG_WA_INBOUND_KEY`), `/api/wa/dlr/<token>`.
- **Tables:** `pg_wa_nudge_log` (UNIQUE user+kind = no double sends), `pg_wa_campaigns`, `pg_wa_optout`,
  `pg_wa_news_done`, `pg_wa_news_hold`; switches in `pg_kv` (`wa_nudges`, `wa_enquiry`, `wa_daily` + `_since`).
- **Gotchas:**
  - Only accounts created **after** a switch was first turned on get welcome/reminder messages.
  - A template with quick-reply buttons must be listed in `TEMPLATE_BUTTONS`, or Infobip rejects it (code 7008).
  - **Never deploy while a blast is running**, because a restart kills the background send thread.
  - Approved template text cannot be edited. New wording = new template + update `wa_registry.KNOWN`.

## 10. Usage analytics

- **Website GA4** (measurement id in the website repo). Reports are in Google Analytics only.
- **Portal Dashboard Analytics** `/admin/pg/analytics` (`pg_admin/routes/analytics_admin.py`):
  - Shows visit days, visits (30-min gap rule), today / live now, section reach, the free/paid/internal/team
    split, top doctors (+ Excel `/admin/pg/analytics/doctors.xlsx`) and email opens/clicks per campaign.
  - Team is excluded unless `?team=1`.
- **Ingest:**
  - The website posts `POST /api/pg/track` → `pg_user_events`.
  - OTP verify logs `pg_login_log`.
  - Email open pixel `/e/o/<token>.gif` and click redirect `/e/c/<token>` (`pg_admin/email_tracking.py`) →
    `pg_email_log`.
- **Bandwidth:** `/admin/bandwidth` (portal-wide, `routes/bandwidth.py`), after Render's 25 GB/month limit was
  hit on 2026-10-22.

## 11. Doctor feedback

- **What & why:** one feedback per doctor (editable). It **auto-opens once** when the doctor has a seat or 3+
  visit days, and a button is available any time.
  - 4–5★ → Google review invite.
  - 1–3★ → status "Call back" + bell to admins → the team marks it Resolved → invite on the next visit.
  - The founder chose to invite only happy doctors after being warned that Google discourages review gating.
- **Code:** `pg_admin/routes/feedback.py` (`LIKE_OPTIONS` = the tick-box list the website renders as-is).
- **APIs:** `GET/POST /api/pg/my/feedback` (`?peek=1` has no side effects), `/api/pg/my/feedback-prompt`,
  `/api/pg/my/review-click`.
- **Admin:** `/admin/pg/feedback` (+ download), grantable as `goocampus_in → doctor_feedback`.
- **Table:** `pg_feedback`; `pg_users.feedback_prompt_closed_at` / `feedback_given_at`.

## 12. Announcement emails (one-off campaigns)

- `pg_admin/announce_email.py` + `POST /api/pg/announce` (X-News-Key): modes `status` | `test` | `all`. `all`
  needs the confirm text `SEND <key>`. `pg_announcement_sends` blocks repeats.
- **Rule:** announcements go to **free** doctors only, never paid/internal/team/Desk/staff.
- Examples: `mcc_r1_final_2026` (2026-10-26), `nq_update_profile_2026` (2026-12-03).

## Dated history (this area)

- 2026-07-24 OTP login.
- 2026-07-29 plans/coupons/admin.
- 2026-08-04 profile sync + Razorpay.
- 2026-09-22 entitlements response-shape bug fixed (the plan showed Free).
- 2026-09-28 categories + team management + Access Master.
- 2026-09-30 GST at checkout.
- 2026-10-05/06 shared follow-ups + CRM tabs.
- 2026-10-16 PGCP packages + instalments + online balance pay.
- 2026-10-26 feedback.
- 2026-10-27 analytics rebuilt.
- 2026-10-31 one-device login.
- 2026-11-17/20 WhatsApp messages + frequency rules.
- 2026-12-03 profile history + speciality interest.
- 2026-12-04 not-qualified tab, scorecard, guidance pop-up.
