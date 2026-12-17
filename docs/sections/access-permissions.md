# Auth, Roles & Access Master (the security backbone)

Last updated: **17 Dec 2026**. How user types, roles and per-section permissions work. **Read this
before touching anything permission-related**: a wrong grant either locks staff out or exposes data
(salaries, client payments).

How each kind of user **logs in** (password, WhatsApp OTP, SMS OTP, sessions, the OTP security fix) is
now in [logins-and-sessions](logins-and-sessions.md).

---

## 1. User worlds (summary)

| User world | Login | Session flags | Table |
|---|---|---|---|
| **Employees** (staff) | `/login` — mobile + WhatsApp OTP, or emp_code + password | `user_id`, `is_admin`, `emp_code` | `employees` |
| **Clients** | `/client/login` — mobile + password, or WhatsApp OTP | `user_id`, `is_client` | `client_accounts` |
| **Partners** | `/login` partner toggle — mobile + OTP, or email + password | `user_id`, `is_partner` | `partners` |
| **goocampus.in doctors** | goocampus.in → `/api/pg/otp/*` | token (not a portal session) | `pg_users` |

All three portal worlds share `session['user_id']`; the `is_client` / `is_partner` flags keep them
apart. See [logins-and-sessions §1](logins-and-sessions.md#1-the-session-model-goocampusorg).

## 2. Decorators (`core/auth.py`, the coarse gate)

- `@login_required` — an **employee** session. Client sessions → client dashboard, partner sessions →
  `/login`, and an employee who is missing or `is_active = 0` is logged out on the spot.
- `@admin_required` — an active employee who is `is_admin = 1` **or** holds at least one Access Master
  grant (`user_section_permissions.can_view = 1`). So granted non-admins pass this gate, and the
  fine-grained check (section 4) then decides the actual section.
- `@client_required` — `session['is_client']`.
- `@sales_access_required` — legacy sales module access (`module_access` table, or admin/management).
- `MANAGEMENT_CODES = GC001, GC002, GC003` (management: announcements, leave cross-approval).
- `can_approve_leave()` — leave approval rules (see [hr-leave-attendance](hr-leave-attendance.md)).

## 3. Sales roles

Table `sales_team` (`employee_id`, `manager_employee_id`, `role`). `get_sales_role(user)`:
**admin** (is_admin) > **viewer** (read-only, `module_access.access_level='admin_view'`) > **manager**
(self + direct reports) > **rep** (self only). `get_visible_sales_employee_ids(user)` applies the
who-sees-whom scoping. Sales Verification (fill) shows a non-admin only their own leads.

## 4. Access Master — the permission grid

**This is THE authorization system for staff.** Table **`user_section_permissions`**:
`subject_type` (`employee` / `partner`), `subject_id`, `main_section`, `sub_section`, `can_view`,
`can_edit`, `can_add` (plus a legacy `employee_id` column that older rows used; still honoured).

```mermaid
flowchart TD
    REQ[Any request] --> HOOK["before_request:<br/>access_master_request_audit()"]
    HOOK --> MAP{"endpoint in<br/>ACCESS_ROUTE_MAP?"}
    MAP -->|no| ALLOW2["allow — NOT gated<br/>(only the decorator applies)"]
    MAP -->|yes| U{"logged-in employee?"}
    U -->|no| ALLOW3[skip — decorators handle it]
    U -->|yes| ADM{is_admin?}
    ADM -->|yes| ALLOW[allow — admins BYPASS everything]
    ADM -->|no| CHK["has_section_permission(user, main, sub, action)"]
    CHK -->|granted| RUN[run route]
    CHK -->|denied| DENY["API → 403 JSON<br/>page → flash + redirect to /dashboard<br/>dashboard itself → 'No sections assigned yet' page"]
    RUN --> TPL["templates: can_access(main, sub, action)<br/>and can_use_route(endpoint) hide nav items + buttons"]
```

**The pieces (all in `app.py`, near the end of the file, ~L48,300–52,770):**
1. **`ACCESS_SECTION_CATALOG`** (~L48,322): the groups and sub-sections shown in the Access Master
   screen. Groups today: `plab_pathway`, `australia_pathway`, `consulting_pathway`, `uae_pathway`,
   `portfolio_pathway`, `training_pathway`, `operations_shared`, `partners`, `sales`, `hr`, `kra`,
   `finance`, `company`, `colleges`, `whatsapp`, `clients`, `dashboard`, `partner_portal` (partner
   accounts' own portal), `goocampus_in` (its "Pathway Support Requests" sub-section covers the
   International dashboard requests).
2. **`ACCESS_ROUTE_MAP`** (ends ~L52,451): endpoint name → `_ap(main, sub, action)`. Hundreds of entries.
3. **`ACCESS_MASTER_ENFORCE = True`** (since 1 Jun 2026): denials are real. `False` would only log.
4. **`access_master_request_audit()`** (before-request hook, ~L52,611): enforces the map for non-admin
   employees; every would-deny is logged as `ACCESS_AUDIT user=… endpoint=…` in the Render logs.
5. **`has_section_permission(subject, main, sub, action)`** (~L52,681): admin → True. **Operations-department
   staff always get the two verification queues** (`sales/sales_verification`, `sales/ops_verification`).
   Otherwise it reads the flag for (subject_type, subject_id, main, sub), then the legacy `employee_id`
   row. Any error → False. Action must be `view`, `edit` or `add` (anything else, e.g. `delete`, is
   admin-only by design).
6. **`can_access(main, sub, action)`** and **`can_use_route(endpoint)`**: Jinja globals that hide
   sidebar links and buttons the user could not use.

**Admin screens:** `/admin/access-master` (two modes: **by person**, which saves every sub-section
0/1 = authoritative; and **by section/department**, bulk with a **Grant / Revoke** toggle, nothing
pre-ticked, showing each member's exact current access), `/admin/access-master/summary` (read-only:
every active employee and their V/E/A badges), save endpoints `access_master_save` /
`access_master_save_bulk`. Mapped to `company/access_master`.

**Housekeeping at boot:** `migrate_partner_section_permissions_once` (legacy partner rows → this table),
`migrate_partners_to_own_group_once` (re-keys Partners grants before
`cleanup_orphan_access_permissions` removes rows for sub-sections that no longer exist). Guarded by
`_import_markers`.

### Special cases worth knowing
| Area | How it's gated |
|---|---|
| **Payroll** | every admin payroll page needs `hr/payroll` **edit** (it shows everyone's salary) and re-checks in-route. **My Payslips is deliberately not mapped**: any employee reaches it, and it only returns their own released slips + OTP. |
| **Cash Expenses** | view+add = own book; edit = management; edit/delete routes mapped to `add`, ownership checked in-route |
| **Cash Pool** | mapped to `hr/cash_pool`, which is **not** in the catalogue → nobody can be granted it; admins only |
| **Ops Verification** | since 16 Dec 2026, only admins and people with the Ops Verification grant can verify a registration or request documents (Ops-department staff have the queue grant automatically) |
| **goocampus.in Admin** | only Registered Doctors, Events, Management/NRI Inquiries, Doctor Feedback, Pathway Support Requests are grantable; the rest stays admin-only in-view |
| **Partners** | own top-level group (since 22 Jul 2026); partner routes check `is_admin or has_section_permission(...)`, never a raw `is_admin` |
| **Finance** | only `finance/registrations` is known to be mapped; budget/salaries are effectively admin-only (to verify) |
| **KRA, WhatsApp** | catalogue groups exist but their routes are not mapped / the WhatsApp catalogue subs don't match the real pages (Jul 2026 audit; to verify) — ticking them has no effect |
| **Dashboard** | `dashboard` is mapped to `dashboard/personal`. A new employee with **no grants** sees a "No sections assigned yet" page instead of a redirect loop — grant at least Dashboard → Personal |

## 5. Navigation

- `base.html` = top navbar. `section_sidebar_base.html` = two-panel section layout; each section has a
  `*_sidebar_base.html` (hr / sales / finance / ops / kra / company / colleges / partners / wa / clients)
  filling `{% block sidebar_nav %}`.
- **Nav has separate admin and non-admin branches**: add a menu item to **BOTH**. Non-admin items are
  gated with `{% if can_access(...) %}`. Debug by logging in as a non-admin (it is not a cache issue).
- Context: `inject_manager_status` context processor (manager flags, `has_partners_access`,
  `current_user_name`; skipped for client/partner sessions).

## 6. Adding or changing a section — the checklist

```mermaid
flowchart LR
    A[New page / route] --> B["1. Catalogue: sub-section in ACCESS_SECTION_CATALOG"]
    B --> C["2. ACCESS_ROUTE_MAP: every endpoint<br/>(list=view, create=add, change/approve=edit)"]
    C --> D["3. Sidebar: BOTH admin and non-admin branches,<br/>non-admin gated by can_access"]
    D --> E["4. Dashboard card / top nav (has_*_access) if any"]
    E --> F["5. In-route: has_section_permission(...),<br/>NEVER a bare is_admin check for grantable pages"]
    F --> G["6. Test logged in as a NON-admin with and without the grant"]
```

## 7. Gotchas (critical)

- **Admins bypass ALL checks.** A missing grant is invisible to the founder (an admin) but breaks for a
  normal staff member. **Always test permission changes as a non-admin.**
- **Unmapped endpoints are silently allowed** (only their decorator applies). A new sensitive route
  without an `ACCESS_ROUTE_MAP` entry is open to any logged-in employee (or any employee with any grant,
  for `@admin_required`). Add the map entry, or check in-route.
- Don't add raw `if not user['is_admin']` rejections to pages meant to be grantable: that blocks granted
  staff (this happened on the partner pages in Jul 2026).
- By-person save is authoritative (unticked = removed). The by-section bulk tool only touches the
  sub-sections you tick, in the mode you choose.
- The founder's portal login is the **"Admin"** account (`employees` id 1, emp_code `admin`, kept off
  payroll). The company email sender address is **not** a portal login.

## 8. Changes since July 2026

- **2026-07-13** Every "+ Add Record" button is permission-aware (`can_use_route`).
- **2026-07-21** By-section view shows each member's exact sub-section access; no auto-tick. Partner routes wired into the map (team access to Partners).
- **2026-07-22** Partners promoted to its own top-level group (grants migrated); partner routes honour grants instead of hard admin checks.
- **2026-08-07** Fixed an Access Master redirect loop for users with no dashboard grant ("No sections assigned yet" page).
- **2026-08-09** `finance/registrations` grantable (read-only Client Registrations).
- **2026-08-19** `login_required` / `admin_required` refuse client/partner sessions and enforce `is_active` on every request.
- **2026-09-08** HR → Cash Expenses sub-section; Cash Pool admin-only via an ungrantable sub-section.
- **2026-09-28** goocampus.in Admin group: Registered Doctors + Events grantable; GooCampus.in top-nav for granted staff.
- **2026-10-20** goocampus.in Management / NRI Inquiries grantable (later Doctor Feedback, Pathway Support Requests).
- **2026-11-12** HR → Payroll & Payslips sub-section (edit = payroll manager).
- **2026-12-16** Ops verification restricted to admins + the Ops Verification grant.
