# Cash Expenses (petty-cash ledger) + Cash Pool

Last updated: **17 Dec 2026**. Live since **8 Sep 2026**. Lives under **HR** in goocampus.org.

**What it is for:** tracking office petty cash. Management hands cash to a team member (the "holder");
the holder logs what they spend, with bills. Everyone can see how much cash each holder still has.
Separately, the **Cash Pool** (admin only) tracks cash drawn from the bank by cheque and how much of it
has been handed to the team.

**Who uses it**
| Role | Access Master grant (HR → Cash Expenses) | Can do |
|---|---|---|
| Team member (holder) | **view + add** | see own cash book, add own expenses, edit/delete **own** expenses, download own month |
| Management | **edit** | record **Cash Given**, see **all** holders' books, manage category/vendor lists, edit/delete any expense, download everyone's month |
| Admin | (bypasses) | everything above + hard delete; **Cash Pool** |

`_cash_can_manage()` decides "management". The Cash Pool is mapped to a **non-catalogue** sub-section
(`hr/cash_pool`) that cannot be granted, so only admins (who bypass checks) get in, and its routes also
check `is_admin` directly.

---

## 1. How it works

```mermaid
flowchart TD
    BANK["Bank account"] -->|"cheque draw (admin)<br/>/hr/cash-pool/add"| POOL["Cash Pool<br/>cash_draws"]
    POOL -->|"Record Cash Given (management)<br/>/hr/cash-expenses/receive"| HOLDER["Holder's cash book<br/>cash_expenses entry_type='received'"]
    HOLDER -->|"Add Expense (holder)<br/>/hr/cash-expenses/add<br/>+ optional bill → R2"| EXP["cash_expenses entry_type='expense'"]
    EXP --> AUD["cash_expense_audit<br/>(create / edit / delete history)"]
    HOLDER --> BAL["Balance = received − spent<br/>per holder; 'Total in hand' for management"]
    POOL --> PBAL["Pool balance = total drawn − total given to team"]
    EXP --> REP["Cash Expenses Report<br/>FY month tabs Apr→Mar<br/>opening / received / spent / closing"]
    REP --> DL["⬇ Excel / ⬇ PDF (print page)<br/>one month, expenses only"]
```

### Step by step
1. **Admin** draws cash from the bank (date, cheque number, bank, amount, authorised by, drawn by) on
   **Cash Pool**.
2. **Management** records **Cash Given** to a holder on **Cash Expenses** (pop-up form).
3. The **holder** adds each expense in a pop-up: date, category, vendor, description, spent-by,
   amount, **Bill Yes/No** + optional file, **Voucher created Yes/No**, notes. A vendor typed for the
   first time is saved to the vendor list automatically.
4. The **Report** shows the balance summary and one tab per month of the financial year with that
   month's entries and a running balance. Clicking 👁 on an expense opens a side panel with its full
   history.
5. Each month can be downloaded as **Excel** or printed to **PDF** (browser "Save as PDF").

## 2. Screens (URL paths)

| Path | What |
|---|---|
| `/hr/cash-expenses` | entry page: compact balances, pop-up forms (Add Expense / Record Cash Given / ⚙ Manage lists), recent entries, month-wise **Cash Given** tabs (edit/delete Cash Given here) |
| `/hr/cash-expenses/add` (POST) | add an expense |
| `/hr/cash-expenses/receive` (POST) | record Cash Given (management) |
| `/hr/cash-expenses/edit/<id>` | edit an entry (expense: owner or management; Cash Given: management) |
| `/hr/cash-expenses/delete/<id>` (POST) | delete (expense = soft delete) |
| `/hr/cash-expenses/bill/<id>` | open the bill (short-lived R2 link) |
| `/hr/cash-expenses/history/<id>` | JSON history for the side panel |
| `/hr/cash-expenses/lookup-add`, `/lookup-remove` (POST) | add / remove a category or vendor |
| `/hr/cash-expenses/report` | read-only report, FY + member filters, "Deleted expenses" log |
| `/hr/cash-expenses/report/export` | one month's expenses as Excel |
| `/hr/cash-expenses/report/print` | one month's expenses as a print page (Save as PDF) |
| `/hr/cash-pool` (+ `/add`, `/delete/<id>`) | admin-only Cash Pool ledger |
| `/hr/cash-expenses/import-jun-aug` | one-time historical importer (already used; button removed, route kept) |

## 3. Code

All in `app.py` (search for `hr_cash_`): `_ensure_cash_expenses` (creates tables + seeds lists at
request time), `_cash_can_manage`, `_cash_audit`, `_cash_fy_months`, `_cash_fy_list`,
`_cash_pick_month`, `_cash_month_expenses`, routes `hr_cash_expenses*`, `hr_cash_entry_edit`,
`hr_cash_pool*`. Templates: `hr_cash_expenses.html`, `hr_cash_expenses_report.html`,
`hr_cash_entry_edit.html`, `hr_cash_expenses_print.html`, `hr_cash_pool.html`, `hr_cash_import.html`.
Bills: `core/storage.upload_bytes` + `presigned_get_url` (Cloudflare R2).

## 4. Tables

| Table | Holds |
|---|---|
| `cash_expenses` | every ledger line: `entry_type` (`expense` / `received`), `employee_id` (holder), date, category, vendor, description, amount, `has_bill`, `r2_key` / `bill_filename` / `bill_content_type`, `voucher_created`, `given_by`, notes, `created_by`, `is_deleted` (soft delete for expenses) |
| `cash_draws` | Cash Pool bank draws: date, cheque number, bank, amount, authorised by, drawn by, notes |
| `cash_expense_audit` | expense history: action create/edit/delete, summary, JSON snapshot, who, when |
| `lookup_options` | categories (`cash_expense_category`) and vendors (`cash_expense_vendor`); removing sets `is_active = FALSE` so old entries keep their text |

## 5. Rules and gotchas

- **Bills go to R2**, never to the server disk (Render's disk is wiped on every deploy).
- **Expense delete is a soft delete**: the row and its history stay and appear in "Deleted expenses" on
  the Report. **Cash Given delete is a hard delete** and is not in the audit trail.
- Cash Given is **view-only on the Report**; edit it from the entry page.
- Downloads are **expenses only** (Cash Given excluded), one month at a time, limited to what the viewer
  may see. To let someone export everyone's expenses, give them **edit**.
- The holder must be an **active employee** to appear in the Spent-by dropdown.
- SQL `LIKE` patterns are bound as parameters (a literal `%` breaks the database wrapper; this caused a
  500 once).
- History before Jun-2026 was **not** imported (old Excel only used to seed the dropdowns). Jun–Aug 2026
  office cash was imported once by an admin-confirmed importer. Its guard flag lives in the shared
  database, so it cannot run twice.

## 6. Changes since July 2026 (all new)

- **2026-09-08** Cash Expenses ledger (per-member, R2 bills); split into entry page + Report; editable lists with auto-saved vendors; Cash Pool (admin only); edit any entry; audit history side panel; soft-delete for expenses; one-time Jun–Aug import (then button removed); monthly Excel + PDF download.
