# Employee Onboarding

Last updated: **17 Dec 2026**. Live since **3 Aug 2026** (refinements live 5 Aug 2026).

**What it is for:** HR brings a new hire on board by entering only the basics, emailing them a secure
link, and letting them fill in the rest themselves. HR reviews and approves, which creates the real
`employees` record. Everything the hire uploads (documents, photo) is stored in **Cloudflare R2** so it
survives deploys.

**Who uses it:** HR/admins (Access Master HR → Employee Directory for the sidebar link; the onboarding
routes themselves are admin-only), the new hire (public link, no login), the reporting manager
(probation confirmation).

Approval does **not** send login details. The new employee logs in with their employee code + the
default password (their first name) **and is forced to choose a new password on first login**, or uses
WhatsApp OTP with their mobile (see [logins-and-sessions](logins-and-sessions.md)).

## The flow

```mermaid
flowchart TD
    A["HR → Onboarding<br/>enter basics (name, email,<br/>auto GC code, joining date,<br/>designation, reporting, dept, number)"] --> B["Send Invite<br/>(email fires on click)"]
    B --> C["New hire opens the secure link<br/>/onboarding/&lt;token&gt; — no login"]
    C --> D["Self-fills: photo, personal<br/>(DOB, mobile, personal email,<br/>emergency contact*), experience,<br/>hobbies, insurance &amp; dependents,<br/>documents, bank"]
    D -->|Save &amp; finish later| C
    D -->|Submit for review<br/>*mandatory fields checked*| E["Status: Submitted"]
    E --> F["HR → View → reviews<br/>details + documents"]
    F -->|Approve| G["employees row created<br/>+ experience / documents / dependents copied<br/>+ photo carried over<br/>+ probation: status=probation,<br/>probation_end_date = joining + 3 months<br/>+ personal welcome email to the hire"]
    G --> H{"Aadhaar / PAN / Degree<br/>all on file?"}
    H -->|No| I["🟠 'Documents pending' mark<br/>on the profile + reminder at approval"]
    H -->|Yes| J["✓ Key documents on file"]
    I --> K["Hire logs in → My Profile<br/>OR reopens the link<br/>→ fills only the blanks<br/>+ uploads the missing docs"]
    K --> H
    G --> P["After 3 months: reminder to manager + admins<br/>→ /admin/confirmations → Confirm as Permanent<br/>→ leave starts accruing from that month"]
```

## What HR does

- **`/admin/onboarding`** (HR sidebar → *Onboarding*). Enter the basics; the **Employee Code is
  auto-suggested** as the next `GC###` (`_next_emp_code`, counts pending invites too). Click **Send
  Invite** to email the link (`_send_onboarding_invite_email`). If email fails, the screen says so; use
  **Copy Link** and send it another way.
  **"+ Add New Employee"** on *Manage Employees* points here; the old quick-add is kept only as
  **"+ Add Past Employee"** (historical/exited staff who already have a code).
- **View → Approve & Add to Employees** creates the `employees` row, copies experience, documents and
  dependents into the employee-keyed tables, sets **probation** (`confirmation_status='probation'`,
  `probation_end_date` = joining + 3 months), and sends a **personal welcome email** to the new hire
  (`_send_employee_welcome_email`). If the 3 key documents aren't on file, a reminder is flashed and the
  profile shows the orange mark.
- **📣 Send Welcome Announcement to Team**: a deliberate button (never automatic) that emails all active
  employees + the new member.
- **Delete** removes the onboarding record + its documents. A test employee with no history is
  hard-deleted; otherwise the employee is deactivated (history preserved).
- Admin-only profile fields: company insurance (UHID number, provider, activation date = joining + 3
  months), PF number + PF start date.
- **Confirmations:** `/admin/confirmations` lists people whose probation has ended and those still on
  probation. **Confirm as Permanent** stamps `confirmed_at` / `confirmed_by`. Reminders go daily at
  09:15 IST until confirmed (one reminder per person, `confirmation_reminder_sent_at`). Leave rules for
  probation: see [hr-leave-attendance](hr-leave-attendance.md#probation-rule-new-joinees-only-since-6-aug-2026).

## What the new hire does

- Opens the **secure token link** (no login). The token *is* the key. They can **Save & finish later**
  and come back to the same link.
- **Mandatory to submit** (lenient on save): personal mobile, DOB, personal email, emergency contact
  (name/number/relation). Documents are **optional** to submit.
- **Insurance & Dependents:** marital status → Married = spouse + children (several) / Unmarried =
  parents; each with first/last name and DOB (age calculated automatically).
- **After submitting/approval** the link stays usable in "fill-the-blanks" mode: fields already entered
  are **locked**, only blanks + missing documents remain editable.
- Once approved they can also **log in → My Profile (`/profile`)** to complete blank fields, upload
  missing documents and their photo, and fill **PF Number / UAN once** (then it locks; HR can still edit).

## The "Documents pending" rule

`aadhaar`, `pan`, `degree` are the 3 **required** documents (`ONBOARDING_REQUIRED_DOCS`). They never
block submission or approval. Until all three are on file the employee's profile and the onboarding
review show a **🟠 Documents pending** badge; once complete it turns into a green **✓ Key documents on
file**. `_missing_required_docs()` works it out from `employee_documents`.

## Data model

| Table | Holds |
|---|---|
| `employee_onboarding` | staging + tracking record: HR basics + the hire's personal/bank fields, `status` (created → invited → in_progress → submitted → completed / cancelled), `photo_filename`, `personal_email`, `employee_id` (set at approval), timestamps |
| `employee_onboarding_experience` | work-experience rows keyed to `onboarding_id` |
| `employee_onboarding_documents` | uploaded documents (R2 keys) keyed to `onboarding_id`; types aadhaar / pan / degree / offer_letter / payslip + any number of named "other" |
| `employee_dependents` | spouse/children/parents, keyed by `employee_id` **or** `onboarding_id` |
| `employee_experience` | **employee-keyed** experience, used by the profile for ALL staff (old + new) |
| `employee_documents` | **employee-keyed** documents (R2), used by the profile for ALL staff |
| `employees` (added cols) | `blood_group`, `hobbies`, `official_number`, `personal_email`, `personal_phone`, `bank_*`, `marital_status`, insurance fields, `pf_number`, `pf_start_date`, `confirmation_status`, `probation_end_date`, `confirmed_at`, `confirmed_by`, `confirmation_reminder_sent_at` |

Rich data lives in the employee-keyed tables so old employees get the same profile sections (empty,
editable, never back-filled). On approval, onboarding experience/documents/dependents are copied
across; later gap-fills are synced too (`_sync_onboarding_docs_to_employee`).

## Routes & files

- Public: `GET/POST /onboarding/<token>` (`onboarding_public`), template `onboarding_form.html`.
- Admin: `/admin/onboarding` (list + create), `/admin/onboarding/<id>` (review),
  `/admin/onboarding/<id>/send-invite|approve|cancel|announce|delete`,
  `/admin/onboarding/doc/<doc_id>` (R2 short-lived download link).
  Templates `admin_onboarding.html`, `admin_onboarding_detail.html`.
- Confirmations: `/admin/confirmations`, `/admin/confirmations/<emp_id>/confirm` (template
  `admin_confirmations.html`), job `_probation_reminder_job`.
- Employee profile: `/admin/employee/<id>` (tabbed view) + `/edit`;
  `/admin/employee/<id>/docs/upload`, `/admin/employee/<id>/doc/<doc_id>`, `/…/delete`. Self-service:
  `/profile`.
- Photos: `/profile/upload-photo` + `/admin/employee/<id>/upload-photo` → R2
  (`_save_employee_photo_bytes` → key `employee_photos/<code>.<ext>`); served through the
  `/static/photos/<file>` route override (`serve_employee_photo`), which redirects to a short-lived R2 link.
- Zoho bulk import of old employee details: `/admin/hr/import-employees` (fills blanks only).
- Onboarding tables are created on first use by `_ensure_employee_onboarding(conn)`.

## Gotchas

- **Photos and documents must go to R2.** Render's disk is wiped on every deploy. Photos uploaded before
  4 Aug 2026 were lost and must be re-uploaded once.
- **Email depends on Resend.** If the invite says "Could not send the email", check
  `/admin/diag/email-test` (the Resend domain must be verified; see
  [platform-operations](platform-operations.md)).
- **Welcome announcement is manual** so approving a *test* profile never emails the whole company.
- The probation leave rule applies **only** to people with a `probation_end_date` (i.e. onboarded through
  this flow). Never add that date to old staff.
- The new hire's WhatsApp OTP login uses Official Number, then personal phone. Make sure one of them is a
  real WhatsApp mobile.

## Changes since July 2026 (built after the July docs)
- **2026-08-03** Onboarding live: HR invite → self-fill → review/approve; profile shows/edits all sections for old and new staff; "+ Add New Employee" → Onboarding; `/admin/diag/config`.
- **2026-08-04** Employee photos (profile + onboarding) to R2; logged-in employee can fill blanks + upload missing documents; email sender aligned + `/admin/diag/email-test`.
- **2026-08-05** Insurance & dependents; probation → permanent confirmations + reminders; PF fields; personal welcome email; tabbed profile (banner + tabs).
- **2026-08-06** Leave accrual follows probation (new joinees only).
- **2026-08-19** First login on the default password forces a password change.
- **2026-08-23** Zoho employee-details importer.
- **2026-11-12** Employees can self-fill PF Number / UAN once; bank + PF bulk import in Payroll.
