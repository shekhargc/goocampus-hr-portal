# HR — Leave · WFH · Travel · Attendance · Monthly Report · Employees · KRA

Last updated: **17 Dec 2026**. For salaries see [payroll](payroll.md); for new hires see
[employee-onboarding](employee-onboarding.md); for petty cash see [cash-expenses](cash-expenses.md).

**Who uses it:** every employee (apply leave/WFH/travel, see own balance, reports, My Payslips),
reporting managers (approve their team), HR/admins (all applications, reports, attendance upload,
employee master). Access Master group **HR** controls the non-admin parts (sub-sections
`leave_management`, `late_leave`, `bulk_leave`, `attendance`, `wfh`, `official_travel`, `employees`,
`id_cards`, `letters`, `cash_expenses`, `payroll`).

**Code:** almost all in `app.py`. The leave maths is near the top of the file (`get_monthly_alloc`,
`LEAVE_TYPE_ALLOC`, `_leave_accrual_meta`, `_emp_month_alloc`, `_leave_annual_entitlement`,
`leave_type_balances`, `leave_month_figures`, `EXIT_RULE_FROM`, `_no_adjust_reason`,
`leave_month_figures_exit`, `leaver_month_employees`). Approval rules: `core/auth.py can_approve_leave`.
The financial year (FY) is **April → March** for everything here.

---

## 1. Leave

### Screens
| Who | Path |
|---|---|
| Employee | `/leave-info`, `/apply-leave`, `/apply-late-leave` (backdate up to 45 days), `/my-applications`, `/my-leave-report`, `/reports/monthly`, `/reports/quarterly`, `/reports/annual` |
| Manager | `/team-applications`, `/approvals`, `/reports/team` |
| HR / admin | `/admin/leave-applications` (Upcoming month-grouped / Past tabs), `/admin/pending-approvals`, `/admin/add-leave`, `/admin/bulk-leave`, `/admin/employee-leave-report`, `/admin/monthly-report` (+ download), `/admin/quarterly-report`, `/admin/annual-report` |
| Actions | `/approve/<id>`, `/reject/<id>`, `/admin/approve-leave/<id>`, `/admin/reject-leave/<id>`, `/modify-leave/<id>`, `/edit-leave/<id>` (admin), `/cancel-leave/<id>`, `/request-cancel-leave/<id>`, `/decline-cancel-request/<id>`, `/retrieve-leave/<id>`, `/admin/correct-leave/<id>` (admin, `routes/leave_correct.py`) |

### Flow
```mermaid
flowchart LR
    A[Employee applies] -->|"checks: working days only (no Sat/Sun/holidays),<br/>no duplicates, backdate ≤ 45 days"| B["One row per working day<br/>leave_records status = pending"]
    B --> C{"Approver<br/>(see rules)"}
    C -->|approve| D[approved — counts in balance / LOP]
    C -->|reject| E["rejected (kept in history,<br/>can be retrieved)"]
    D --> M["Modify / reschedule → back to pending"]
    D --> X["Cancel → frees the day(s), recomputes the month"]
    D --> R["Employee requests cancellation of a PAST leave<br/>→ manager approves or declines"]
    D --> F["Monthly Report: days beyond the available balance<br/>= LOP (salary deduction) → used by Payroll"]
```

**Who can approve** (`can_approve_leave`): never yourself; management (GC001–GC003) can approve each
other; any admin can approve anyone else; a reporting manager can approve their direct reports;
someone with no reporting manager can only be approved by an admin.

**Who can modify / cancel after approval** (`_leave_action_allowed`): the owner, any admin, or the
owner's reporting manager. Modify/reschedule makes the leave **pending** again. **Past** leave can only
be **cancelled**, and only by a manager/admin. The employee instead **requests** cancellation (reason
required); the leave keeps counting until the manager approves the request.

**Correcting an approved leave, past dates included** (`/admin/correct-leave/<id>`, since 31 Dec 2026):
`is_admin` only, never your own leave. Pick From / To and set each working day to full / first half /
second half / not on leave. The old rows become `modified` (kept as history, no longer counted) and the
corrected days are saved as new approved rows. Reports update at once; a **draft** payroll needs
**Recalculate**, a finalised / released one must be re-opened first.

A **cancelled** leave no longer blocks applying again on the same dates (since 13 Aug 2026).

**Table `leave_records`:** `employee_id`, `leave_type` (annual / sick / casual), `leave_date`, `days`
(0.5 for a half day), `day_portion` (full / first_half / second_half), `status`
(pending / approved / rejected / cancelled), `is_late`, `leave_group_id` (one application across several
days), `approved_by/at`, `cancel_requested`, `cancel_reason`, `cancel_requested_by/at`, `original_id` /
`modification_reason` (audit).

### Leave balance rules (the important part)
- **Entitlement 25 days per FY**, split **Annual 13 / Sick 6 / Casual 6** (`LEAVE_TYPE_ALLOC`), plus any
  old `employees.carry_forward` (added to Annual, counted once at the start of the FY).
- **Accrual: 3 days in April, 2 days in every other month** (`get_monthly_alloc`).
- Each month: **available = surplus carried in + this month's allocation**. Days taken up to that are
  paid. **Days beyond it are LOP (loss of pay)**, i.e. a salary deduction.
- **Surplus carries forward; a deficit never does.** Overusing in May does not make June's leave unpaid.
- **Leave balance** = entitlement − **paid** leave taken. LOP days were charged to salary, so they do
  **not** reduce the balance. The three type balances always add up to the total. An overdrawn type
  borrows from a surplus type (Annual first) so no card goes negative.
- One source of truth: `leave_month_figures()` (per-month deduction) and `leave_type_balances()` (FY
  balances). Every leave screen, report, dashboard pill and **Payroll** use these two, so the numbers
  always agree. (`calculate_monthly_balance` / `get_available_balance` are old and should not be reused.)

### Probation rule (new joinees only, since 6 Aug 2026)
- Applies **only** to employees who came through the HR onboarding flow, i.e. who have a
  `probation_end_date` (set at onboarding approval = joining + 3 months). **Every older employee keeps the
  full 25 days, untouched.**
- During probation they accrue **0** leave. Any leave taken is LOP.
- When HR confirms them **permanent** (`/admin/confirmations`, stamps `confirmed_at`), they accrue from
  **that whole month** onward to March (2/month, 3 in April). Type split and headline entitlement are
  scaled to match (`_leave_annual_entitlement`).

```mermaid
flowchart TD
    E[Employee] --> P{"has probation_end_date?<br/>(new onboarded joinee)"}
    P -- no --> FULL["Full 25 / FY (old rule)"]
    P -- yes --> S{"confirmation_status = permanent?"}
    S -- no --> ZERO["0 accrual — leave = LOP"]
    S -- yes --> C{"confirmed_at month vs this FY"}
    C -- "before FY start" --> FULL
    C -- "inside FY" --> FROM["Accrue from the confirmation month to March"]
    C -- "after FY end / no date" --> RULE["after FY end → 0; no date → full"]
```

### Exit month and whole-month leave (from Nov 2026, `EXIT_RULE_FROM = '2026-11'`)
- The **Last working day** on an ex-employee's profile decides the month they leave in.
- Leave dated **after** the last working day is **ignored** (HR used to apply leave to month end, which
  double-deducted in payroll). The calendar days after it show as **"Days After Exit"** and are
  deducted.
- In the **exit (notice) month**, no leave is taken from the balance: every leave day that month is
  unpaid.
- If someone has approved leave on **every working day** of a month (e.g. a long leave), the whole month
  is unpaid and the balance is left untouched.
- Months before Nov 2026 are unchanged.

### Monthly salary-deduction report
`/admin/monthly-report` (+ `/admin/monthly-report/download`, Excel). Per employee: monthly allocation,
balance at start, available, days taken, **deduction = days beyond available** (+ "Days After Exit"
for someone leaving that month). People who **left during the month** are included
(`leaver_month_employees`). Payroll takes its LOP from exactly this figure.

## 2. Holidays
`/admin/holidays` (add/delete) and `/holidays` (read-only). Table `holidays` (`holiday_date`, `name`,
`holiday_type`). Holidays and Sat/Sun are skipped when counting leave and WFH days.

## 3. Work From Home (WFH)
Screens: `/wfh/apply` (also `/apply-wfh`), `/wfh/my-requests`, `/wfh/approvals`, `/wfh/approve/<id>`
(and reject). Code: `apply_wfh`, `my_wfh_requests`, `wfh_approvals` in `app.py`.
Table `wfh_requests` (`employee_id`, `from_date`, `to_date`, `reason`, `status`, `approved_by/at`,
`rejection_reason`).

- **WFH counts working days only, like leave (since 16 Dec 2026):** the apply form counts only Mon–Fri
  non-holidays; a request that covers **only** weekends/holidays is refused; on the attendance calendar,
  a Sat/Sun or holiday inside a WFH range shows as Weekend/Holiday, not WFH; the dashboard's
  "WFH today" is empty on weekends and holidays.
- **WFH wins over leave:** applying for WFH auto-cancels overlapping pending/approved leave on those
  dates. An overlapping WFH request is refused.
- All active admins get an in-app notification (the code comment mentions the reporting manager too,
  but only admins are notified, to verify). The "admin" login account cannot apply.

```mermaid
flowchart LR
    A[Apply WFH from–to + reason] --> O{"overlaps an existing<br/>WFH request?"}
    O -- yes --> R1[Refused]
    O -- no --> W{"any working day<br/>(Mon–Fri, not holiday)?"}
    W -- no --> R2["Refused: only weekends / holidays"]
    W -- yes --> C["Overlapping leave → cancelled<br/>wfh_requests row = pending"]
    C --> AP{Manager / admin}
    AP -->|approve| OK["Approved → calendar shows WFH on working days"]
    AP -->|reject| NO[Rejected]
```

## 4. Official Travel
`/official-travel/apply|my-requests|approvals|approve|reject|cancel`. Table `official_travel_requests`
(city from the `cities` list, description required, backdate ≤ 45 days). Auto-cancels overlapping leave;
blocked by an overlapping WFH.

## 5. Attendance
- **Upload biometric punches:** `/admin/upload-attendance` (.xls/.xlsx, flat table or raw fingerprint
  export, matched on `emp_code`). Table `attendance_logs`, one row per (employee, date). A
  **re-upload of the same date overwrites**. HR can mark manual present
  (`/api/attendance/toggle-manual-present`, flag `manual_present`).
- **Time log:** `/time-log` (monthly view of punches). Attendance report emails:
  `/admin/send-attendance-report[s]`.
- **Attendance Calendar** (since 28 Aug 2026): `/hr/attendance-calendar`, one employee per month,
  each day marked Present / WFH / Travel / Leave / Applied / Absent / Holiday / Weekend (and **Left**
  after an exit date). Past and today's working days with no other status are **inferred Present**;
  future days stay blank except planned leave/WFH. Linked from the employee detail page.

## 6. Employees master
- `/admin/manage-employees` (list; "+ Add New Employee" → onboarding; "+ Add Past Employee" for
  historical staff), `/admin/employee/<id>` (tabbed profile), `/admin/employee/<id>/edit`,
  photo upload (R2), documents (`/admin/employee/<id>/docs/upload`, `/doc/<id>`, `/doc/<id>/delete`).
  Self-service: `/profile`.
- **Zoho import:** `/admin/hr/import-employees` — upload the Zoho "Employee View" .xls → preview →
  apply. It **only fills blank fields**, matches by email, or by unique name when emails differ.
- **Delete = deactivate** (`is_active = 0`), never a hard delete (a hard delete once orphaned leads and
  clients). Diagnostic: `/admin/maintenance/employee-check`.
- **`is_active` is the login switch.** Setting an employee resigned/terminated sets `is_active = 0`, and
  their open session stops on the next click. The profile Status dropdown is driven by `is_active` (a
  stale `employment_status` used to deactivate people silently on save; fixed 15 Jul 2026).
- Key columns on `employees`: `name`, `emp_code` (GC###), `email` (work), `personal_email`, `phone`,
  `personal_phone`, `official_number` (= WhatsApp number used for OTP), `department`, `designation`,
  `joining_date`, `last_working_day`, `reporting_to`, `carry_forward`, `is_admin`, `is_active`,
  `employment_status`, `confirmation_status`, `probation_end_date`, `confirmed_at`, `photo_url`,
  `bank_account_number`, `pf_number`, `pf_start_date`, insurance fields, `password` (SHA-256).

## 7. Probation → permanent confirmations
`/admin/confirmations` (admin sees all; a reporting manager sees their own reports) → **Confirm as
Permanent** (`/admin/confirmations/<emp_id>/confirm`, stamps `confirmed_at`/`confirmed_by`). Reminder
emails to the manager + admins once probation is over: daily **09:15 IST** job `_probation_reminder_job`,
also run whenever the page opens; sent once (`confirmation_reminder_sent_at`).

## 8. KRA (Key Result Areas)
`/kra/*` (dashboard, admin templates/assignments/report, employee and manager rating pages). Admin
builds **templates** (`kra_templates` + `kra_template_items`, grouped by `kra_categories`: Target,
Knowledge, Customer Handling, HR, Extra Mile, Interpersonal Skill), **assigns** them per FY
(`kra_assignments`), then employee and manager rate **monthly** (`kra_monthly_ratings`: separate
`employee_rating` / `manager_rating` 0–10, independent submit flags) with notes (`kra_monthly_notes`).
Reports `/kra/admin/report`, `/kra/report`. FY April–March. No changes since July 2026. Note: the
Access Master **KRA** group exists in the catalogue but its routes are not mapped, so ticking it has no
effect (to verify).

## 9. Gotchas
- FY starts **April**: April accrues 3 days, other months 2.
- LOP days cut salary but never reduce the leave balance.
- New probation rules apply only to onboarded joinees; **never back-apply to old staff** (founder rule:
  never touch old data).
- Attendance re-upload for a date overwrites the earlier punches.
- WFH and Travel auto-cancel overlapping leave (leave never wins).
- SQL in this area uses `strftime(...)` which the database wrapper translates to Postgres `TO_CHAR`.
- When adding a new HR page: add it to the Access Master catalogue + `ACCESS_ROUTE_MAP` + **both**
  branches (admin and non-admin) of `templates/hr_sidebar_base.html`.

## 10. Changes since July 2026
- **2026-07-15** Employees no longer silently deactivate on profile save; delete = soft deactivate; employee-check diagnostic.
- **2026-08-03/05** Employee onboarding (see [employee-onboarding](employee-onboarding.md)); tabbed employee profile; probation → permanent confirmations queue + 09:15 reminder job.
- **2026-08-06** Leave: no accrual during probation; pro-rata from the permanency month; **only** for new onboarded joinees; reports gated too.
- **2026-08-13** All Leave Applications split into Upcoming / Past tabs; cancelled leave no longer blocks re-applying.
- **2026-08-19** `is_active` enforced on every request (resigned staff logged out immediately); forced password change from the first-name default.
- **2026-08-23** Zoho employee-details importer (fill blanks only).
- **2026-08-28** Per-employee Attendance Calendar; inferred Present for past working days.
- **2026-11-12** Payroll & Payslips (see [payroll](payroll.md)); employees can self-fill PF/UAN once on `/profile`.
- **2026-11-30** Exit date drives leave report / attendance / payroll; exit month and whole-month leave = no balance adjustment.
- **2026-12-16** WFH counts only working days (form, calendar, dashboard).
- **2026-12-31** Admin can correct an approved leave (dates, full / half day), past dates included.
