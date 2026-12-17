# Payments, Instalments, Refunds, Transfers & Receipts

> New page, written **2026-12-17**. Covers money for **goocampus.org portal clients** only.
> goocampus.in doctor payments (Razorpay, PGCP packages) are in [goocampus-in.md](goocampus-in.md).
> HR petty cash and payroll are in [hr-leave-attendance.md](hr-leave-attendance.md).

## Plain-English summary

| Thing | What it means | Where it is kept |
|---|---|---|
| **Package** | the price of the plan the client bought (ex-GST) | `client_registrations` / `plab_clients`: `package_amount`, `discount_allowed`, `final_package` |
| **Instalment plan** | up to 4 planned payments, with due date, method and status | `inst1..4_amount/_date/_method/_status/_note` on `client_registrations` (amount stored **ex-GST**) |
| **Payment received** | money that actually arrived, approved by Operations | `ops_payments` (one row per receipt of money, per pathway) |
| **Not receivable** | a planned instalment that will never come (client backed out) | `inst{N}_status='Not Receivable'` + `installment_closures` log |
| **Refund** | money paid back to a client | `refunds` ledger (+ `refund_requests` worksheet for drop-outs) |
| **Internal transfer** | a client moving to another pathway, money carried over | `internal_transfers` (+ `internal_transfer_items`) |
| **Receipt** | a PDF "we received your money" note for the client | `ops_receipts` (separate; does not feed the ledger) |

**GST** is always 18%:
- Packages are stored ex-GST.
- Instalments are **typed including GST** and stored ÷1.18.
- Screens show *Amount + GST = Total*.
- Two things carry **no GST**: **Website Link** (A$ paid directly abroad) and **Discount**.

## The instalment lifecycle

```mermaid
flowchart TD
    A[Sales enters up to 4 instalments<br/>on the closed-client form<br/>typed incl. GST → stored ÷1.18] --> B[(client_registrations inst1..4)]
    B --> C{Status}
    C -->|Pending / due date| D[Sales → Payment Follow-up 'Due'<br/>Ops → Payment Follow-up]
    D -->|sales marks Received| E[Ops → Payment Approvals<br/>/operations/payment-approvals]
    E -->|Approve: confirm actual total| F[(ops_payments row<br/>source='installment'<br/>+ installment_approvals)]
    F --> G[Client app push 'Payment received'<br/>client dashboard shows Received]
    E -->|Reject| R[(installment_approvals rejected)]
    D -->|client backed out<br/>reason required| N[Not receivable – client backed out<br/>leaves every Due list and total]
    N -->|admin only| D
    N -. link .-> RW[Refund worksheet]
```

### Sales → Payment Follow-up (`/sales/payment-followup`)

- A rep sees only their own clients (`counsellor_id`); admins see everyone.
- Three groups: **Received**, **Due** (with due dates), **Closed – not receivable**.
- The rep can update a due instalment's total, date, method or status (`sales_payment_update`).
  The total is stored ÷1.18 unless the deal is A$ / Website Link. Changes go to
  `client_registrations`, the single source of truth, and feed the Payment Approvals list.
- **Close as "Not receivable – client backed out"** (added 2026-12-16, `routes/instalment_closures.py`):
  - a reason is required (max 500 chars);
  - refused for an instalment that is already received or approved;
  - writes `inst{N}_status='Not Receivable'` and an `installment_closures` row
    (who / when / previous status).
  - **Only admins can reopen** it (`POST /payments/instalment/<reg_id>/<inst_no>/reopen`). The
    log row is stamped, never deleted.
  - The lead edit form keeps the instalment closed.
  - The client dashboard hides it from the due list and total.

### Ops → Payment Approvals (`/operations/payment-approvals`, `ops_payment_approvals`)

- Lists instalments marked **Received** that have no decision yet.
- **Approve** (`/operations/payment-approvals/<reg_id>/<inst_no>/approve`):
  - Requires the client's master record to exist (Ops Verification done). Without it the
    payment would break a foreign key, so the button gives a clear message instead.
  - The approver can edit the **actual total received** (incl. GST) for split or bundled collections.
  - Posts an `ops_payments` row (`source='installment'`, pathway, currency) and an
    `installment_approvals` row, then sends the client a push notification.
  - Website Link deals are posted flat (no ÷1.18).
- **Reject** only stamps `installment_approvals.status='rejected'`.
- A payment's status is **never inferred from the date**. A past due date does not mean the
  money arrived.

### Ops → Payment Follow-up (`/operations/payment-followup`)

Every pending instalment across clients, plus the "Closed – not receivable" group. Each closed
row has a refund-worksheet link for people with the refunds grant.

### Pathway Payments pages

`/operations/<pathway>/payments` (PLAB: `/operations/payments`), modules `{au,cs,uae,pf,tr}_payments.py`.

- Per-client payment records with **+ Add Payment**. The shared add form gets `?pathway=`
  (`_PAY_PATHWAYS`), otherwise it defaulted to UK.
- **Payment Summary download**: cumulative Excel with S.No first.
- Instalment labels are standardised to "1st..4th Installment".

## Payments Hub (admin, all pathways)

`/admin/payments` (`admin_payments_hub`, `admin_payments_hub.html`). Grant `clients / payments_hub`.

- Lists the latest 500 `ops_payments` rows, searchable by name or reg no, with method and pathway filters.
- Totals: ₹ total + GST, plus a **separate A$ card**. Website Link / foreign payments are never
  added into ₹ totals (`FX_PAY_ROW_SQL`).
- **Add / edit payment** (`/admin/payments/add`, `/admin/payments/<id>/edit`):
  - Methods (`HUB_PAYMENT_METHODS`): Bank Transfer, Cash Deposit, Online Payment, Cheque,
    Website Link, Discount, "Switched from other program".
  - GST is calculated by `_compute_payment_amounts(total, method)`, **GST-inclusive**:
    base = total ÷ 1.18. Discount and Website Link have no GST.
  - "Switched from other program" asks for the source product and keeps an `internal_transfers`
    row in step (`_sync_internal_transfer`).
  - Adding a payment notifies admins in the portal (`_notify_payment_added`). Despite its
    comment it notifies `is_admin` staff only.

## Refunds

There are two layers: a **worksheet** for drop-outs, and the **ledger** that records refunds
actually paid.

```mermaid
flowchart TD
    A[Ops sets Account Status =<br/>'Dropped and Refunded'] --> B[Clients → Refund Requests<br/>/admin/refund-requests<br/>pathway tabs · search]
    B --> C[Worksheet<br/>/admin/refund-requests/&lt;client_id&gt;/worksheet]
    C --> D[Paid ex-GST = SUM ops_payments.amount_paid<br/>editable Total Paid]
    C --> E[Itemised spend:<br/>Consulting fee · Welcome kit, UK/AMC only ·<br/>one line per delivered service record]
    D & E --> F[Refund due = Paid − Spent<br/>Save / Submit → pending]
    F --> G{Approver}
    G -->|any ONE of 3 management codes<br/>or an admin| H[Approve → refunds ledger row<br/>+ notify the ops raiser]
    G --> I[Reject + reason → notify]
    H --> L[(refunds)]
    M[Manual refund<br/>/admin/refunds/add] --> L
    T[Approved internal transfer<br/>with a refund part] --> L
```

- **Refund Requests** and the worksheet: grant `clients / refunds` (the same toggle as the ledger).
- **Approval**: `_is_refund_approver` = any one of the management employee codes
  (`MANAGEMENT_CODES` in `core/auth.py`) or an `is_admin` account.
- On approval the ledger row is posted with **today's date** and method "Bank Transfer". If the
  real payment differs, edit or record it accordingly (to verify whether the ledger row is editable).
- **Nothing is client-facing**: no email, and the dashboard never shows the account status.
- **Refunds ledger** (`/admin/refunds`) also has a work list: clients marked "Dropped and
  Refunded" that have no refund row yet.
- The spend lines reuse each pathway's `*_SERVICE_COLUMNS`. UK Expenses uses the same
  "received ex-GST" figure (`_refund_paid_ex_gst`), so the numbers agree
  (see [operations.md](operations.md#uk-pgcp-service-cost-tracking-admins-only)).
- Refund policy text (what clients agree to): `/admin/policies/refund`.

## Internal transfers

A client moves from pathway A to pathway B (e.g. AMC → Standard Consulting). Raised from the
Clients menu or from the **⇄ Request Transfer** button on any client profile (opens in a
minimal "focus" layout).

```mermaid
flowchart TD
    R[Requester: sales or ops<br/>grant clients/internal_transfers ADD] --> N[/admin/internal-transfers/new<br/>source client · destination product · reason<br/>money split: Transfer + Utilized items + Refund = Amount Paid ex-GST/]
    N --> P[(internal_transfers status=pending<br/>all admins notified)]
    P -->|Reject, is_admin only| X[nothing created<br/>requester notified]
    P -->|Approve, is_admin only| E[_execute_internal_transfer]
    E --> E1[New destination master<br/>personal/contact/counsellor copied<br/>status Pending Verification]
    E --> E2[Source marked Switched Program]
    E --> E3[Transfer payment on new record<br/>+18% GST on top]
    E --> E4[Refund part → refunds ledger]
    E --> Q1[completion_stage = awaiting_sales<br/>requester notified]
    Q1 --> S[Requester fills plan/package/stage<br/>on the pathway edit form<br/>/internal-transfers/completion]
    S -->|submit-for-ops| Q2[awaiting_ops → Ops Verification queue]
    Q2 -->|verify| DONE[In Process · completed]
    Q2 -->|return-to-sales| S
```

- The money split is on **Amount Paid ex-GST**: Transfer + Utilized (line items) + Refund must
  equal it, within ₹1.
- The new record's registration number comes from the destination product's **pathway column**
  (not its name).
- Approve and reject are **real admins only** (`_is_real_admin`, `is_admin=1`, stricter than
  `@admin_required`).
- Profiles show badges at both ends (`client_transfer_info`).
- `/admin/internal-transfers/reconcile` links old free-text "Switched Program" records to real products.
- **No welcome email** is sent for transfers (only new registrations get one).
- Completion routes: `routes/internal_transfers_completion.py`
  (`/internal-transfers/completion`, `/<tid>/submit-for-ops`, `/<tid>/verify`, `/<tid>/return-to-sales`).
  They appear in the Internal Transfer tab of the [verification queues](client-portal-registration.md#verification-queues).

## Receipts (Operations › Receipts)

`/operations/receipts`. Grant `operations_shared / receipts` (view / add / edit).

- For **internal clients only**: pick the doctor from `plab_clients` (search across all pathways).
- Fields: amount, date paid, what it is for (max 150 chars), description (max 400), payment mode
  (Bank transfer / UPI / card / cheque / cash / other) + reference.
- Permanent number **`GC/RCPT/<FY>/NNNN`** (per financial year, advisory lock, never editable).
- **A receipt, not an invoice**: INR only, no GST, no GSTIN, signed "GooCampus Team". A one-page
  PDF made by fpdf2 (`ops_receipts.py`: `build_pdf`, `inr()`, `words()` in lakh/crore).
- **Send** emails the PDF (client in To, extras in CC). **Cancel / restore** is available to the
  team; **Delete** is admin-only (for test receipts). Every action goes to `ops_receipt_log`.
- Receipts **do not** feed `ops_payments` or the client profile.

## AMC AUD forex ("one deal, one currency")

AMC 1 and AMC 2 are priced in **Australian dollars**. Any plan can now carry a foreign currency.

- **Where the price lives**: Packages (`plan_packages.currency`, `fx_markup_pct`,
  `fixed_sales_revenue`). The old `/admin/amc-aud-pricing` page redirects there.
- **Route 1, pays GooCampus in ₹**:
  - INR = foreign amount × (live rate + markup, 3% for AMC);
  - the rate is **locked on the lead** with date and time and never re-floats;
  - instalments are in ₹ incl. GST.
- **Route 2, pays via Website Link**: a flat A$ amount, no GST, no conversion. Shown as **A$
  everywhere**: approvals, payments, hub, follow-ups, client dashboard.
- Data:
  - `client_registrations.pay_currency` and `ops_payments.currency` (default INR);
  - helpers `cur_sym()`, `reg_currency()` (any instalment with method "Website Link" ⇒ AUD);
  - `amc_aud_quote(plan_type, conn, product_id)`, `get_fx_rates_inr()`;
  - endpoints `/api/amc-aud-quote`, `/api/forex-rates`.
- **Sales revenue is fixed** for these plans (AMC 1 ₹15,000, AMC 2 ₹20,000), not package − cost.
- **AMC MCQ (training) clients see only instalments paid**, never a package value.
- Audit and repair of old rows: `/admin/diag/amc-currency` (preview → Apply).

## Related reports

- **Finance → Client Registrations** (`/finance/registrations`, `routes/operations/finance_registrations.py`):
  a read-only audit of every pathway's clients with their payments, plus an Excel export.
  Grant `finance / registrations`.
- `/admin/installment-check`, `/admin/fix-training-installments`: preview-first repair tools.

## Tables

`client_registrations` (inst columns, `pay_currency`) · `ops_payments` (`source`,
`source_product`, `currency`, `pathway`) · `installment_approvals` · `installment_closures` ·
`refunds` · `refund_requests`, `refund_request_items` · `internal_transfers`,
`internal_transfer_items` · `ops_receipts`, `ops_receipt_log` · `plan_packages` (currency
fields) · `sales_leads` (forex lock columns).

## Emails / WhatsApp / notifications

| Event | Who hears |
|---|---|
| Instalment approved | client: app push "Payment received" |
| Payment added in the hub | admins: portal notification |
| Transfer raised / approved / rejected | admins / the requester: portal notification |
| Refund approved / rejected | the ops raiser: portal notification (never the client) |
| Receipt sent | client (+ CC): email with PDF from "GooCampus <the company info@ sender address (set in env)>" |

## Gotchas

- The stored instalment amount is the **base**. Multiply by 1.18 for display; never re-divide a
  stored value. The July 2026 verify table did this and showed wrong numbers.
- ₹ totals must exclude A$ rows.
- `ops_payments.registration_number` references `plab_clients`, so no payments can be posted
  before Ops Verification.
- `installment_approvals` may lack its UNIQUE constraint on live (created before it was added),
  so code uses explicit upserts, not `ON CONFLICT`.
- The exact account-status string is **"Dropped and Refunded"** (shown as "Dropped & Refunded").
- Never delete or rewrite old payment rows. Transfers and refunds are **additive ledgers**.

## Changes since July 2026 (dated)

- **2026-07-10** AMC AUD pricing: live quote + rate lock at lead generation; fixed sales revenue.
- **2026-07-14** Website Link (flat A$) payment option; currency per plan type in Packages.
- **2026-07-16** Sales Payment Follow-up; received instalments labelled.
- **2026-07-18** Payment status never inferred from the date.
- **2026-07-20/21** Payment-approval 500s fixed (table/column created at request time; no `ON CONFLICT`).
- **2026-07-30/31** Instalment wording standardised; Add Payment on every pathway; Payment Summary download.
- **2026-08-07** Client refund workflow: drop-out worksheet + approval by any one approver (3 management codes or an admin) → refunds ledger; Refund Requests with pathway tabs, search, editable Total Paid.
- **2026-10-08** "One deal, one currency" (₹ vs A$) across sales, approvals, payments and the client portal.
- **2026-10-14** Add Payment for non-UK pathways no longer opens the UK form.
- **2026-10-29** Operations › Receipts (number, PDF, email, cancel, admin delete).
- **2026-12-16** "Not receivable – client backed out" instalment status + `installment_closures` log.
