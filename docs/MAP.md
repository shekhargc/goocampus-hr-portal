# Project Map — "where does X live"

Use this to jump straight to the code for any area **without scanning `app.py`**. Format:
**what → route prefix · file(s) · main tables · deep-dive doc**.

---

## By section

| Area | Route prefix | Code | Main tables | Doc |
|---|---|---|---|---|
| Login / auth / roles | `/login` `/client/login` `/partner-login` | `core/auth.py`, app.py L505+ | employees, client_accounts, partners | [access-permissions](sections/access-permissions.md) |
| **Access Master** (permissions) | `/admin/access-master` | app.py L31914 (catalog), L34901 (route map), L35326–35549 (checks) | user_section_permissions | [access-permissions](sections/access-permissions.md) |
| Dashboard | `/dashboard` | app.py L3576 | employees, leave_records | — |
| **Sales** — dashboard/leads/closures | `/sales` `/sales/leads` `/sales/closures` | app.py L26200–27600 | sales_leads, sales_closures, sales_lead_stages, sales_team, sales_targets | [sales](sections/sales.md) |
| Sales — closure form (→ invite) | `sales_leads_add` | app.py ~L26580, `sales_lead_form.html` | sales_closures, client_invitations | [sales](sections/sales.md) |
| Sales — revenue report | `/sales/revenue-report` | app.py (`sales_revenue_report`) | plab_clients, plan_packages | [sales](sections/sales.md) |
| Verification queues | `/verifications/sales` `/verifications/ops` | `routes/verification_queues.py` | client_registrations, internal_transfers | [operations](sections/operations.md) |
| **Operations** — dashboard | `/operations` | app.py L16628 | plab_clients | [operations](sections/operations.md) |
| Ops — PLAB (legacy) | `/operations/plab*` | app.py L19560–19672, `ops_plab_dashboard.html` | plab_clients, ops_* | [operations](sections/operations.md) |
| Ops — other pathways | `/operations/{australia,consulting,uae,portfolio,training}/*` | `routes/operations/{pathway}.py` + `{au,cs,uae,pf,tr}_*.py` | plab_clients, ops_* | [operations](sections/operations.md) |
| Ops — Call Notes report | `/operations/{pathway}/call-notes/report` | `routes/operations/call_notes_report.py` | ops_call_notes | [operations](sections/operations.md) |
| Ops — Receipts (all pathways) | `/operations/receipts` | app.py (`ops_receipts*`), `ops_receipts.py` (number/PDF/words), `ops_receipts.html` | ops_receipts, ops_receipt_log | [operations](sections/operations.md) |
| Module wiring | — | `routes/operations/__init__.py` (`register_operations_modules`) | — | [architecture](ARCHITECTURE.md) |
| **HR** — leave | `/apply-leave` `/approve` `/admin/monthly-report` | app.py L186–430 (calc), L4135–7400 | leave_records, holidays, employees | [hr](sections/hr-leave-attendance.md) |
| HR — attendance | `/admin/upload-attendance` `/time-log` | app.py L30317+ | attendance_logs | [hr](sections/hr-leave-attendance.md) |
| HR — WFH / travel | `/wfh/*` `/official-travel/*` | app.py L8743+, L9009+ | wfh_requests, official_travel_requests | [hr](sections/hr-leave-attendance.md) |
| HR — employees | `/admin/manage-employees` `/admin/employee/<id>` (view/edit/docs) | app.py L5685–6220 | employees, employee_experience, employee_documents | [hr](sections/hr-leave-attendance.md) |
| **Employee onboarding** | `/admin/onboarding*` `/onboarding/<token>` `/profile` | app.py (`_ensure_employee_onboarding`, `onboarding_public`, `_send_onboarding_invite_email`, `_missing_required_docs`), `onboarding_form.html`, `admin_onboarding*.html` | employee_onboarding, employee_onboarding_experience/documents, employee_experience, employee_documents | [employee-onboarding](sections/employee-onboarding.md) |
| Employee photos (R2) | `/static/photos/<file>` `/profile/upload-photo` `/admin/employee/<id>/upload-photo` | app.py (`serve_employee_photo`, `_save_employee_photo_bytes`) | (R2 `employee_photos/`) | [employee-onboarding](sections/employee-onboarding.md) |
| Sales — lead reg status | `/sales/leads` `/admin/diag/lead-status` | app.py (`_lead_reg_status_map`, `REG_STATUS_META`) | sales_leads, client_invitations, client_registrations | [sales](sections/sales.md) |
| **Payroll & Payslips** | `/hr/payroll*` `/my-payslips*` | `routes/hr_payroll.py`, `routes/hr_payroll_import.py`, `hr_payroll*.html`, `payslip_view.html`, `my_payslips.html` | payroll_rules, employee_salary, payroll_runs, payslips, payslip_otp, payslip_access_log | [hr](sections/hr-leave-attendance.md) |
| **KRA** | `/kra/*` | app.py L11218–11923 | kra_templates, kra_assignments, kra_monthly_ratings | [hr](sections/hr-leave-attendance.md) |
| **Finance** — budget | `/finance/budget*` | app.py L12276–13800 | budget_entries, budget_categories | [finance](sections/finance.md) |
| Finance — salaries/subscriptions | `/finance/salaries` `/finance/subscriptions` | app.py L13878–14300 | salary_items, subscription_items | [finance](sections/finance.md) |
| Products / Projects | `/products` `/projects` | app.py L9382–9870 | products_services, projects, revenue_streams | [finance](sections/finance.md) / [packages](sections/packages-products.md) |
| **Packages / Plans** | `/admin/packages` | app.py L1340–1560, L28980+ | plan_packages, package_services, service_catalogue | [packages](sections/packages-products.md) |
| **Client portal** | `/client/*` `/register/<token>` | app.py L975–1970, `client_form.html`, `client_dashboard.html` | client_accounts, client_registrations, client_academics, client_documents | [client-portal](sections/client-portal-registration.md) |
| Client form config | `/admin/client-form-config` | app.py L2113+ | client_form_configs | [client-portal](sections/client-portal-registration.md) |
| **Feedback** | `/admin/feedback*` `/feedback/<token>` | `routes/feedback.py`, `routes/feedback_seed.py` | feedback_forms/questions/invites/responses/answers | [feedback](sections/feedback.md) |
| Infobip DLR webhook | `/webhooks/infobip/dlr` | `routes/feedback.py` | feedback_invites | [feedback](sections/feedback.md) |
| **WhatsApp** section | `/whatsapp/*` | app.py | wa_campaigns, wa_contacts, wa_templates, wa_messages | [feedback](sections/feedback.md) (WA infra) |
| **Partners** | `/partner/*` `/partners/*` | app.py L700–929, L27700–29000 | partners, partner_leads, partner_b2b_leads | [partners-college](sections/partners-college.md) |
| **College** module | `/colleges` `/medical-predictor` `/neet-pg-2025` | `college/` folder | colleges, mbbs_cutoffs, neetpg_* | [partners-college](sections/partners-college.md) |
| Country landing pages | `/germany-pathway` `/russia` `/georgia` `/vietnam` `/uzbekistan` `/jss-mauritius` | app.py | germany_pathway_leads, *_leads | [partners-college](sections/partners-college.md) |
| **Clients admin hub** | `/admin/clients*` `/admin/payments-hub` `/admin/refunds` `/admin/internal-transfers` | app.py | client_registrations, ops_payments, refunds, internal_transfers | [client-portal](sections/client-portal-registration.md) |
| **Company** — holidays/locations/announcements/email templates | `/company/*` `/admin/holidays` | app.py | holidays, states, cities, email_templates, announcements | [hr](sections/hr-leave-attendance.md) |
| Reports (Excel exports) | `/reports/*` | app.py | (various) | — |
| Lookups (dropdowns) | `/admin/...lookups` | `core/lookups.py`, app.py | lookup_options | — |
| **goocampus.in** admin (plans/coupons/doctors) | `/admin/pg/*` | `pg_admin/` module | pg_plans, pg_plan_features, pg_coupons, pg_users, pg_usage_items | [goocampus-in](sections/goocampus-in.md) |
| goocampus.in service APIs | `/api/pg/*` | `pg_admin/routes/api.py` | pg_users, pg_plans, pg_subscriptions | [goocampus-in](sections/goocampus-in.md) |
| goocampus.in — profile sync | `/api/pg/profile` (GET/POST) | `pg_admin/routes/api.py` (`PG_PROFILE_BLUEPRINT`, `api_pg_profile`) | pg_users | [goocampus-in](sections/goocampus-in.md) |
| goocampus.in — Razorpay checkout | `/api/pg/checkout/create-order` `/api/pg/checkout/verify` | `pg_admin/routes/api.py` (`_razorpay_creds`, `_ensure_pg_orders`) | pg_orders, pg_subscriptions, pg_coupons | [goocampus-in](sections/goocampus-in.md) |
| goocampus.in — Paid 1-on-1 Counselling Session (₹4,999 incl. GST, free doctors) | `/api/pg/session/offer` `/api/pg/session/create-order` `/api/pg/session/verify` `/api/pg/my/session-bookings` · Desk `/api/pg/desk/session-bookings[/<id>]` · admin `/admin/pg/users/paid-sessions` (Registered Doctors → 💳 Paid Sessions tab) | `pg_admin/routes/session_api.py`; upgrade credit in `api.py` checkout | pg_session_bookings, pg_session_booking_log, pg_orders.session_credit/session_booking_id | [paid-sessions](sections/paid-sessions.md) |
| goocampus.in — sign-up WhatsApp messages (welcome after name+state; profile reminder 1h/24h for free doctors) | admin `/admin/pg/users/whatsapp` (Registered Doctors → 💬 WhatsApp: ON/OFF, test send, log) | `pg_admin/wa_nudges.py` (10-min sweep, live only, OFF by default; only sign-ups after switch-on) | pg_wa_nudge_log, pg_kv (wa_nudges, wa_nudges_since) | [goocampus-in](sections/goocampus-in.md) |
| goocampus.in — PGCP packages + instalments | `/admin/pg/pgcp/<id>/payments` `/admin/pg/payments` (+`/export`) | `pg_admin/data/pgcp_package.py` (math, summary, legacy rule), `pg_admin/routes/pgcp_admin.py`, `pgcp_payments.html`, `pg_payments.html` | pg_pgcp_invitations (package cols), pg_pgcp_payments, pg_pgcp_payment_log, pg_orders | [goocampus-in](sections/goocampus-in.md) |
| **Mock Tests** — question import + review, question bank, papers, exam pattern, exam engine APIs (NEET PG) | `/admin/pg/mocks/*` `/api/pg/mocks/*` | `exam_engine/` (`importer/` readers + checks, `store.py`, `admin.py`, `papers.py`, `admin_papers.py`, `attempts.py`, `doctor_api.py`, `access.py`, `results.py`, `neet_curve.py`, `packages.py`, `store_api.py`, `admin_packages.py`, `admin_dashboard.py`, `tables.py`) | ex_import_batches, ex_questions, ex_question_images, ex_question_versions, ex_subjects, ex_subject_aliases, ex_exam_patterns, ex_tenants, ex_papers, ex_paper_items, ex_attempts, ex_attempt_answers, ex_attempt_events, ex_packages, ex_orders, ex_package_purchases | [mock-tests](sections/mock-tests.md) |
| **International Pathways** — country planners, pathway costs, guides (secure reader), support requests, error reports, FMG university list, conferences | `/admin/pg/ebooks` `/admin/pg/pathway-*` `/admin/pg/conferences` `/api/pg/pathway*` `/api/pg/ebooks*` `/api/pg/foreign-colleges` `/api/pg/career/*` | `pg_admin/ebooks.py`, `pg_admin/pathway_planner.py`, `pg_admin/pathway_extras.py`, `pg_admin/pathway_support.py`, `pg_admin/career_vault.py`, `tools/ebooks/prepare.py` | pg_ebook_*, pg_pathway_*, pg_foreign_colleges, pg_portfolio, pg_conferences | [international-pathways](sections/international-pathways.md) |
| Storage (R2) | — | `core/storage.py` | (files) | [deploy](DEPLOY.md) |
| Email | — | `email_utils.py` | email_templates | [feedback](sections/feedback.md) |
| Reg-number generator | — | `core/registration.py` | plab_clients, client_registrations | [operations](sections/operations.md) |

## Quick facts

- **App entry:** `app.py` (routes + all table DDL). Extracted modules: `routes/` (feedback,
  operations, verification), `college/`.
- **Templates:** `templates/*.html` (~404). Client-facing: `client_*`, `feedback_public`. Ops:
  `ops_*`. Section sidebars: `*_sidebar_base.html`.
- **Helpers:** `core/{auth,users,helpers,lookups,registration,storage}.py`, `db.py`, `email_utils.py`.
- **Deploy:** [DEPLOY.md](DEPLOY.md) — Render hooks, domains, env vars.

> **When an instruction comes in:** find the area here → open only those files. Most "add/change a
> field/section" tasks touch: a route in app.py or a `routes/` module, a template, a table
> `ensure_*`/`ALTER`, and (for gated sections) `ACCESS_ROUTE_MAP` + the sidebar.

## Docs added / refreshed 17 Dec 2026 (handover)

> app.py has grown to ~56.6k lines, so the `app.py Lnnn` line numbers above are approximate: search for the
> function name instead. Start with [HANDOVER.md](HANDOVER.md).

| Area | Route prefix | Code | Main tables | Doc |
|---|---|---|---|---|
| Instalments, approvals, Not receivable | `/sales/payment-followup` `/operations/payment-approvals` `/operations/payment-followup` `/payments/instalment/<reg>/<n>/reopen` | app.py `sales_payment_*`, `ops_payment_*`; `routes/instalment_closures.py` | client_registrations inst*, installment_approvals, installment_closures, ops_payments | [payments-refunds](sections/payments-refunds.md) |
| Refunds + internal transfers | `/admin/refund-requests*` `/admin/refunds` `/admin/internal-transfers*` `/internal-transfers/*` | app.py `admin_refund_*`, `_execute_internal_transfer`; `routes/internal_transfers_completion.py` | refund_requests(+items), refunds, internal_transfers(+items) | [payments-refunds](sections/payments-refunds.md) |
| Payments hub + Receipts | `/admin/payments` `/operations/receipts*` | app.py | ops_payments, receipts | [payments-refunds](sections/payments-refunds.md) |
| Client dashboard, app (PWA), push, chat | `/client/dashboard` `/client/chat/*` `/client/push/*` `/client/sw.js` `/operations/chat*` `/admin/client-access` | app.py `client_dashboard`, `send_client_push`, `client_chat_*` | client_chat_messages, client_push_subscriptions, push_config, client_dashboard_pathways | [client-dashboard](sections/client-dashboard.md) |
| Welcome call | `/client/welcome-call*` `/admin/client/<id>/welcome-call/*` | app.py `_notify_welcome_call_confirmed`, `_welcome_call_ics` | client_registrations wc_* | [client-dashboard](sections/client-dashboard.md) |
| Resume / CV | `/operations/client/<id>/resume/*` `/operations/resumes` `/client/resume/*` | app.py `build_client_resume_ctx`, `ops_resumes_hub` | client_resumes | [client-dashboard](sections/client-dashboard.md) |
| Services Summary / UK expenses / UK contracts | `/operations/*/services-summary` `/operations/plab/{expenses,service-prices,contracts}` | australia.py, app.py `_pathway_services_summary_data`, `uk_expenses.py`, `uk_contracts.py` | ops_service_meta, ops_service_prices, ops_price_uploads | [operations](sections/operations.md) |
| Payroll & Payslips | `/hr/payroll*` `/my-payslips` | `routes/hr_payroll.py`, `routes/hr_payroll_import.py` | payroll tables | [payroll](sections/payroll.md) |
| Cash Expenses | `/hr/cash-expenses*` `/hr/cash-pool*` | app.py | cash_expenses, cash_draws, cash_expense_audit | [cash-expenses](sections/cash-expenses.md) |
| Logins / OTP (all user types) | `/login` `/login/send-otp` `/client/login/send-otp` `/partner/login/send-otp` `/api/pg/otp/*` | `core/otp_store.py`, `sms_utils.py` | login_otp_codes, pg_otps, pg_team_sessions | [logins-and-sessions](sections/logins-and-sessions.md) |
| System Health, Bandwidth, diagnostics | `/admin/health` `/admin/bandwidth` `/admin/diag/*` `/healthz` | `routes/health.py`, `routes/bandwidth.py` | bandwidth_daily | [platform-operations](sections/platform-operations.md) |
| Finance — Client Registrations | `/finance` `/finance/registrations*` | `routes/operations/finance_registrations.py` | client_registrations | [finance](sections/finance.md) |
| goocampus.in — whole platform (NEET PG data, news, desk, events, mentors, Mac routines, website) | `/admin/pg/*` `/api/pg/*` | `pg_admin/`, `exam_engine/`, `tools/` | pg_* | [goocampus-in/](goocampus-in/README.md) |
