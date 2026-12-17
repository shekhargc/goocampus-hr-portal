# Sales

> Last full review: **2026-12-17** (previous version 2026-07-09). Code line numbers drift, so
> search for the function name rather than trusting a line number.

## What it is for (plain English)

Sales is where a counsellor records a doctor who has **agreed to buy** a GooCampus programme.
Saving that "closed client" does three things at once:

1. creates the **lead** record (who the client is, which product and plan, how much they pay);
2. creates a **closure** row (the revenue the counsellor is credited with);
3. creates a **client invitation** and sends the doctor a registration link (WhatsApp, plus
   email where configured), which starts the client portal journey in
   [client-portal-registration.md](client-portal-registration.md).

After that, the sales member does **Sales Verification** of the client's form, follows up on
**instalment payments**, and sees revenue reports. Website enquiries from goocampus.in arrive
in a separate **Inquiries** list first.

## Who uses it and the permissions

All Sales pages sit under the **Sales** top menu (`templates/sales_sidebar_base.html`). Admins
see everything. Other staff need Access Master grants (see [access-permissions.md](access-permissions.md)):

| Access Master grant | Opens |
|---|---|
| `sales / clients_pipeline` | Leads, Inquiries, Closures |
| `sales / sales_verification` | `/verifications/sales` (Fill Details queue) |
| `sales / ops_verification` | `/verifications/ops` (Ops queue; also linked from Operations) |
| `sales / reports` | Targets, Call reports, Revenue report |
| `sales / settings` | Sales Team, Lead Stages, meeting types |
| `sales / news` | Sales news (posting is management-only) |
| `sales / products`, `sales / projects` | Products & Services catalogue, Projects/Streams |
| `sales / twelfthplus_*`, `sales / meetings` | 12thPlus school outreach (separate product, not covered here) |

Inside the pages there are also **role rules** (`get_sales_role`, `get_visible_sales_employee_ids`,
decorators `@sales_crm_required` / `@sales_write_required` in `core/auth.py`):

- A rep sees and owns only **their own** leads. Only an admin can set a lead's Owner to someone else.
- Managers see their team; admins and viewers see everyone.
- **Sales Verification** of a registration can be completed only by the lead's sales member
  (`counsellor_id`) or an admin.
- **Payment Follow-up**: a rep sees only their own clients' instalments.
- A lead's Owner can be a **Sales or an Operations** person (ops referrals, since 2026-08-17).

## The main process

```mermaid
flowchart TD
    W[Website enquiry from goocampus.in<br/>POST /api/pg/lead] --> INQ[Sales → Inquiries<br/>status + follow-ups]
    INQ -->|Convert to lead| ADD
    ADD[Sales → Leads → Add Closed Client<br/>/sales/leads/add] --> L[(sales_leads<br/>stage forced to Closed Won)]
    ADD --> FX{Plan priced in a<br/>foreign currency?}
    FX -->|yes, pays GooCampus in ₹| LOCK[Lock live rate + markup<br/>on the lead]
    FX -->|yes, pays via Website Link| FLAT[Record flat A$ amount,<br/>no GST, no conversion]
    FX -->|no| CL
    LOCK --> CL
    FLAT --> CL
    CL[(sales_closures<br/>revenue = plan package − plan cost − discount)]
    ADD --> COMBO{AMC Consulting +<br/>'Include AMC 1'?}
    COMBO -->|yes| CL2[(second closure row<br/>for the AMC MCQ add-on)]
    ADD --> INV[(client_invitations<br/>closure_metadata JSON + contract file)]
    INV --> MSG[WhatsApp invite link<br/>goocampus.org/client/register/&lt;token&gt;]
    MSG --> REG[Client registers + fills form<br/>see client-portal doc]
    REG --> SV[/verifications/sales<br/>Sales Verification/]
    SV --> OV[/verifications/ops<br/>Ops Verification → master record/]
    REG -. auto .-> WON[Matching leads by phone<br/>set to Closed Won]
```

### Step by step: "Add Closed Client" (`sales_leads_add`, template `sales_lead_form.html`)

1. **Client details**: name, WhatsApp number with a **country-code picker** (default +91;
   India must be exactly 10 digits, other countries at least 6), email, lead source (one shared,
   add-only list).
2. **Product → Plan Type**: picking a product loads its plan types from `/sales/api/product/<id>`
   (`sales_product_info`). Plans are matched to products **by product name**, not id.
   `/sales/api/plan-package` returns the plan's package amount and its **currency**.
3. **Money**: Package Value and Revenue Stream are **not editable by sales** (they come from the
   plan, since 2026-07-27). Sales enters the discount and up to **4 instalments**. Instalments are
   typed **including 18% GST** and stored as the base amount (÷1.18). Each instalment has
   due date, method (from the shared payment-method lookup, incl. "Website Link") and status.
4. **Foreign-currency plans** (today: AMC 1 and AMC 2, priced in AUD): the form shows a live
   "AUD × rate + markup = ₹" box (`amcAudCheck()` in the template, quote from `/api/amc-aud-quote`).
   A radio picks the route: **Pays GooCampus in ₹** (rate is locked on the lead with date and
   time, never re-floats) or **Pays via Website Link in A$** (flat foreign amount, no GST).
   Details in [payments-refunds.md](payments-refunds.md#amc-aud-forex-one-deal-one-currency).
5. **AMC Consulting combo**: a toggle "Include AMC MCQ (AMC 1)?" adds a second package and
   instalment block for the Training add-on. See [combined registration](client-portal-registration.md#combined-registration-two-products-one-form).
6. **Welcome call handling** (radio): `standard` (client books after onboarding), `hold`
   (+ reason, e.g. payment pending; client does not see the welcome-call section until released),
   or `completed` (call already happened; record the past date/time/by).
7. **Signed contract upload** (`contract_file`, stored in R2, path saved on the invitation).
   Not required for standalone AMC MCQ (training) sales.
8. **Registration Date** field (`expected_close_date`) becomes the client's official
   **registration date** on the master record (not the day the client fills the form).
9. **Save** → lead row (stage forced to Closed Won), closure row(s), invitation + WhatsApp link.
   If the invite fails, the lead and closure are still saved.

Later actions on a lead: **Edit** (`/sales/leads/<id>/edit`, re-locks currency; closed
"Not receivable" instalments stay locked), **View** (read-only profile, `/sales/leads/<id>/view`),
**Resend invite** (`/sales/leads/<id>/resend-invite`), **Move to Inquiry**
(`/sales/leads/<id>/to-inquiry`), **Delete** (admin only).

### Who becomes the client's counsellor

**Rule: counsellor = the lead's Owner**, the same on every pathway record of that client
(founder rule, live 2026-08-20). The invitation's `invited_by` is set from the Owner, then the
registration's `counsellor_id`, then the master `plab_clients.counsellor` / `counsellor_id`.

The resolver `_resolve_counsellor_for_reg` (app.py) tries, in order: registration
`counsellor_id` → invitation `invited_by` → sales lead owner (matched by last 10 phone digits)
→ the registration's counsellor name text → a **sibling** master record of the same client that
already has a counsellor (combo Consulting + Training).

The same counsellor is carried on internal transfers and on "Add to Training". Every pathway's
edit dropdown lists active Sales and Operations staff.

Admin tools for counsellors:
- `/admin/diag/no-counsellor` reports clients with a blank counsellor, and **Apply** fills the
  ones it can fix automatically.
- `/admin/consulting/counsellor-sync` does the same for Consulting only.
- A counsellor-name audit + standardise tool (preview → apply) merges spellings of free-text
  counsellor names.

### Registration status badge on Leads

`/sales/leads` has a **Registration** column and filter (`_lead_reg_status_map`, `REG_STATUS_META`).
It follows the internal queues, **not** the client's contract/refund steps:

| Badge | Meaning |
|---|---|
| Not invited | no invitation/registration found |
| Invited – not started | registration exists but the client has not submitted |
| Registration submitted | `client_submitted_at` set, sales not yet verified |
| Verified / In process | sales verified; ops verification or welcome call still open |
| Onboarding completed | sales **and** ops verified |

The registration is found through the **invitation** (mobile + product, with an **email
fallback** for foreign numbers). Combined add-on registrations are ignored.
Debug a lead's badge with `/admin/diag/lead-status?q=<name|phone|reg|id>`.

## Screens (URL paths)

| Screen | URL | Notes |
|---|---|---|
| Sales dashboard | `/sales` | rep → "My Sales" (`sales_my.html`); manager/admin → team (`sales_crm_dashboard.html`). Annual target auto-splits into quarters + months; Team Performance has a month picker |
| Member drill-down | `/sales/member/<id>` | |
| Leads | `/sales/leads` | ordered by actual close date; Registration badge; unassigned inbound leads shown |
| Add / edit / view lead | `/sales/leads/add`, `/sales/leads/<id>/edit`, `/sales/leads/<id>/view` | |
| Inquiries | `/sales/inquiries`, `/sales/inquiries/<id>` | goocampus.in website enquiries; status, follow-ups, convert to lead |
| Closures | `/sales/closures` | date = the lead's close date |
| Sales Verification | `/verifications/sales` | see [client-portal-registration.md](client-portal-registration.md#verification-queues) |
| Payment Follow-up | `/sales/payment-followup` | own clients' Received / Due / Closed – not receivable |
| Targets | `/sales/targets` | |
| Call reports | `/sales/calls`, `/sales/calls/details` | |
| Revenue report | `/sales/revenue-report` | Actual Sales Revenue by counsellor |
| Team / Stages | `/sales/team`, `/sales/stages` | settings |
| News | `/sales/news` | |

## Revenue numbers (two different things)

1. **Closure revenue** (`sales_closures.revenue/cost/margin`, drives the dashboard "achieved").
   Since 2026-07-22 it is **computed** at save time by `_closure_revenue_cost`:
   *plan package − plan cost − discount*, from the plan in Packages. Plans with a
   **fixed sales revenue** (AMC 1 = ₹15,000, AMC 2 = ₹20,000) credit that flat figure.
   The combo adds a separate closure row for the AMC MCQ add-on. The closure date is the
   lead's Registration Date.
2. **Actual Sales Revenue report** (`sales_revenue_report`) is computed **live** from
   `plab_clients` (master records with package > 0), joined to `plan_packages` on
   (product_id, plan_type), grouped by counsellor:
   - Sales Revenue = package − plan cost (or the fixed sales revenue)
   - Actual Sales Revenue = package − plan cost − discount (or the fixed sales revenue)
   - The date filter compares `registration_date`, which is **TEXT**. It only works because
     dates are stored as `YYYY-MM-DD`.

Plan cost is 0 until someone enters it in Packages (see [packages-products.md](packages-products.md)).

## Main code

| What | Where |
|---|---|
| Lead add/edit/view/delete, resend invite, to-inquiry | app.py `sales_leads_add`, `sales_leads_edit`, `sales_leads_view`, `sales_leads_delete`, `sales_lead_resend_invite` (search `/sales/leads`) |
| Invite creation + WhatsApp | app.py `_auto_invite_from_closure`, `_send_client_invite_wa` (builds the number from the real country code) |
| Closure revenue | app.py `_closure_revenue_cost` |
| Registration badge | app.py `_lead_reg_status_map`, `REG_STATUS_META` |
| Inquiries | app.py `sales_inquiries_*`, `_ensure_inquiry_schema`; follow-ups shared with goocampus.in (`pg_admin/followups.py`) |
| Payment follow-up | app.py `sales_payment_followup`, `sales_payment_update`; `routes/instalment_closures.py` |
| Revenue report | app.py `sales_revenue_report`, `sales_revenue_report.html` |
| Forex quote | app.py `amc_aud_quote`, `get_fx_rates_inr`, `/api/amc-aud-quote`, `/api/forex-rates` |
| Templates | `sales_lead_form.html`, `sales_leads.html`, `sales_lead_view.html`, `sales_inquiries.html`, `sales_payment_followup.html`, `sales_closures.html`, `sales_my.html`, `sales_crm_dashboard.html` |

## Tables

`sales_leads` (incl. `country_code`, `is_inquiry`, `inquiry_status`, the forex lock columns
`amc_plan_type`, `amc_currency`, `amc_aud_amount`, `amc_fx_rate`, `amc_fx_markup`,
`amc_fx_effective`, `amc_inr_amount`, `amc_payment_route`, `amc_fx_locked_at`) ·
`sales_lead_stages` (`is_won`/`is_lost`) · `sales_closures` · `sales_targets` · `sales_team` ·
`sales_call_logs` · `client_invitations` (`closure_metadata` JSON, `contract_path`,
`country_code`, `invited_by`) · `installment_closures` (Not receivable log).

## Emails / WhatsApp sent

| When | To | Channel |
|---|---|---|
| Closed client saved | client | WhatsApp invite template with the registration link (Infobip, sender = the GooCampus business number). Email invite channel exists in code; whether it is on in live is **to verify** |
| Client submits form | the lead's sales member + Operations + Management | branded email with a Sales Verification button (`_notify_client_submitted`) |
| Sales verification done | Operations (button) + Management (plain) | email (`_notify_sales_completed`) |
| New website enquiry | team | in-portal notification (not a team-wide email, since 2026-09-24) |

Every one of these emails has an **editable template** under `/admin/email-templates`. The
`notify_*` templates are seeded **OFF**: while a template is off, the built-in wording is sent.

## Business rules and gotchas

- **"Submitted" means `client_submitted_at IS NOT NULL`.** Never use `form_status='submitted'`
  alone: the combo add-on is born with that status.
- **Registration date = the sales close date**, carried in `closure_metadata.close_date` and
  stored as `client_registrations.sales_close_date`. To fix an old client, use
  `/admin/set-registration-date?reg=<no>`.
- Saving a client **auto-closes** any matching sales leads (same last-10 phone) to Closed Won.
- Instalment amounts in the database are **ex-GST base**. Screens add 18% on top. Website
  Link (A$) amounts are flat, with no GST.
- A received instalment cannot be marked "Not receivable". Only admins can reopen a closed one.
- Before 2026-12-16, re-saving a lead could revert a Received instalment to Pending, because
  the form read the stale invitation copy. It now reads the registration's real status.
- Plan types are matched to products by **name**. Mis-tagged product pathways (e.g. a
  Consulting product tagged `plab`) still show the right plans.
- `/sales/12thplus/*` belongs to the separate 12thPlus business. Not covered here.

## Changes since July 2026 (dated)

- **2026-07-13/14** Sales verification: only Joined Stage editable; plan/package/lead read-only; instalments shown with GST (not re-entered); counsellor auto-assigned.
- **2026-07-14** AUD (A$) currency shown for AUD plans; "Website Link" payment option for AMC 1.
- **2026-07-15** Sales Verification restricted to the lead's sales member; branded email notifications.
- **2026-07-16** Sales Payment Follow-up page (own clients' Received + Due, edit due amount/date/method/status).
- **2026-07-22** Closure revenue = Package − Cost − Discount for every product. Welcome-call mode chosen at entry. Leads auto-close on registration.
- **2026-07-23** Registration date = the sales close date, shown date-only everywhere.
- **2026-07-27** Mandatory fields; Package Value / Revenue Stream locked for sales; one shared Lead Source list.
- **2026-07-31** Closure date = lead close date; the combo creates a separate Training closure row; a new payment-method option added to the shared lookup.
- **2026-08-03/04** Leads "Registration" status badge (5-step internal ladder) + `/admin/diag/lead-status`.
- **2026-08-05** Country-code picker for the client mobile, carried through to the invitation and registration.
- **2026-08-09** "Move to Inquiry" on a lead.
- **2026-08-10** Badge email fallback for foreign numbers; "Dr." name formatting everywhere.
- **2026-08-17/20** Ops staff can own leads. **Counsellor = lead owner** across all pathways, plus a backfill tool.
- **2026-09-15** Two-way Google Sheet sync for website inquiries (Apps Script bridge).
- **2026-09-23** Badge no longer shows "submitted" for combo add-ons.
- **2026-09-24** Website leads raise a portal notification instead of a team email.
- **2026-10-08** "One deal, one currency": a deal is either ₹ (locked rate) or A$ (Website Link), on every screen.
- **2026-11-11** Annual target auto-splits into quarters and months; month-only Team Performance.
- **2026-12-15** The website's "interest" text is kept in the inquiry note.
- **2026-12-16** "Not receivable – client backed out" status for unpaid instalments (Payment Follow-up).
