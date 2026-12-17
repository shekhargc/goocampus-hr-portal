# Operations

> Last full review: **2026-12-17** (previous version 2026-07-09).
> Money pages (pathway Payments, Payment Approvals, Payment Follow-up, Receipts) are explained in
> [payments-refunds.md](payments-refunds.md). Client chat/app in [client-dashboard.md](client-dashboard.md).

## What it is for (plain English)

Operations delivers the service the client paid for. Each client belongs to one of **six
pathways**. Every pathway has a dashboard, a client list, a client profile and a set of
**service sections**: exam bookings, training, mentorship, registrations with regulators, and
so on. The team adds one record per service delivered. Those records feed the profile, the
**Services Summary** sheets, the UK **expense** tracking, refunds and reports.

## The six pathways

| Pathway (code value) | Shown as | Dashboard URL | Client list | Client profile | Reg prefix | Code |
|---|---|---|---|---|---|---|
| `plab` | UK / PLAB / **UK PGCP** | `/operations/uk-pathway` | `/operations/plab` | `/operations/plab/<id>` | GCUKIP | app.py (legacy) + `uk_contracts.py`, `uk_expenses.py` |
| `australia` | AMC / AUS PGCP | `/operations/australia-pathway` | `/operations/australia/clients` | `/operations/australia/clients/<id>` | GCAUSIP | `routes/operations/australia.py` + `au_*.py` |
| `consulting` | Standard Consulting (AMC / UAE / USA / UK Consulting products) | `/operations/consulting` | `/operations/consulting/clients` | `/operations/consulting/clients/<id>` | GCCSS | `consulting.py` + `cs_*.py` |
| `uae` | UAE | `/operations/uae` | `/operations/uae/clients` | `/operations/uae/clients/<id>` | GCUAE | `uae.py` + `uae_*.py` |
| `portfolio` | Portfolio Plus | `/operations/portfolio` | `/operations/portfolio/clients` | `/operations/portfolio/clients/<id>` | GCPPLUS | `portfolio.py` + `pf_*.py` |
| `training` | Training (AMC MCQ = AMC 1, AMC Clinical = AMC 2) | `/operations/training` | `/operations/training/clients` | `/operations/training/clients/<id>` | GCTRN | `training.py` + `tr_*.py` |

Every profile can also be opened by registration number: `/operations/<pathway>/clients/by-reg/<reg>`
(PLAB: `/operations/plab/by-reg`).

### Service sections per pathway (from the Operations sidebar `ops_sidebar_base.html`)

| Pathway | Sections (each = list · add · edit · detail, one `ops_*` table) |
|---|---|
| **UK / PLAB** | Onboarding, Call Notes, Payments, Documents, Certificates, Coaching (training), Test Bookings, English Logins, Online Courses, EPIC, GMC, Job Stage, UK Visa & Travel, UK Cab Bookings, UK Observerships, Academic, Research, Online Subscriptions, Webinars & Conferences, NGO Activities, Mentorship. **Plus (admins):** Services Summary, Services Detail, Unique Services, Contracts, Expenses |
| **Australia (AMC)** | Services Summary, Clients, Call Notes, Payments, Documents, Onboarding, Training, Test Bookings, Online Courses, EPIC, AMC Registration, Mentorship, Academic, Research, Webinars |
| **Consulting** | Services Summary, Clients, Academic, Documents, Call Notes, Payments, Onboarding, EPIC verification, GMC, AMC Registration, Mentorship, Test Bookings, Training, Online Courses, Online Subscriptions, Webinars, Research |
| **UAE** | Services Summary, Clients, Documents, Call Notes, Payments, Self-Assessment, Eligibility Letter, DataFlow |
| **Portfolio** | Services Summary, Clients, Documents, Call Notes, Payments, Research, Courses, Webinars, Mentorship |
| **Training** | Clients, Documents, Call Notes, Payments (no Services Summary yet) |

Every pathway also has **Reports** (`/operations/reports?pathway=`), **Field Manager**
(`/operations/field-manager?pathway=`, dropdown options) and **Vendors/Providers**
(`/operations/vendors-providers?pathway=`).

### Shared Operations tools (top of the sidebar)

| Tool | URL | Notes |
|---|---|---|
| Central search | `/operations/search` | any client, any pathway |
| Ops dashboard | `/operations/dashboard` (+ main `/operations` cards per pathway) | recent payment activity panel |
| Client Dashboard Access | `/admin/client-access` | see [client-dashboard.md](client-dashboard.md#who-can-use-the-dashboard-access--rollout) |
| Client Chat inbox | `/operations/chat` | shared inbox, live unread badge |
| Referrals | `/operations/referrals` | client referrals across pathways (details to verify) |
| Bulk Add / Edit | `/operations/bulk` | multi-client add or mass-edit for any `ops_*` section, scoped by pathway |
| Resumes / CVs | `/operations/resumes` | [client-dashboard.md](client-dashboard.md#resume--cv) |
| Receipts | `/operations/receipts` | grant `operations_shared / receipts` |
| Sales / Ops Verification | `/verifications/sales`, `/verifications/ops` | [client-portal-registration.md](client-portal-registration.md#verification-queues) |
| Payment Approvals / Follow-up | `/operations/payment-approvals`, `/operations/payment-followup` | [payments-refunds.md](payments-refunds.md) |
| Ops mobile app | `/staff/*` (PWA) | chat + read-only profiles for ops phones |

## Who uses it and the permissions

Access Master groups: `plab_pathway`, `australia_pathway`, `consulting_pathway`, `uae_pathway`,
`portfolio_pathway`, `training_pathway`, each with sub-sections matching the sidebar
(e.g. `dashboard`, `registration`, `call_notes`, `payments`, `documents`, `mentorship`,
`services_summary`, ...). There is also `operations_shared` (`reports`, `field_manager`,
`vendors_providers`, `receipts`).

- Main dashboard cards check `has_section_permission(user, '<pathway>_pathway', 'dashboard', 'view')`.
- Every "+ Add Record" button on profiles is permission-aware.
- **Admins only** (checked with `session.is_admin`, because the pages show money or signatures):
  UK Contracts, UK Expenses, Service Prices, and the PLAB Services Detail / Unique Services pages.
- `@admin_required` lets in anyone who is an admin **or holds any grant**. The real per-page
  check is `ACCESS_ROUTE_MAP` in a `before_request` hook. **An unmapped route is open to anyone
  with any grant**, so always map new routes.

## Client lifecycle

```mermaid
flowchart LR
    R[Registration verified<br/>see client-portal doc] --> PC[(plab_clients master<br/>pathway · stage · status)]
    PC --> ON[Onboarding tab<br/>welcome email · call · agreement · refund]
    PC --> REC[Service records added over time<br/>ops_* tables]
    REC --> SS[Services Summary<br/>Yes n / No per service]
    REC --> SD[UK: Services Detail → prices → Expenses]
    PC --> ST[Current Stage progresses<br/>e.g. English → PLAB 1 → PLAB 2 → Job]
    PC --> AS{Account Status}
    AS -->|In Process / On Hold| ACT[client dashboard access ON]
    AS -->|Completed / Dropped| OFF[dashboard access OFF]
    AS -->|Dropped and Refunded| RF[Refund Requests worksheet]
    PC --> TR[⇄ Request Transfer → other pathway]
    PC --> AT[Add to Training<br/>same client in Training list too]
```

### The master table `plab_clients`

It holds **all six pathways** (`pathway` column; the name is historical). About 100 columns.

| Group | Columns |
|---|---|
| Identity | `id`, `registration_number` (unique), `pathway`, `product_id`, `plan_type`, prefix/first/last name, mobile, email, address, `guardian_type` + father/mother/guardian fields |
| Money | `package_amount`, `discount_allowed`, `final_package`, `inst1..4_*`, `total_paid` |
| Status | `account_status` (In Process / On Hold / Completed / Dropped / Dropped and Refunded / Switched Program / Pending Verification), `current_stage`, `joined_stage` |
| Sales | `counsellor`, `counsellor_id`, `counsellor_email`, `counsellor_number`, `lead_source` (there is **no** `counsellor_name` column here) |
| Flags | `welcome_kit_given` (default 1 = Given), `contract_path`, `service_agreement`, `referral_*` |
| Meta | `registration_date` (**TEXT**), `created_at`, `created_by` |

### The client profile (all six pathways)

Hero with status + **Current Stage** chip, **online badge** (client active in the last 2 min),
**View Contract**, **View CV**, **Edit Client** (in-profile slide-in drawer),
**⇄ Request Transfer** (if allowed), **Add to Training**. Tabs/sections include:

- Address panel (viewable and editable);
- Parent / Guardian;
- Academic (all fields, two-way sync with the client dashboard);
- Documents (registration documents copied in at verification);
- Resume / CV panel (not on the UK/PLAB profile yet);
- Onboarding (synced: welcome email, welcome call, agreement, refund policy, welcome kit toggle
  where the pathway has a kit);
- Package Deliverables (collapsed);
- one card per service section with **+ Add Record**, which opens the section form in an
  embedded drawer;
- transfer badges (switched-out ↗ / transferred-in ↘).

## Onboarding boards

- **AMC**: `/operations/australia/onboarding`. **Consulting**: `/operations/consulting/onboarding`
  (`cs_onboarding.py`), stage-based columns, synced with the real welcome-call status.
  **UK/PLAB**: `/operations/onboarding`.
- Welcome email can be re-sent per client (`.../send-welcome-email`). A re-send goes only to the
  template's chosen recipients; it never re-broadcasts to the whole team.
- Status comes from real data: `client_onboarding.welcome_email_sent`, `client_agreements`
  (contract / refund_policy), and the registration's `wc_*` fields. Legacy (pre-portal) clients
  are assumed done.
- **Welcome kit**: no longer sent to new clients (removed from the flow 2026-07-13). The
  `welcome_kit_given` toggle remains on AMC and UK profiles and feeds the summaries and UK expenses.

## Services Summary (AMC first, then UK, Consulting, UAE, Portfolio)

One spreadsheet-style row per client. Columns: `# · Reg No · Name · Reg Date · Account Status ·
Current Stage`, then **Yes (n) / No** for each service (n = number of records in that
section's `ops_*` table, linked by `registration_number` + pathway), then the onboarding flags.
Filters (status / stage / search) and **Download Excel**. The `#` and Name columns stay frozen
while scrolling.

| Pathway | URL | Service map (code) | Onboarding columns |
|---|---|---|---|
| AMC | `/operations/australia/services-summary` | `AMC_SERVICE_COLUMNS` in `australia.py` | Welcome Email · Welcome Kit · Agreement · Refund |
| UK/PLAB | `/operations/plab/services-summary` | `PLAB_SERVICE_COLUMNS` (15 sections + Certificates from documents) | same, incl. kit |
| Consulting / UAE / Portfolio | `/operations/{consulting,uae,portfolio}/services-summary` | `_pathway_services_summary_data` + one shared template `ops_pathway_services_summary.html` | no kit column |

**Old vs new client rule** (Consulting, UAE, Portfolio):
- A client is "new" if a `client_registrations` row with `client_submitted_at` exists.
- New clients show the live welcome-email and refund signals. Old clients show Yes for both.
- Agreement is always the real value. AMC and UK show Yes for all on the welcome items.

## UK PGCP: service cost tracking (admins only)

Purpose: "how much have we spent on each UK client?" Built in three steps on top of the UK
Services Summary.

```mermaid
flowchart TD
    SS[Services Summary<br/>/operations/plab/services-summary] --> SD[Services Detail<br/>/operations/plab/services-detail<br/>one row per delivered service line]
    SD --> PB[Paid by: GooCampus / Client<br/>row drawer or bulk bar<br/>ops_service_meta + _log]
    SD --> UQ[Unique Services<br/>/operations/plab/services-unique<br/>Excel with blank price column]
    UQ -->|team fills ₹ prices| UP[Service Prices upload<br/>/operations/plab/service-prices<br/>preview → Apply]
    UP --> PR[(ops_service_prices)]
    PR --> EX[Expenses<br/>/operations/plab/expenses]
    PB --> EX
    EX --> CL[Per client page<br/>/operations/plab/expenses/&lt;client_id&gt;<br/>edit actual ₹ · kit toggle]
```

- **Services Detail**:
  - Default filter is In Process + On Hold, via a multi-select status filter.
  - Excel list plus a full **workbook** (counts per client, all services, one sheet per section).
  - Credential columns (logins/passwords on GMC, EPIC, English logins and subscriptions) are
    **never** exported.
  - The workbook is streamed (`write_only`) because the normal mode ran out of memory and
    caused a 502.
- **Unique Services** groups lines by Section + Service + Provider (or by Service only). It
  always covers **all** clients. Its Excel is the price-list template.
- **Line amount rules** (`routes/operations/uk_expenses.py`), in order:
  1. an **actual** amount entered by the team (or recorded on the service) wins;
  2. paid by Client = ₹0;
  3. paid by GooCampus = list price (a provider-specific price beats the general one);
  4. **paid-by not set = list price, counted as GooCampus** but flagged so the team can confirm;
  5. no price = "not priced" (counted, so gaps show).
  - Mentorship ignores the amounts typed on sessions (no currency, mostly GBP) and uses the
    price list unless an actual ₹ is entered.
- **Per client**:
  - Spent = services + **Welcome kit ₹20,000** when the kit is marked Given (default).
  - **Consulting & Operations fee** = one fee for the client's **current stage**. Defaults are
    in `STAGE_FEES` and editable on the Expenses page (stored under section `consulting_fee`).
  - **Balance = received (ex-GST, from `ops_payments`, same as the refund worksheet) − spent − fee.**

## UK PGCP: Contracts register (admins only)

`routes/operations/uk_contracts.py`, `ops_plab_contracts.html`.

- `/operations/plab/contracts` lists every UK client: name, reg no, status, stage, **contract
  Yes/No + where it is**, and digitally agreed. Filters by status, stage and has-contract.
- `/download` gives the Excel version, with Mobile 1/2, Email 1/2 (de-duplicated across the
  client record, registration form and login account) and "Other Contacts".
- `/zip/build` zips **every contract** in a background thread to R2
  (`exports/contracts/UK_PGCP_Contracts_<timestamp>.zip`). It tracks state in `pg_kv`
  (`ops_contracts_zip_plab`) and writes a manifest of missing files. `/zip` returns a 15-minute
  signed link.
- A contract can live in 4 places, checked in this order: `plab_clients.contract_path` →
  `plab_client_documents` (a contract document) → `client_registrations.contract_path` →
  `client_invitations.contract_path`. Read-only on client data.

## Mentorship sections

- One shared table `ops_mentorship`, scoped by `pathway`.
- Modules: `cs_mentorship.py` (Consulting), `au_mentorship.py` (AMC), `pf_mentorship.py`
  (Portfolio, added 2026-08-28). The PLAB handlers live in app.py.
- The **Program Provider list is shared across all pathways**: a provider added under any
  pathway shows everywhere (`_SHARED_VENDOR_CATEGORIES = {'mentorship'}` in
  `routes/operations/_form_lookups.py`). Other vendor categories stay pathway-scoped.
- The form field order is standardised to the Consulting layout. Selecting a client auto-fills
  Mobile and Email.

**Checklist to add any section to a pathway** (missing one = it silently fails for non-admins):

1. the module file;
2. register it in `routes/operations/__init__.py`;
3. the 3 templates;
4. a sidebar link gated by `can_access`;
5. the dashboard card + the `sections` entry on the client detail page;
6. `ACCESS_ROUTE_MAP` entries + the Access Master catalogue sub-section;
7. the `<PW>_SERVICE_COLUMNS` row (Services Summary + refund worksheet).

## Moving clients between pathways

- **Internal transfer** (money moves, source marked Switched Program): see
  [payments-refunds.md](payments-refunds.md#internal-transfers).
- **Add to Training** (`cross_pathway_add.py`, `/operations/add-to-training/<src_id>`):
  - creates a **second** master row with `pathway='training'` and its own GCTRN number;
  - the source stays untouched, so the client is in both lists;
  - carries the counsellor; financials are left blank for the training team;
  - a duplicate warning shows but does not block.

## Call Notes → Reports

`routes/operations/call_notes_report.py`, one route per pathway
(`/operations/<pathway>/call-notes/report`). Filters by date range and member; breakdowns by
member / stage / contact type; CSV export. `call_date` is TEXT and often blank, so the report
uses "a valid YYYY-MM-DD call_date, else created_at".

## Tables

`plab_clients`, `plab_client_documents` · `ops_call_notes` · `ops_payments` · `ops_coaching` ·
`ops_test_bookings` · `ops_epic_registration` · `ops_gmc_registration` · `ops_amc_registration` ·
`ops_academic_details` · `ops_research_publication` · `ops_online_subscriptions` ·
`ops_online_courses` · `ops_webinars_conferences` · `ops_mentorship` · `ops_job_stage` ·
`ops_english_logins` · `ops_uk_visa_travel` · `ops_uk_cab_bookings` · `ops_uk_observerships` ·
`ops_ngo_activities` · UAE: `ops_self_assessment`, `ops_eligibility_letter`, `ops_data_flow` ·
`client_onboarding` · `ops_service_meta`, `ops_service_meta_log` · `ops_service_prices` (+ log),
`ops_price_uploads` · `ops_receipts`, `ops_receipt_log` · `client_resumes` ·
`client_chat_messages` · `internal_transfers` · `pg_kv` (zip state).

## Emails / WhatsApp sent from Operations

- Welcome email (re-send per client), doc requests, welcome-call emails: see the client docs.
- Receipts email with a PDF: see [payments-refunds.md](payments-refunds.md#receipts-operations--receipts).
- App push to the client on: document requested, payment approved, welcome call confirmed,
  chat reply.

## Gotchas

- **Pathway scoping is opt-in**: always `COALESCE(pathway,'plab') = ?`. Any INSERT that leaves
  out `pathway` lands in PLAB. Shared forms (e.g. `/operations/payments/add`) must receive
  `?pathway=`. They defaulted to UK until 2026-10-14.
- **PLAB is the legacy exception**: its list, detail and many sections live in app.py.
- Endpoint names are flat (`app.add_url_rule`, not Blueprints) to keep 110+ `url_for` calls
  working. Name new ones `ops_<pathway>_<thing>`.
- `ops_call_notes.call_date` and `plab_clients.registration_date` are TEXT. Order by
  `created_at` / `id`.
- Excel exports: strip illegal control characters before writing (openpyxl
  `IllegalCharacterError` caused a 500). Big workbooks must use `write_only`.
- Boot DDL can be skipped on a Render cold start, so several features also create their table
  at request time.
- Admins bypass permissions: test every change as a non-admin.
- Jinja: never name a dict key `items` / `values` / `keys` (crashed the price-upload preview).

## Changes since July 2026 (dated)

- **2026-07-13** Every "+ Add Record" button permission-aware; report downloads always include Name + Reg no.
- **2026-07-14** Parent/Guardian on all 6 profiles; pathway-scoped dropdowns resolved from product name.
- **2026-07-15** Registration documents, photo and contract integrated into the pathway profile.
- **2026-07-19** Clickable column sorting on every ops table.
- **2026-07-20** In-profile Edit drawer (Consulting, then AMC and PLAB, then all).
- **2026-07-21** Pathway-linking audit; academics filed under the wrong pathway fixed.
- **2026-07-23** Onboarding: pathway-aware kit rule and bulk-complete tool; Online Courses added to PLAB profile.
- **2026-07-29/30** Per-pathway Training stages fixed; PLAB stage list retired; stage backfill tools; Current Stage chip on profiles; standard "1st–4th Installment" labels; Add Payment on every pathway list.
- **2026-07-30/31** Online badge on profiles; client↔ops live chat; GooCampus Ops mobile app (`/staff`); cumulative Payment Summary download per pathway.
- **2026-08-06** **Services Summary** for AMC, then UK/PLAB, Consulting, UAE, Portfolio, with onboarding sync and Welcome Kit toggle.
- **2026-08-11** Consulting Onboarding board derived from real data + welcome-call sync.
- **2026-08-13** Address section on profiles.
- **2026-08-18** Consulting product tabs + Product column; backfill of missing product links (preview first).
- **2026-08-20** Counsellor = lead owner across pathways.
- **2026-08-28** Client Resume/CV (versioned) + `/operations/resumes`; Mentorship provider list shared; Portfolio Mentorship section.
- **2026-09-11** Research add/edit 500 fixed on 3 pathways (SQLite-only PRAGMA removed).
- **2026-10-06/07** UK Services Detail, Paid-by, full workbook, Unique Services list.
- **2026-10-14** UK **Contracts** register + bulk ZIP; UK **service price list + Expenses**; Add Payment pathway fix.
- **2026-10-26/27** Welcome kit ₹20,000 in UK spend; Spent = full cost; Consulting & Operations fee by current stage.
- **2026-10-29** **Operations › Receipts**.
- **2026-12-16** Ops Verification restricted to the grant; "Not receivable" group on Ops Payment Follow-up.
