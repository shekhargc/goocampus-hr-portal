# Counselling Desk, choice lists, events, mentors & Management/NRI inquiries

← [Index](README.md)

---

## 1. Choice lists (choice sets) — doctor side

**What & why.** A doctor's ordered list of college × course × quota × category options for a counselling round.
Each option carries the 2025 closing rank and a chance chip (strong/high/good/border/reach/new).

- **Who:**
  - **Paid and internal doctors:** auto-build for all rounds, plus team support.
  - **Free doctors:** ONE self-built home-state list, with no auto-build. The team can only view it.
- **Website APIs (`pg_admin/routes/api_choice.py`, X-PG-Key + Bearer):**
  - `GET /api/pg/choice-entitlement`.
  - `GET/POST/DELETE /api/pg/my-states`: home state is locked; extra states depend on the plan.
  - `GET/POST /api/pg/choice-sets`, `GET/DELETE /api/pg/choice-sets/<id>`.
  - `POST …/items`, `POST …/reorder`, `DELETE /api/pg/choice-items/<id>`.
  - `POST /api/pg/choice-sets/<id>/acknowledge`: the "I've read this" for team lists.
  - `GET /api/pg/choice-sets/<id>/new-seats`.
- **Rules:**
  - The team's lists are **separate** (`pg_choice_sets.owner='team'`). A doctor can edit a team list but not
    delete it.
  - Every change by either side is logged in `pg_choice_edit_log`.
  - A disclaimer ("suggestion only — final decision is yours") shows on the dashboard, PDF and email.
  - **Fees are overlaid live at read time** (`live_fees`); saved items are not rewritten.
- **Tables:** `pg_choice_sets`, `pg_choice_items` (a snapshot of institute/course/quota/category/closing rank/fee +
  master id, `added_by`), `pg_doctor_states`, `pg_choice_edit_log`, `pg_choice_email_log`.

## 2. Counselling Desk (team works from the website)

**What & why.** The counselling team member builds lists for Internal and Paid doctors **from their own
goocampus.in team login**. Dashboard, doctors and choice entry are all in one place.

```mermaid
flowchart TD
    A["Admin: Registered Doctors → team member → Give Counselling Desk<br/>/admin/pg/users/&lt;id&gt;/set-desk"] --> B["Team member signs in on goocampus.in<br/>(is_team_member=1 AND desk_access=1)"]
    B --> C["/api/pg/desk/doctors<br/>Internal + Paid only (free/team = out of scope)"]
    C --> D["Doctor workspace:<br/>profile edit · states · allotments · paid sessions"]
    D --> E["Build list: /desk/doctors/&lt;id&gt;/choice-sets<br/>or Recommended (/desk/doctors/&lt;id&gt;/recommended)"]
    E --> F["Search / add / move / reorder / remove"]
    F --> G["PDF (choice_pdf.py) + email to doctor<br/>(/desk/choice-sets/&lt;id&gt;/pdf, /email)"]
    G --> H["Doctor sees team list, can tweak, acknowledges"]
```

- **Code:** `pg_admin/routes/desk_api.py` (reuses the `choice_admin` views through `g.desk_actor`),
  `pg_admin/choice_pdf.py` (fpdf2), `pg_admin/routes/recommended.py`, `pg_admin/routes/team_college_lists.py`.
- **APIs:** all are under `/api/pg/desk/*`. See `pg_admin/__init__.py` lines ~494–547 for the full list:
  - `me`, `doctors`, `doctors/<id>[/profile|/states|/choice-sets|/allotments]`;
  - `choice-sets/<id>[/search|/add|/reorder|/pdf|/email|/history|/new-seats]`;
  - `tiers`, `college-lists`, `rankings/email`, `specialities`, `facets`, `session-bookings`.
- **Desk profile edit** (`/api/pg/desk/doctors/<id>/profile`): rank, score, year, home state, college, city, email,
  target and speciality priorities. A blank value never wipes a field, the **mobile is never editable**, and
  changes are logged in `pg_profile_edit_log`.
- **Internal doctors = Premium access.** Never treat them like Free.
- **Self-test:** `GET /api/pg/desk/selftest` (X-News-Key; `?only=team` or `?only=pgcp` for light modes).
- **Admin-side equivalent:** the choice panel on `/admin/pg/users/<id>`, with Round 1/2/3 tabs, add/move/delete and
  history (`pg_admin/routes/choice_admin.py`, `/admin/pg/choice-sets/<id>/*`, `/admin/pg/choice-items/<id>/*`).

## 3. Recommended lists & "GooCampus Recommended Colleges"

| Feature | Who sees it | What |
|---|---|---|
| **GooCampus Recommended (MCC)** | doctor (as a team list) | Round-1 full list for AIQ Open / Deemed Paid Open: every 2026 seat in the doctor's specialities, ordered by last year's R1 closing rank, new seats last (`recommended.py`, list_kind `rec_matrix:<combo>`) |
| **College Rankings 2026** | Internal + Paid doctors | data-driven tiers per authority ([counselling-data §9](counselling-data.md#9-college-rankings-2026-data-driven-tiers)) |
| **GooCampus Recommended Colleges** | **Desk only, never doctors** | the counselling team's own judgement order + grade + remark, per state / seat type. The PDF is WhatsApped by hand or emailed (`team_college_lists.py`). The counsellor is never named. |

- **Tables:** `pg_college_tiers`, `pg_team_college_lists`, `pg_team_college_list_items`,
  `pg_team_college_lists_meta` (one-time auto-generation markers), `pg_college_list_email_log`,
  `pg_rankings_email_log`.
- **Gotcha:** per-doctor recommended lists built earlier do **not** pick up newly added colleges until they are
  regenerated.

## 4. Events (seat-reservation sign-ups)

**What & why.** In-person counselling sessions with a "Reserve your seat" form and printable ticket. These are
kept **separate from the Sales CRM**: no `sales_leads` rows.

```mermaid
flowchart LR
    A["Admin creates event<br/>/admin/pg/events/create"] --> B["Website lists it<br/>GET /api/pg/events, /events/&lt;slug&gt;"]
    B --> C["Doctor reserves<br/>POST /api/pg/events/&lt;slug&gt;/register"]
    C --> D["Ticket GCE-000NN<br/>GET /api/pg/events/ticket/&lt;code&gt;"]
    C --> E["Team manages attendees<br/>(drawer: attendance, mode, contact status, notes history)"]
    E --> F["Excel export /admin/pg/events/&lt;id&gt;/export"]
```

- **Code:** `pg_admin/routes/events_admin.py`, `pg_admin/routes/api_events.py`, `pg_admin/data/events_tables.py`.
- **Tables:** `pg_events`, `pg_event_registrations` (one per event + last-10 mobile), `pg_event_reg_updates`
  (append-only notes).
- **Switches — important:**
  - **Off (`is_active=0`)** hides the event entirely, including its recap page.
  - **Registration closed (`reg_closed=1`)** stops new sign-ups but keeps the recap and ticket reprint.
  - To close a past event: **On + Reg closed**.
- **Access:** admin, or staff granted `goocampus_in → events` in Access Master.
- **UX rule:** view-only table + slide-in drawer with an explicit Save that closes it. No inline grid editing.

## 5. Mentor directory & session requests

- **Mentors** (`/admin/pg/mentors`, admin-only, `pg_admin/routes/mentors_admin.py`):
  - About 209 mentors from the founder's Excel (upload `.xlsx`, `pg_admin/data/mentors_xlsx_import.py`,
    idempotent).
  - `mentor_type` = specialist | peer_to_peer. Only `is_published AND is_active` mentors are public.
  - Per-country visibility.
  - Photos are copied to R2 with the "Copy photos to R2" button and served via `/api/pg/mentors/<id>/photo`.
- **Website APIs:** `GET /api/pg/mentors[?type=]`, `GET /api/pg/mentors/<id>`, `/photo` (public). The shape comes
  from `mentor_public_dict` in `pg_admin/utils.py` and includes `currency`.
- **Session requests** (interest only, no time collected):
  - A doctor submits mentor + mode + topic + medical status through `POST /api/pg/bookings`.
  - The team calls back, fixes the slot with the mentor, then sets the date/time/link in `/admin/pg/bookings`.
  - Status flow: pending → contacted → confirmed → completed / rejected / cancelled.
  - The doctor sees it in My Bookings (`GET /api/pg/bookings`).
  - Booking numbers look like `GCPG-000123`.
  - A booking's currency is taken from the mentor's pricing currency.
- **Tables:** `pg_mentors`, `pg_bookings`.
- The paid ₹4,999 counselling session is different. See [paid-sessions](../sections/paid-sessions.md).

## 6. Management / NRI inquiries

**What & why.** Website call-back requests about Management, NRI or deemed-quota seats go to their **own**
section, **never into Sales → Leads/Inquiries**. Sales is only for UK/PLAB and consulting.

```mermaid
flowchart TD
    A["Website form → POST /api/pg/lead<br/>(app.py api_pg_lead)"] --> B{"is_mgmt_lead?<br/>interest mentions management/NRI/deemed/paid seat<br/>or budget_range present"}
    B -- yes --> C[("pg_mgmt_inquiries<br/>dedupe by mobile10/email, enquiry_count")]
    B -- no --> D[("sales_leads (Sales → Inquiries)")]
    C --> E["/admin/pg/mgmt-inquiries<br/>filters, sort by budget, drawer"]
    E --> F["Shared follow-up thread (pg_followups, src mgmt)"]
    C --> G["Bell to admins + grantees;<br/>WhatsApp enquiry message if switched on"]
```

- **Code:** `pg_admin/routes/mgmt_inquiries.py` (`is_mgmt_lead`). The fields are rank, state, specialities 1–3,
  budget band and message.
- If the mobile matches a registered doctor, the row shows "Registered · Free/Paid/Internal/Team" and fills
  missing details from the profile.
- **Access:** Access Master `goocampus_in → mgmt_inquiries` (view; edit = follow-ups). The sales team member
  handling these has it.
- **History:** 2026-10-20 live; 2026-10-21 specialities + registered match.

## Dated history (this area)

- 2026-08-13 mentors.
- 2026-09-11 session requests.
- 2026-09-23 choice lists + admin choice panel.
- 2026-10-04/05 events + attendee drawer.
- 2026-10-15 Desk, team lists, Recommended MCC, Recommended Colleges, MCC rankings.
- 2026-10-20 Mgmt/NRI inquiries.
- 2026-10-21 auto-created recommended lists.
- 2026-10-31 state lists + email.
