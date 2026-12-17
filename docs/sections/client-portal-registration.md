# Client Portal: Registration, Verification & Onboarding

> Last full review: **2026-12-17** (previous version 2026-07-09). What the client sees **after**
> onboarding (dashboard, app, chat, welcome call, documents) is in
> [client-dashboard.md](client-dashboard.md). Money is in [payments-refunds.md](payments-refunds.md).

## What it is for (plain English)

This is the path a doctor follows from "sales closed the deal" to "Operations is serving them":

1. The doctor gets an **invitation link** and creates an account.
2. They fill a **registration form**: photo, personal details, parent/guardian, academics,
   documents, then Submit.
3. They digitally **agree to the contract and the refund policy**, then book their **welcome call**.
4. The **sales member** checks the registration (Sales Verification).
5. **Operations** checks it (Ops Verification). This creates the client's **master record**
   (`plab_clients`), gives them a registration number in their pathway, and sends the welcome email.
6. The welcome call happens. Ops closes onboarding and the client is live in their pathway.

Everything runs on **goocampus.org**. Never use goocampus.in for client links: that is the
separate NEET-PG doctor website.

## Who uses it and the permissions

| Who | What they do | Gate |
|---|---|---|
| Client (doctor) | register, fill form, agree, book welcome call | `client_accounts` login, `@client_required` |
| Sales member (the lead's counsellor) | Sales Verification ("Fill Details") | Access Master `sales / sales_verification`, **and** must be the registration's `counsellor_id` (or admin) |
| Operations | Ops Verification, request documents, book the welcome call, complete onboarding | Access Master `sales / ops_verification` (or legacy `clients / internal_transfers` edit). Since **2026-12-16** the verify/request-docs action itself refuses everyone else |
| Admin | everything, plus the client admin hub | `is_admin` |

Client admin pages under the **Clients** sidebar (`clients_sidebar_base.html`):

| Grant | Page |
|---|---|
| `clients / registrations` | All Clients list `/admin/clients`, Client Dashboard Access `/admin/client-access` |
| `clients / invitations` | `/admin/client-invitations` |
| `clients / form_config` | `/admin/client-form-config` |
| `clients / welcome_kit` | `/admin/welcome-kit` (the kit is no longer sent; page kept) |

**Do not** lock the single-client page `/admin/client/<id>` or the verify actions behind
`clients / registrations`. Verifiers reach them from the queues and usually do not hold that grant.
This broke verification once (2026-08-07).

## The whole journey

```mermaid
flowchart TD
    A[Sales saves Closed Client<br/>see sales.md] --> B[(client_invitations<br/>token · closure_metadata · contract_path)]
    B -->|WhatsApp link| C[/client/register/&lt;token&gt;<br/>mobile + password/]
    C --> C2[(client_accounts + client_registrations<br/>form_status=draft, onboarding_gated=1,<br/>plan/package/instalments pre-filled)]
    C2 --> P[Photo-first gate:<br/>upload photograph]
    P --> F1[Step 1 Personal<br/>country-code phones · state→city · Parent/Guardian]
    F1 --> F2[Step 2 Academic<br/>progressive-disclosure cascade]
    F2 --> F3[Step 3 Documents<br/>Passport/Aadhaar ID required]
    F3 --> SUB[Review and Submit<br/>client_submitted_at = now]
    SUB --> N1[Email: sales member + Ops + Mgmt]
    SUB --> G1[Contract agree<br/>if sales uploaded one]
    G1 --> G2[Refund Policy agree]
    G2 --> G3[Book welcome call<br/>unless held / already done]
    SUB --> SV[Sales Verification<br/>/verifications/sales]
    SV -->|sales_completed=1| OV[Ops Verification<br/>/verifications/ops]
    OV -->|request documents| RD[client_doc_requests<br/>+ email + push] --> OV
    OV -->|confirm| M[(plab_clients master<br/>pathway + product stamped<br/>docs copied)]
    M --> WE[Welcome email to client<br/>+ team 'client onboarded' note]
    M --> WC[Welcome call confirmed<br/>.ics invite]
    WC --> DONE[Complete onboarding<br/>onboarding_closed=1]
```

## Step by step

### 1. Invitation and account (`client_register`, app.py)

- The link is `https://goocampus.org/client/register/<token>`. It works only while the
  invitation is `pending`.
- The client enters mobile + password (min 4 chars) + name. India numbers must be 10 digits.
  Other countries (from the invitation's `country_code`) need at least 6.
- If the mobile already has an account **with the same email**, the new password and name
  are applied (second pathway, or a re-registration). If the email **differs**, registration
  is refused, so nobody can take over another client's account.
- A `client_registrations` row is created with:
  - plan, package, discount, 4 instalments, lead source and notes taken from the invitation's
    `closure_metadata`;
  - the contract path, the country code and `onboarding_gated=1`;
  - a registration number from `core/registration.py`.
- Per-pathway number prefixes (`<FY>` = Indian financial year like `26-27`, sequence resets each FY):

  | Pathway | Prefix |
  |---|---|
  | UK / PLAB (UK PGCP) | `GCUKIP/<FY>/NNN` |
  | Australia (AMC) | `GCAUSIP/<FY>/NNN` |
  | UAE | `GCUAE/<FY>/NNN` |
  | Consulting | `GCCSS/<FY>/NNN` |
  | Portfolio | `GCPPLUS/<FY>/NNN` |
  | Training | `GCTRN/<FY>/NNN` |

  The pathway is guessed from the **product name** (keywords).
- The same request also:
  - applies the Sales close date (`sales_close_date`), the deal currency (`pay_currency`) and
    the welcome-call mode (`hold` / `completed`);
  - auto-closes the matching sales leads;
  - creates the combo add-on registration (below).
- The client is logged in automatically and sent to the dashboard, which routes them into the form.

### 2. The registration form (`client_form`, `/client/form/<reg_id>`, `client_form.html`)

- **Photo first:** the form does not open until a `client_documents` row with doc_type
  "Photograph" exists.
- Fields come from **`client_form_configs`** (per product, `role='client'`, `is_visible`,
  `display_order`), managed at `/admin/client-form-config`. Submits may write only
  whitelisted columns (`_CR_FORM_COLS` for personal, `_CA_FORM_COLS` for academic).
- **Phones** (`mobile`, `whatsapp`, `whatsapp2`, parent phones): a country-code picker fed by the
  central `countries` table (`core/geo_data.py`, 152 countries). India +91 = exactly 10 digits.
- **State → City**: selects. Cities load from `/client/api/cities?state=`. States are cleaned to
  36 Indian states/UTs.
- **Parent / Guardian** block (custom, not config-driven): a radio picks Parents or Guardian,
  then granular first/last/email/phone fields. Columns `guardian_type`, `father_*`, `mother_*`,
  `guardian_*` exist on both `client_registrations` and `plab_clients`.
- **Academic cascade** (`initAcademicCascade`): IMG/FMG → college (+ country dropdown for FMG)
  → MBBS status → internship → hospitals (add another) → gap months + reason → working status
  → specialities. Hidden fields lose `required`. Field order is fixed by boot seed
  `seed_academic_field_order()`.
- **Documents**: upload per doc type (re-uploading the same type replaces it). Files go to
  **Cloudflare R2**, never the server disk. See [client-dashboard.md](client-dashboard.md#documents-on-r2).
- **ID gate**: Submit requires a Passport or Aadhaar upload.
- **Submit** sets `form_status='submitted'` and `client_submitted_at` and emails the sales member +
  Ops + Management (`_notify_client_submitted`).
- The client can **edit after submitting until Ops verifies**. After that, personal details lock;
  Academic stays editable from the dashboard and syncs to the master record
  (`core/academic_sync.py`).

```mermaid
flowchart TD
    IF[IMG or FMG] -->|IMG| IC[IMG Medical College]
    IF -->|FMG| FC[FMG College + Country dropdown]
    IF --> MB[MBBS Status]
    MB -->|Completed| IN[Internship Status]
    IN -->|Started/Completed| H[Hospital · Location · dates<br/>+ add another hospital]
    IN -->|Completed| G[Internship gap?]
    G -->|Yes| GM[Gap months + reason]
    IN -->|Completed| W[Working?]
    W -->|Yes| WH[Working hospital]
    MB --> SP[Speciality 1 and 2 · always last]
```

### 3. Post-submit gate: contract → refund policy → welcome call

Applies to registrations created from **2026-07-09** onward (`onboarding_gated=1`). Older
clients are never locked. `_client_gate_status(conn, account_id)` returns the pending step, and
the dashboard redirects to it:

1. **Contract** (`/client/contract`): shown only if sales uploaded one. It opens in an
   in-portal PDF reader (streamed same-origin from R2 by `/client/contract/file`), and Agree
   unlocks at the end of the document. The client types their name, which renders as a
   signature. Stored in `client_agreements` with type `contract`.
2. **Refund Policy** (`/client/refund-policy`): scroll-to-read, then agree. Stored in
   `client_agreements` with type `refund_policy`. The admin edits the policy text at
   `/admin/policies/refund`.
3. **Welcome call** (`/client/welcome-call`): in the standard flow the client must request a slot.
   Skipped if sales set **hold** or **completed**. Full flow in
   [client-dashboard.md](client-dashboard.md#welcome-call-flow).

A progress strip (`_onboarding_strip.html`) shows the steps.

## Verification queues

Code: `routes/verification_queues.py` (read-only grouping; the actions stay on their own routes).
Template `verification_queue.html`, with two tabs: **New Registration** and **Internal Transfer**.

```mermaid
flowchart LR
    subgraph Sales["/verifications/sales — Sales sidebar"]
      S1[New reg: submitted and<br/>not sales_completed<br/>only MY leads unless admin]
      S2[Verified but welcome call<br/>not confirmed → Hold / release]
      S3[Transfers I requested<br/>at awaiting_sales]
    end
    subgraph Ops["/verifications/ops — Operations sidebar"]
      O1[sales_completed and not ops-verified<br/>→ Verify or Request documents]
      O2[Verified, call not confirmed<br/>→ book / propose the call]
      O3[Call confirmed, not closed<br/>→ Complete onboarding]
      O4[Transfers at awaiting_ops<br/>→ Verify]
    end
    S1 -->|admin_client_sales_complete| O1
    O1 -->|admin_client_ops_verify confirm| O2
    O2 --> O3
    O3 -->|onboarding_closed=1| X[drops off both queues]
```

- Rows link to `/admin/client/<id>?from=sales` or `?from=ops`. The page keeps the right sidebar
  and Back button.
- **Sales Verification** (`admin_client_sales_complete`):
  - Only Joined Stage (plus any config-driven sales fields) is editable. Plan, package and
    instalments are shown read-only **with GST**.
  - Sets `sales_completed=1` and the counsellor (the lead's own counsellor is kept when an admin
    verifies), then pushes changes to the master if one exists.
  - Emails Ops (with an action button) and Management (plain).
- **Ops Verification** (`admin_client_ops_verify`). Two separate actions, chosen by a toggle:
  - **Request documents**: saves a `client_doc_requests` row, emails the client (branded) and
    sends a push notification. Can be repeated.
  - **Confirm onboarding**: sets Account Status + Current Stage only, then
    `ops_status='verified'` and `onboarding_status='confirmed'`. It then runs
    `_notify_onboarding_confirmed`, which builds/updates the `plab_clients` master through
    `_sync_to_plab_and_academics`:
    - the pathway is resolved from `products_services.pathway`;
    - photo, documents and contract are copied into `plab_client_documents`;
    - the editable `welcome_email` is sent to the client, and the "client onboarded" team note
      to the configured staff.
- **Complete onboarding** (`/admin/client/<id>/onboarding/complete`) happens after the welcome
  call and sets `onboarding_closed=1`.
- **Status lock:** while a master is `Pending Verification` (internal transfers), the Account
  Status dropdown on the pathway edit form is greyed out. Ops verification flips it to In Process.

## Combined registration (two products, one form)

Used for **AMC Consulting + AMC 1 (AMC MCQ, Training)**: sales ticks "Include AMC 1".

- At `/client/register/<token>` a **second** `client_registrations` row is created for product
  "AMC MCQ" / plan "AMC 1":
  - it has its own `GCTRN` number, package and instalments;
  - it gets the same `account_id` + `invitation_id`;
  - it is born `form_status='submitted'`, `sales_completed=1`, **`client_submitted_at` NULL**.
- The client fills **one** form (the main one). The add-on is hidden from the form, from both
  queues and from the client dashboard's "primary registration" choice.
- Ops verifies **once**. Verifying the main registration marks the add-on verified, and
  `_sync_combined_sibling()` builds a Training master with the main record's personal and
  academic data but the add-on's **own** plan, package and instalments.
- `/admin/client/<id>` shows a "combined: shared details, separate payments" banner and one
  instalment table per product.
- Rule: **"submitted" = `client_submitted_at IS NOT NULL`**. Never `form_status` alone.
- If a client completed the form but never pressed Submit, an admin can push them into Sales
  Verification with "Force submit" on `/admin/maintenance/reg-status?email=`. The button
  refuses add-ons and rows that are already submitted.

## Counsellor rule

Counsellor = the sales lead's **Owner**, kept identical on every pathway record. See
[sales.md](sales.md#who-becomes-the-clients-counsellor).

## Screens (URL paths)

| Screen | URL |
|---|---|
| Client login (password or WhatsApp/SMS OTP) | `/client/login`, `/client/login/send-otp`, `/client/login/verify-otp` |
| Get the app (QR + install guide) | `/get-app` |
| Register from invite | `/client/register/<token>` |
| Registration form | `/client/form/<reg_id>` |
| Contract / refund policy | `/client/contract`, `/client/refund-policy` |
| Welcome call | `/client/welcome-call` |
| Sales / Ops queues | `/verifications/sales`, `/verifications/ops` |
| Client detail (verify) | `/admin/client/<reg_id>` |
| All clients (registrations) | `/admin/clients` |
| Invitations | `/admin/client-invitations` |
| Form config | `/admin/client-form-config` |
| Dashboard access / rollout | `/admin/client-access` |
| Admin repair tools | `/admin/maintenance/reg-status`, `/admin/diag/lead-status`, `/admin/set-registration-date`, `/admin/maintenance/purge-client` (test clients) |

## Main code

app.py: `client_register`, `client_form`, `client_upload_doc`, `_store_client_upload`,
`_client_gate_status`, `client_contract*`, `client_refund_policy*`, `admin_client_detail`,
`admin_client_sales_complete`, `admin_client_ops_verify`, `_notify_client_submitted`,
`_notify_sales_completed`, `_notify_onboarding_confirmed`, `_sync_to_plab_and_academics`,
`_sync_combined_sibling`, `_push_reg_to_master`, `_resolve_counsellor_for_reg`.
Modules: `routes/verification_queues.py`, `core/registration.py`, `core/geo_data.py`,
`core/academic_sync.py`, `core/storage.py`.
Templates: `client_register.html`, `client_form.html`, `client_contract.html`,
`client_refund_policy.html`, `client_welcome_call.html`, `_onboarding_strip.html`,
`admin_client_detail.html`, `verification_queue.html`, `operations_verify_sidebar_base.html`.

## Tables

`client_invitations` · `client_accounts` · `client_registrations` (personal + academic +
money + workflow columns: `form_status`, `client_submitted_at`, `sales_completed(_at/_by)`,
`ops_status`, `ops_verified_by/_at`, `onboarding_status`, `onboarding_gated`,
`onboarding_closed`, `wc_*`, `welcome_call_hold`, `wc_hold_note`, `sales_close_date`,
`pay_currency`, `country_code`, `contract_path`) · `client_academics` · `client_documents` ·
`client_doc_requests` · `client_agreements` · `client_notifications` · `client_onboarding` ·
`client_form_configs` · `countries`, `states`, `cities` · master `plab_clients` +
`plab_client_documents`.

## Emails / WhatsApp / push

All emails are sent from "GooCampus <the company info@ sender address (set in env)>" via Resend, using the branded layout
(`email_utils.render_branded_email`). Every one has an editable template in
`/admin/email-templates`; templates seeded **off** fall back to the built-in text.

| Event | Recipients |
|---|---|
| Invitation | client (WhatsApp template via Infobip) |
| Form submitted | lead's sales member + Operations + Management |
| Sales verification complete | Operations (button) + Management |
| Document requested | client (email + app push) |
| Document submitted (answers a request) | team, via `sc_document_submitted`, only if that template is enabled |
| Onboarding confirmed | client: `welcome_email` (counsellor contact filled from the employee record); team: `client_onboarded_team` |
| Welcome call requested / confirmed / proposed | see [client-dashboard.md](client-dashboard.md#welcome-call-flow) |

## Business rules and gotchas

- **Domain**: client links must be `goocampus.org`.
- `plab_clients` is the **master for all 6 pathways** despite its name. It is created at Ops
  verification, not before. So payment approvals and the master-only document routes need Ops
  verification first.
- Pathway-scoped dropdowns (Joined Stage, Plan Type, Current Stage, Account Status) are built
  from `lookup_options` for the client's pathway, falling back to the PLAB set. Current Stage
  uses `db:current_stage`, **not** `db:plab_stage`.
- `client_form_configs` seeds skip products that already have a config. Changing an existing
  field needs a force-normalising seed.
- `registration_date` on `plab_clients` is TEXT.
- **Never backfill or alter existing client data silently.** Repair tools are preview → Apply.
- Staging and live share **one database**. A test client made on staging is real data, so
  delete it after use (`/admin/maintenance/purge-client`).

## Changes since July 2026 (dated)

- **2026-07-09/10** Post-submit Contract + Refund Policy gate (new registrations only), in-portal PDF reader, typed signature.
- **2026-07-13** Photo-first gate; Parent/Guardian block; Academic Country dropdown; editable after submit until ops verifies; pathway-scoped dropdowns; root fix so masters carry the real pathway (not "plab").
- **2026-07-14/15** Verification pages show every personal and academic field; instalment split fixed (stored = base); combined AMC signup verified once; branded emails.
- **2026-07-16/17** Ops can request documents before confirming; guided review order; IST timestamps; client documents moved to R2 after losses on the ephemeral disk; mandatory Passport/Aadhaar on submit.
- **2026-07-22** Registration date = sales close date; Ops Verification opens under Operations; welcome call mandatory in the standard flow.
- **2026-07-24** Every client and team email made editable (`notify_*` templates seeded off).
- **2026-08-05** WhatsApp OTP login for clients (password kept); client-login-first homepage; country code on invitations.
- **2026-08-07** All Clients list locked to `clients / registrations`; detail/verify pages deliberately left open.
- **2026-09-23** Ops queue keeps a row until "Complete onboarding" after the call; false "submitted" for combo add-ons fixed; admin force-submit tool.
- **2026-09-25** Client dashboard picks the main registration, never the add-on; no contract needed for standalone AMC MCQ.
- **2026-09-28** SMS OTP sent alongside WhatsApp (either code works).
- **2026-10-08** New invitees are never blocked by the pathway "coming soon" switch.
- **2026-11-12** Security: login OTP codes kept server-side (`core/otp_store.py`), not in the cookie.
- **2026-12-16** Ops verify and request-documents restricted to admins + the Ops Verification grant; others see "waiting for Operations".
