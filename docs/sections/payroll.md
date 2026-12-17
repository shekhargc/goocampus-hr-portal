# Payroll & Payslips

Last updated: **17 Dec 2026**. Live since **12 Nov 2026**.

**What it is for:** the portal works out every employee's monthly salary slip from a **salary template**
(company rules), each person's **monthly gross**, and the **leave records** (loss of pay). This replaces
the monthly salary Excel. Employees see their own slips under **My Payslips**, unlocked with a WhatsApp
OTP.

**Who uses it**
- **Payroll manager** (an admin, or anyone given Access Master **HR → Payroll & Payslips → edit**): this
  person sees **everyone's salary**, so grant it only to the payroll person.
- **Every employee:** My Payslips (their own released slips only).
- **Finance:** receives the payroll Excel by email when a month is finalised.

**Code:** `routes/hr_payroll.py` (everything below unless noted), `routes/hr_payroll_import.py` (past
statements), registered at the end of `app.py` via `register_hr_payroll(app)` and
`register_hr_payroll_import(app)`. Leave/LOP numbers come from `app.py`
(`leave_month_figures`, `leave_month_figures_exit`, `leave_type_balances`, see
[hr-leave-attendance](hr-leave-attendance.md)). Templates: `hr_payroll*.html`, `payslip_view.html`,
`my_payslips.html`.

---

## 1. The monthly flow

```mermaid
flowchart TD
    T["Salary Template<br/>/hr/payroll/template<br/>(rules by effective month)"] --> R
    S["Employee Salaries<br/>/hr/payroll/salaries<br/>(gross + exceptions, by effective month)"] --> R
    L["Leave records<br/>(LOP = same as Monthly Report)"] --> R
    R["Start month<br/>/hr/payroll → Start (POST /hr/payroll/start)"] --> D["DRAFT run<br/>one payslip per person employed that month"]
    D --> E["Admin edits per slip (drawer):<br/>TDS, KLWF, salary advance, other deductions,<br/>overrides for LOP / PT / PF / ESI"]
    E --> RC["Recalculate<br/>(re-reads leave + salaries)"]
    RC --> D
    D -->|Finalise| F["FINALISED — figures locked"]
    F -->|automatic| FM["Payroll Excel emailed to finance<br/>(Payroll Summary sheet first)"]
    F -->|Release| RL["RELEASED — employees can see slips"]
    RL --> N["✉ Email employees (optional):<br/>'your payslip is ready' link, no figures"]
    RL --> MP["My Payslips → WhatsApp OTP → view / download"]
    F -->|Re-open| D
    RL -->|Re-open| D
    D -->|Delete draft| X[Run removed]
```

Status rules (`payroll_status`): **finalise** only from draft; **release** only from finalised;
**re-open** from finalised or released (slips disappear for employees until released again);
**delete** only a draft. One run per month (`payroll_runs.period` is unique, `YYYY-MM`).

## 2. Who gets a slip in a month

`_run_employees` / `_month_employees`:
- Everyone **active** on the dashboard who had **joined by the end of that month**, **plus**
  **ex-employees whose Last working day is in or after that month**. An ex-employee with no Last working
  day set cannot be placed in a month and is left out, so set the date on their profile.
- Never: the "Admin" login account (auto-excluded), anyone marked **Not on payroll**
  (`payroll_exclusions`), stipend interns (they are not employees).
- An imported salary statement can add or skip people for that month (`payroll_run_people`).
- Someone with **no salary entry** for the month is listed as "missing salary" and gets no slip until
  one is added (the warning names link to their salary form).

## 3. How a slip is calculated

`split_gross()` + `compute_slip()`:

1. **Full-month split of the monthly gross** (from the rules in force for that month):
   - **Basic** = Basic % of gross, but at least the minimum (or a fixed per-person Basic if set).
   - **HRA** = HRA % of Basic (or of gross, depending on the rule; per-person % or fixed amount allowed).
   - **Conveyance**, **LTC**, **Medical** = fixed amounts, each only if the gross leaves room.
   - **Other Allowance** = whatever is left.
2. **Paid days** = days employed that month − LOP days. Every component × paid days ÷ days in month,
   **rounded half-up to the rupee** (Excel style, not Python rounding).
3. **PF** = PF % of (Basic + Other) or of Basic only (per rule), capped per month. Skipped if the
   person is PF-exempt.
4. **PT** (Professional Tax) = flat amount if the **full** monthly gross ≥ threshold. Skipped if PT-exempt.
5. **ESI** = ESI % of earned gross if full gross ≤ threshold (nobody qualifies today).
6. **Manual deductions** typed by the admin: TDS, KLWF, Salary Advance, Other Deductions.
   Directors' TDS can be stored as **Monthly TDS** on their salary entry (repeats). Anyone else's TDS is
   typed on the slip each month and **never copied forward**.
7. **Overrides** (per slip): LOP days, PT, PF, ESI. Example: PT waived by hand for a long leave.
8. Net pay = gross − total deductions. The slip also shows **leave taken that month** and the **FY leave
   balance**.

**Rules in the database today (`payroll_rules`, seeded once, editable on the Template page):**

| Effective from | Basic | HRA | PF | PT | ESI |
|---|---|---|---|---|---|
| 2026-04 (Apr–Sep) | flat ₹15,000 | 20% of **gross** | 12% of Basic only, max ₹1,800 | ₹200 if gross ≥ ₹25,000 | 0.75% if gross ≤ ₹21,000 |
| 2026-10 (Oct onward) | 50% of gross, min ₹18,500 | 50% of Basic (directors via per-person %) | 12% of Basic + Other, max ₹3,000 | same | same |

Conveyance ₹1,600, Medical ₹1,250, LTC 0 in both. A new rule version = add a row with a new
"effective from" month; older months keep their old rules. Salaries are also versioned by effective
month (increments).

**Verified:** the engine reproduces the Oct-2026 salary statement to the rupee for every employee.

## 4. Leave, LOP and the exit-month rules

- **LOP days** = the same "salary deduction days" the HR **Monthly Report** shows
  (`/admin/monthly-report`), so payroll and the report always agree. See
  [hr-leave-attendance](hr-leave-attendance.md) for how leave balances work.
- **Joining month:** paid only from the joining date (`eligible_days_for`).
- **Exit month (from Nov-2026, `EXIT_RULE_FROM = '2026-11'` in `app.py`):**
  - The slip stops at the employee's **Last working day** (eligible days end there).
  - Leave dated **after** the last working day is ignored (HR used to apply leave up to month end,
    which double-deducted).
  - In the exit (notice) month **no leave is taken from the balance**: every leave day that month is
    unpaid, and the balance is left untouched.
- **Whole month on leave (from Nov-2026):** if someone has approved leave on every working day they were
  employed that month, the whole month is unpaid (pays zero) and the balance is left untouched.
- Months before Nov-2026 are not changed by these rules.

## 5. My Payslips (employee side) — OTP-locked

**Screens:** `/my-payslips` (list), `/my-payslips/<id>` (view). Link in the HR sidebar for everyone.

```mermaid
sequenceDiagram
    autonumber
    actor E as Employee
    participant P as Portal
    participant DB as Postgres
    participant WA as WhatsApp
    E->>P: open /my-payslips/<id>
    P->>DB: slip WHERE id AND employee_id = me AND run released? (else 404)
    P-->>E: locked view
    E->>P: POST send-otp
    P->>DB: rate checks (30 s gap, 6 per hour); burn older codes; store HMAC hash in payslip_otp
    P->>WA: code to the employee's WhatsApp number (Official Number first)
    E->>P: POST verify-otp {code}
    P->>DB: 5 min expiry, 5 tries, single use → unlocked_until = now + 10 min
    P-->>E: slip visible; download allowed for 10 minutes
    P->>DB: every send / unlock / view / download logged in payslip_access_log
```

- A slip that isn't yours looks exactly like one that doesn't exist (404).
- Only **released** months are visible.
- The OTP code is never put in the cookie (only a hash in `payslip_otp`).
- Admin can see the access log per run: `/hr/payroll/run/<id>/log`.

## 6. Screens (URL paths)

| Path | What |
|---|---|
| `/hr/payroll` | list of monthly runs + Start a month |
| `/hr/payroll/run/<id>` | the run: every slip, totals, warnings, actions (recalc, finalise, release, re-open, export, email finance, email employees, log) |
| `/hr/payroll/run/<id>/export` | payroll Excel (Payroll Summary sheet + detail) |
| `/hr/payroll/run/<id>/finance-mail` | "Email finance again" |
| `/hr/payroll/run/<id>/notify` | "payslip ready" emails (drawer: select all or tick people) |
| `/hr/payroll/slip/<id>` (+ `/save`) | admin view / edit one slip |
| `/hr/payroll/template` | salary rules by effective month |
| `/hr/payroll/salaries` (+ `/save`, `/<id>/delete`, `/exclude`) | employee salaries; Ex-employees section; Not-on-payroll toggle |
| `/hr/payroll/bank-pf-import` (+ `/apply`) | Excel upload of bank account + PF/UAN numbers (fills **empty** fields only) |
| `/hr/payroll/import` | load past monthly salary statements as DRAFT months (`hr_payroll_import.py`) |
| `/my-payslips`, `/my-payslips/<id>` | employee's own slips |

## 7. Tables

| Table | Holds |
|---|---|
| `payroll_rules` | template versions (`effective_from` YYYY-MM, %s, caps, thresholds, company name/address on slips) |
| `employee_salary` | per person per effective month: `monthly_gross`, `hra_pct`, `basic_amount`, `hra_amount`, `monthly_tds`, `pt_exempt`, `pf_exempt`, notes |
| `payroll_runs` | one per month: status draft/finalised/released + who/when |
| `payslips` | one per (run, employee): every figure, bank/PF numbers, leave taken/balance, `overrides` (JSON) |
| `payroll_exclusions` | "Not on payroll" people |
| `payroll_run_people` | per month add/skip list from an imported statement |
| `payslip_otp` | hashed payslip codes + `unlocked_until` |
| `payslip_access_log` | every OTP send / unlock / view / download (actor, IP, time) |
| `payslip_email_log` | "payslip ready" emails (sent / failed) |
| `payroll_finance_mail` | payroll Excel emails to finance |
| `payroll_imports` | uploaded salary statements + results |

All tables are created on first use by `_ensure()` in `routes/hr_payroll.py` (once per process, additive only).
Bank and PF numbers live on `employees.bank_account_number` / `employees.pf_number`. Employees may fill
their own PF/UAN **once** on `/profile` (then it locks; HR can still edit).

## 8. Rules and gotchas

- **Money data:** never bulk-change salaries or slips without showing the founder first. Finalised and
  released months are never touched by the importer.
- **Finance mailbox:** set in code (`FINANCE_EMAIL` in `routes/hr_payroll.py`), overridable with env
  `PAYROLL_FINANCE_EMAIL`. It is emailed automatically on **Finalise**; "Email finance again" resends.
- The "payslip ready" email goes to the work email (`employees.email`), carries **no figures**, only a
  link to My Payslips.
- Apr–Sep 2026 months were loaded from the old salary statements. Their per-person Basic/HRA
  differences are stored as fixed amounts on Employee Salaries.
- The importer reads the month from the **file/tab name**. The May-2026 sheet used 30 days, and one
  file's inner sheet was labelled with the wrong month: it flags such mismatches. The Template/Attendance
  tabs inside old statement files are stale.
- Payslip OTP goes by **WhatsApp only** (no SMS). If an employee has no WhatsApp number on file they see
  "contact HR".
- Access: payroll routes check `is_admin` **or** `has_section_permission(user,'hr','payroll','edit')` in
  every route, and are also mapped in `ACCESS_ROUTE_MAP`.

## 9. Changes since July 2026 (all new)

- **2026-11-12** Payroll & Payslips built and promoted live: template, salaries, monthly run, OTP-locked My Payslips; Apr–Sep 2026 template; Monthly TDS for directors; bank + PF Excel import; "payslip ready" email; employees self-fill PF/UAN once.
- **2026-11-13** Import past salary statements as DRAFT months; a month = everyone employed that month; Ex-employees section on Employee Salaries.
- **2026-11-30** Exit date drives payroll/leave/attendance from Nov-2026; Payroll Summary sheet; payroll Excel emailed to finance on Finalise; exit-month and whole-month-leave "no balance adjustment" rule.
