# Finance

Last updated: **17 Dec 2026**.

Budget planning, expense/revenue tracking, product economics, salary & subscription masters, and a
read-only view of every client registration with its payments. **FY = April–March.** Multi-currency
with live INR conversion.

**Who uses it:** admins / management (budget, salaries, subscriptions are admin-only in practice);
anyone granted Access Master **Finance → Client Registrations → view** (read-only registrations panel).

**Related money areas documented elsewhere:**
- Monthly salaries and payslips → [payroll](payroll.md) (the payroll Excel is emailed to finance on Finalise).
- Office petty cash → [cash-expenses](cash-expenses.md).
- Client payments, GST, refunds, receipts, instalments → [client-portal-registration](client-portal-registration.md) / [operations](operations.md).
- Finance → *Salaries* below is a **budget planning** master (`salary_items`). It is **not** the payroll
  system and does not pay anyone.

---

## Building blocks

```mermaid
flowchart TD
    PRJ[Projects] --> RS[Revenue Streams<br/>global, not per-project]
    RS --> PRD[Products & Services<br/>cost · sale_price · currencies · pathway]
    PRD -->|sync| RCAT[Revenue budget categories<br/>auto-mirrored from streams]
    SAL[Salary Items<br/>per employee, planning only] --> SALCAT["Salaries & Wages" category]
    SUB[Subscription Items<br/>vendor · frequency] --> SUBCAT["Software Subscription" category]
    ECAT[Expense Categories] --> BE[(budget_entries<br/>category|salary|subscription|product<br/>× month × budget/actual)]
    RCAT & SALCAT & SUBCAT & ECAT --> BE
    BE --> DASH[Dashboard · Expenses · Revenue · Project P&L · Reports]
```

### Monthly budget routine
```mermaid
flowchart LR
    S["Settings: categories<br/>(revenue ones sync from streams)"] --> E["Edit month<br/>/finance/budget/edit/&lt;m&gt;/&lt;y&gt;<br/>budget + actual per line"]
    E --> L["Lock month<br/>(freezes every line)"]
    L --> R["Dashboard / Expenses / Revenue /<br/>Project P&L / FY report"]
    L -->|needs a correction| U[Unlock month] --> E
```

## Core data model

| Table | Role |
|---|---|
| `projects` | business initiatives (name, description, status) |
| `revenue_streams` | revenue channels — **global** (legacy `project_id` nulled) |
| `products_services` | sellable items: `product_cost`, `sale_price`, `cost_currency`, `sale_currency`, `project_id`, `revenue_stream_id`, `pathway` |
| `budget_categories` | `cat_type` = expense / revenue (auto from streams) / department; `is_recurring`, `stream_id` |
| `salary_items` | per-employee planned salary cost (`monthly_cost`, `currency`, `department`, `project_id`) |
| `subscription_items` | recurring vendor cost (`cost`, `frequency`, `primary_department`) |
| `budget_entries` | **the atomic table:** exactly one of `category_id`/`salary_id`/`subscription_id`/`product_id` set, per `(fy_year, month, year)`; `budget_amount`, `actual_amount`, `budget_units`, `actual_units`, `is_locked` |

## Key routes

| URL | What |
|---|---|
| `/finance` | entry point: sends the user to the first Finance area they may open (`routes/operations/finance_registrations.py finance_index`) |
| `/finance/budget` | dashboard — monthly totals, department roll-ups, locked months |
| `/finance/budget/expenses` | expense grid (categories × months); salary/subscription auto-roll-up |
| `/finance/budget/revenue` | revenue grid (products × months, grouped by stream) |
| `/finance/budget/edit/<month>/<year>` | the entry form (expenses, salaries, subscriptions, product revenue) |
| `/finance/budget/lock/<month>/<year>`, `/unlock/<month>/<year>` | freeze / unfreeze a month |
| `/finance/budget/report` | full-FY report |
| `/finance/budget/projects` | per-project P&L (revenue − expense = net margin) |
| `/finance/budget/settings` | manage categories; **syncs revenue streams → categories** |
| `/finance/salaries`, `/finance/subscriptions` | masters (+ add/edit/delete/sync) |
| `/finance/products`, `/products`, `/products/add/<project_id>` | product catalogue + economics |
| `/projects`, `/projects/add`, `/projects/<id>` | projects |
| `/finance/registrations` | **read-only Client Registrations audit**: every pathway (UK/PLAB, AMC, Consulting, UAE, Portfolio, Training) with each client's payments; filters |
| `/finance/registrations/export.xlsx` | Excel of the current filtered list |
| `/finance/registrations/<client_id>/detail.json` | one client's detail for the side panel |
| `/api/forex-rates` | current rates JSON |

Code: budget/salaries/subscriptions/products/projects are in `app.py` (search `finance_budget`,
`finance_salaries`, `to_inr`, `get_fx_rates_inr`, `get_fy_months`). Client Registrations:
`routes/operations/finance_registrations.py` (SELECT only, never writes). Templates `finance_*.html`,
sidebar `finance_sidebar_base.html`.

## Formulas

- **Product margin (INR):** `to_inr(sale_price, sale_currency) − to_inr(product_cost, cost_currency)`.
- **Revenue line (units mode, if sale_price > 0):** `amount = units × to_inr(sale_price, sale_currency)`.
- **Subscription monthly equivalent:** monthly = cost, quarterly = cost/3, annual = cost/12, one_time = 0.
- **Currency:** `to_inr(amount, currency)` uses `get_fx_rates_inr()` (open.er-api.com, **cached 6 h**,
  built-in fallback rates), about 20 currencies.
- **FY quarters:** Q1 Apr–Jun, Q2 Jul–Sep, Q3 Oct–Dec, Q4 Jan–Mar (`get_fy_months`).
- **GST** (client payments, not budget): 18%. Packages stored ex-GST; instalments entered incl-GST and
  split ÷1.18.

## Access

- Access Master group **Finance** has sub-sections budget / revenue / expenses / salary / reports /
  registrations / settings. Only **registrations** is known to be wired into `ACCESS_ROUTE_MAP` (since
  Aug 2026). The budget/salary pages are effectively admin-only (to verify before granting anything to
  a non-admin).
- Client Registrations is read-only and safe to grant; it does show client payment amounts.

## Gotchas

- **Revenue categories are auto-synced from revenue streams**: a manually-created revenue category gets
  overwritten on the next `/finance/budget/settings` load. Deleting a stream deletes its category
  (and its budget entries).
- **Salary/subscription roll-up matches categories by name** (`"Salaries & Wages"`, `"Software Tool
  Subscription"`). Renaming those categories breaks the roll-up.
- **Locking is per month, all-or-nothing.** No category-level lock.
- **Changing a product's `sale_price` flips its entry mode** (units vs rupees), so old entries can be orphaned.
- **FY default was hard-coded as `'2026-2027'`** (to verify). FY 2027-28 starts April 2027 and needs a
  code update or year selector.
- Cost and revenue can be in **different currencies**; both convert to INR independently.
- `plab_clients.registration_date` is free text in mixed formats; the registrations panel parses it in
  Python (never cast it to a date in SQL).
- **Company → Locations** (`/company/locations`) manages the `states`/`cities` master (CRM, not finance).

## Changes since July 2026
- **2026-08-09** Finance → Client Registrations: read-only audit of all pathways + payments; Excel export of the filtered list.
- **2026-08-17/19** Registrations panel: counsellor name resolved from the lead owner; "Dr. Dr." fix; blank-page fix (no `counsellor_name` column on `plab_clients`).
- **2026-11-12/30** Payroll (separate HR section) emails the payroll Excel to the finance mailbox when a month is finalised — see [payroll](payroll.md).
