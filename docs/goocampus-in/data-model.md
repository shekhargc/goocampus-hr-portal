# Data model — the `pg_*` tables

← [Index](README.md)

All tables live in the portal's **Postgres** database, which **staging and live share**. Tables create and migrate
themselves through `ensure_*` functions, mostly called once at boot from `register_pg_admin`. **Never put DDL on a
per-request path**: an `ALTER TABLE` on every results request caused the 2026-11-17 outage. "Defined in" = the
file holding the `CREATE TABLE`.

> Keys between tables are mostly **soft**, joined by id or by normalised name / last-10 mobile, not by foreign
> keys. Example: cut-offs reach a college through `pg_college_alias` names, not a FK.

## Doctors & accounts

| Table | One line | Defined in |
|---|---|---|
| `pg_users` | the doctor (or team member) record: mobile (identity, last-10 matching), name, email, state, NEET year/rank/score, home_state_rank, rank-confirm/prompt stamps, speciality prefs/interest, is_team_member, desk_access, session_token, pop-up/feedback stamps | `data/tables.py` (+ ALTERs in several modules) |
| `pg_otps` | one-time login codes (5-min) | `data/tables.py` |
| `pg_team_sessions` | extra login tokens so team members can use several devices | `data/tables.py`, `routes/api.py` |
| `pg_doctor_states` | a doctor's counselling states: one locked `home`, plus `other` states by plan | `data/choice_tables.py` |
| `pg_profile_edit_log` | every profile change (field, old, new, by whom, source) | `allotments.py`, `routes/desk_api.py` |
| `pg_login_log` | each OTP sign-in (since 2026-10-27) | `data/analytics_tables.py` |
| `pg_user_events` | dashboard usage events from the website (`/api/pg/track`), incl. `logout` | `data/analytics_tables.py` |
| `pg_email_log` | tracked emails (open pixel / click) | `email_tracking.py` |
| `pg_followups` | shared follow-up thread per person (mobile10/email): status, note, next date+time, visit, convert plan | `followups.py` |
| `pg_feedback` | one feedback per doctor: rating, liked tags, improve text, status, team notes, review invite | `routes/feedback.py` |
| `pg_mgmt_inquiries` | Management/NRI/deemed call-back requests (budget, rank, state, specialities) | `routes/mgmt_inquiries.py` |
| `pg_kv` | small key/value settings and switches (WhatsApp switches/audiences, reminders, scorecard gate…) | several modules |

## Plans, payments & entitlements

| Table | One line | Defined in |
|---|---|---|
| `pg_plans` | plans: code, kind (free/counselling/paid), price, gst_percent, badges | `data/plans_tables.py` |
| `pg_features` | the feature catalogue (`dash_*` dashboard gates, `pgcp_*` services) | `data/plans_tables.py` |
| `pg_plan_features` | plan × feature matrix (on/off/number + note) | `data/plans_tables.py` |
| `pg_subscriptions` | a doctor's plan: status, expiry, price_paid, coupon, payment ref, source | `data/plans_tables.py` |
| `pg_usage_items` | quota usage, bucketed by period_key | `data/plans_tables.py` |
| `pg_coupons` / `pg_coupon_plans` / `pg_coupon_redemptions` | coupon rules, plans a coupon applies to, redemption ledger | `data/plans_tables.py` |
| `pg_orders` | Razorpay orders for online plan purchases (amount, GST, status, payment id) | `routes/api.py` |
| `pg_pgcp_invitations` | team invites (paying / internal) + negotiated package columns | `data/pgcp_tables.py` |
| `pg_pgcp_onboarding` | the 4-step onboarding form answers (JSON parts) | `data/pgcp_tables.py` |
| `pg_pgcp_payments` / `pg_pgcp_payment_log` | instalments recorded per invite / append-only audit log | `data/pgcp_package.py` |
| `pg_pgcp_balance_orders` | Razorpay orders for paying an invite's balance online | `routes/my_payments.py` |
| `pg_session_bookings` / `pg_session_booking_log` | paid ₹4,999 counselling sessions (see paid-sessions doc) | `routes/session_api.py` |

## Colleges & 2025 cut-offs

| Table | One line | Defined in |
|---|---|---|
| `pg_college_master` | **the** college list, one row per college; kind medical / dnb / merged (hidden) | `data/college_master_tables.py` |
| `pg_college_course` | course catalogue per college (category mbbs/mdms/super/diploma/dnb) | `data/college_master_tables.py` |
| `pg_college_alias` | every name → master id (canonical / cutoff / former / variant) | `data/college_master_tables.py` |
| `pg_college_import_log` | background import status | `data/college_master_tables.py` |
| `pg_college_merge_log` / `pg_college_pair_decision` | merges (with snapshot for undo) / "same or different" decisions | `routes/college_merge.py` |
| `pg_college_favorites` | doctor's starred colleges (by master id) | `data/college_master_tables.py` |
| `pg_colleges` / `pg_favorites` | the older college table and favourites (pre-master; still referenced by `pg_cutoffs.college_id`) | `data/tables.py` |
| `pg_cutoffs` | **2025 closing ranks** per college × course × quota × category × round, stipend/bond/penalty, 2025 fee, `*_ai` AIR columns + rank_basis | `data/tables.py` |
| `pg_course_branch` / `pg_course_branch_log` | admin overrides of clinical / para / pre-clinical + log | `data/specialty_groups.py` |
| `pg_course_rename_log` | course-name maintenance renames | `routes/api_news_ingest.py` |
| `pg_name_memory` | raw spelling → standard college/course name, how matched, who confirmed | `data/results_tables.py` |
| `pg_college_tiers` | team tier overrides per ranking list (`list_key`) | `routes/recommended.py` |

## 2026 counselling data

| Table | One line | Defined in |
|---|---|---|
| `pg_seat_matrix` | one line per official seat-matrix row (verbatim) + bridge to 2025 cut-off (`cutoff_*`, `cr_*`, `has_cutoff`, `new_in_round`) | `data/seat_matrix_tables.py` |
| `pg_seat_matrix_source` | one row per body (authority list): PDF, totals, label, sort, `superseded` (0 live / 1 hidden / 2 later-round list), round_no, list_type, public_note, previous-version stats | `data/seat_matrix_tables.py` |
| `pg_results` | one row per allotted seat: authority, round, rank, rank_ai, quota, category, institute (std) + raw, course, section (mdms/diploma/dnb), round_status + prev seat. **No names** | `data/results_tables.py` |
| `pg_results_source` | one row per authority × year × round: status, revised, PDF, counts, notice | `data/results_tables.py` |
| `pg_allotment_marks` | doctor/team marks on a matched allotment (confirmed / not_me) | `allotments.py` |
| `pg_neet_result` | NBEMS master result (roll, AIR, score) for 2025 + 2026. No names | `routes/neet_result_api.py` |
| `pg_state_merit` / `pg_state_merit_source` | state merit lists → roll, AIR, state rank, category, quota (the rank bridge) | `routes/neet_result_api.py` |
| `pg_fees` | 2026-27 fee store per authority × college × course × quota × category (status incl. `upto`, source note) | `data/fees.py` |

## News, documents & calendar

| Table | One line | Defined in |
|---|---|---|
| `pg_news_inbox` | every notice found by the fetcher: status, AI draft JSON, PDF (or R2 key / doc pointer), dates, redraft flags | `news_scraper.py` |
| `pg_news_scrape_runs` | fetch run log / heartbeat | `news_scraper.py` |
| `pg_news` | published news: scope/state, heading, summary, body, key dates, schedule, source link, PDF or linked doc, email audience, digest status, soft delete | `data/news_tables.py` |
| `pg_news_follows` | extra states a doctor follows for news | `data/news_tables.py` |
| `pg_news_edit_log` | text edits made through `/api/pg/news/edit` | `routes/api_news_ingest.py` |
| `pg_news_digest_batches` | combined-email sends | `news_digest.py` |
| `pg_authority_docs` | authority documents: category, file (BYTEA or R2), typed list, main brochure label, archive_only, season, backup key, sha256, posted-news link | `data/authority_docs_tables.py` |
| `pg_archive_jobs` | background ZIP builds of the archive | `routes/archive_admin.py` |
| `pg_counselling_events` | calendar: authority × round × step, dates/times, label, note, revised history, hold flags, source notice | `data/calendar.py` |
| `pg_counselling_event_log` | every calendar date change | `data/calendar.py` |
| `pg_deadline_reminder_log` | de-dupe for reminder emails | `deadline_reminders.py` |
| `pg_announcement_sends` | one-off announcement emails (prevents repeats) | `announce_email.py` |
| `pg_rankings_email_log` / `pg_college_list_email_log` / `pg_choice_email_log` | email logs for rankings PDFs / recommended lists / choice lists | `routes/rankings.py`, `team_college_lists.py`, `desk_api.py` |

## Choice lists, Desk & team lists

| Table | One line | Defined in |
|---|---|---|
| `pg_choice_sets` | a choice list (owner client/team, scope, round, kind, ack + email stamps) | `data/choice_tables.py` |
| `pg_choice_items` | ordered options with a snapshot of closing rank/fee + master id, added_by | `data/choice_tables.py` |
| `pg_choice_edit_log` | every add/move/remove by doctor or team | `data/choice_log.py` |
| `pg_team_college_lists` / `_items` / `_meta` | Desk-only "GooCampus Recommended Colleges" lists + auto-generation markers | `routes/team_college_lists.py` |

## Events, mentors, WhatsApp

| Table | One line | Defined in |
|---|---|---|
| `pg_events` | events (slug, dates, venue, is_active, reg_closed) | `data/events_tables.py` |
| `pg_event_registrations` | seat reservations + ticket code, attendance, mode, contact status | `data/events_tables.py` |
| `pg_event_reg_updates` | append-only notes per registration | `data/events_tables.py` |
| `pg_mentors` | mentor directory (specialist / peer), published + active flags, photo, currency | `data/tables.py` |
| `pg_bookings` | mentor session requests (status, schedule, link, currency) | `data/tables.py` |
| `pg_wa_nudge_log` | every automatic/campaign WhatsApp per doctor+kind (UNIQUE), message id, delivery status | `wa_nudges.py` |
| `pg_wa_campaigns` | group sends (filters, counts, progress) | `wa_campaigns.py` |
| `pg_wa_optout` | mobiles that replied STOP | `wa_nudges.py` |
| `pg_wa_news_done` / `pg_wa_news_hold` | news already WhatsApped / held for the evening run | `wa_nudges.py` |

## International pathways (documented elsewhere)

`pg_ebook_*`, `pg_pathway_*`, `pg_foreign_colleges`, `pg_portfolio`, `pg_portfolio_groups`, `pg_career_plan`,
`pg_doctor_documents`, `pg_conferences`, `pg_conference_saves` → see
[international-pathways](../sections/international-pathways.md). Mock-test tables (`ex_*`) → [mock-tests](../sections/mock-tests.md).

## Outside `pg_*` but used here

- `sales_leads`: website enquiries that are not Management/NRI (`app.py api_pg_lead`).
- `neetpg_pdfs`: the NEET-PG PDF library (`/api/pg/neetpg-pdfs`, managed by the `college/` module).
- `bandwidth_daily`: the bandwidth meter.
- `wa_templates`: the WhatsApp template register.
- `employees`: team ↔ staff link.
- `plab_clients`: PGCP client search.
