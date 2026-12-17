# Client Feedback + WhatsApp/Email infrastructure

> Last full review: **2026-12-17** (previous version 2026-07-09). The feedback system itself has
> barely changed since July. Mostly display fixes plus portal-wide WhatsApp delivery tracking.

**Code:** `routes/feedback.py` (+ `routes/feedback_seed.py`) · **Templates:**
`feedback_public.html`, `admin_feedback*.html` · **Nav:** under **Clients**, gated by
Access Master `clients / feedback`.

> Not to be confused with **Doctor Feedback on goocampus.in** (star rating + Google review
> invite for doctors using the NEET-PG site). That lives in `pg_admin/` and is documented in
> [goocampus-in.md](goocampus-in.md).

---

## Purpose

Measure the **Operations team's performance** from the client's point of view, **stage by
stage** and **anonymously**. The form asks for no identity, so clients answer openly. Each link
carries a unique token tied to a registration number, so internally we still know who responded.

## Who uses it and the permissions

| Who | What | Gate |
|---|---|---|
| Admin / granted staff | send forms, follow up, see results, edit questions | Access Master `clients / feedback` |
| Client | fills `/feedback/<token>` | no login (token only) |
| Infobip | posts delivery/read reports | public webhook `/webhooks/infobip/dlr` |

## Data model

| Table | Role |
|---|---|
| `feedback_forms` | one form per pathway + stage (pathway, stage_key, title, `match_stages`, thank-you message, `last_wa_bulk_at`, `last_wa_bulk_count`) |
| `feedback_questions` | questions per form (qtype: star / scale = NPS 0–10 / choice / short / long) |
| `feedback_invites` | one row per send: `token` (uuid), form_id, registration_number, client name, mobile, email, status (`sent` / `opened` / `submitted`), timestamps, `quarter_key`, `email_status`, `wa_sent_at`, `wa_message_id`, `wa_status`, `wa_delivered_at`, `wa_read_at` |
| `feedback_responses` + `feedback_answers` | submitted answers |

There are 7 seed forms (`feedback_seed.py`), questions copied word for word from the founder's
original Fillout forms:
- UK PGCP: English, PLAB 1, PLAB 2/Job;
- AMC: AMC 1, AMC 2;
- Standard Consulting;
- Portfolio.

Clients are matched to a form by their `current_stage`.

## Flow

```mermaid
flowchart TD
    A[Clients → Feedback → Send] --> B[Pick stage form + clients<br/>default: In Process at that stage]
    B --> C[Create feedback_invites<br/>token per client · dedup per quarter]
    C --> D[Email via Resend]
    C --> E[WhatsApp: per-client wa.me button<br/>OR bulk via Infobip template]
    D & E --> F[Client opens /feedback/&lt;token&gt;]
    F -->|views| G[status → opened]
    F -->|submits| H[status → submitted<br/>responses + answers saved]
    H --> I[Results: CSAT / NPS / stars<br/>quarterly + per-question + who-responded]
    E --> J[Infobip delivery/read report<br/>→ /webhooks/infobip/dlr]
    J --> K[Delivery report per stage:<br/>Sent→Delivered→Read→Opened form→Submitted]
```

## Screens / routes (registered in `register_routes(app)` at the bottom of feedback.py)

| URL | Function | What |
|---|---|---|
| `/feedback/<token>` | `feedback_public` | public form (no login): GET renders, POST submits |
| `/admin/feedback` | `admin_feedback` | dashboard: overall CSAT/NPS/stars + per-form cards |
| `/admin/feedback/send` | `admin_feedback_send` (+ `_post`) | pick form → clients → send |
| `/admin/feedback/results/<form_id>` | `admin_feedback_results` | KPIs, per-question, quarter tabs, who-responded |
| `/admin/feedback/response/<response_id>` | JSON | one client's answers (side drawer) |
| `/admin/feedback/followup/<form_id>` | `admin_feedback_followup` | Sent/Opened tabs, re-send, WhatsApp nudge |
| `/admin/feedback/resend/<invite_id>` | `admin_feedback_resend` | re-send email (fix address inline) |
| `/admin/feedback/wa-sent/<invite_id>` | `admin_feedback_wa_sent` | mark per-client WhatsApp sent |
| `/admin/feedback/wa-bulk/<form_id>` | `admin_feedback_wa_bulk` | **bulk WhatsApp** to the follow-up list |
| `/admin/feedback/delivery/<form_id>` | `admin_feedback_delivery` | WhatsApp delivery/read funnel |
| `/admin/feedback/form/<form_id>/edit` | form builder | edit questions |
| `/webhooks/infobip/dlr` | `infobip_dlr_webhook` | Infobip delivery/read callback (public) |

## Metrics

- **CSAT** = % of star answers that are 4–5.
- **NPS** = % promoters (9–10) − % detractors (0–6) on the 0–10 "recommend" scale.
- **Quarterly view**: each send is stamped automatically with the reporting quarter (Indian FY,
  derived from the send date). Helpers: `_metrics()`, `_quarter_for()`, `_days_ago()`, `_ist_str()`.

## Bulk WhatsApp (Infobip)

- Each dashboard card has a green **"WhatsApp follow-up list (N)"** button. It sends the approved
  Utility template **`registered_client_feedback_request`** (language `en_GB`) to every pending
  client (not submitted yet, has a mobile), **each with their own link**.
- Payload per message: `templateData.body.placeholders = [client_name, form.title]`,
  `buttons = [{type:'URL', parameter: token}]`. The template's fixed base URL is
  `https://goocampus.org/feedback/`, so the button parameter is **just the token**.
- Messages go in **batches** of 50 (`_send_feedback_wa_batch`). Each send records `wa_sent_at`
  and `wa_message_id`. A `callbackData` (invite id) plus `notifyUrl` (env `INFOBIP_DLR_URL`,
  default `https://goocampus.org/webhooks/infobip/dlr`) lets the webhook update the status in
  about 15 seconds.
- **Safety guard**: the server blocks re-blasting a stage within 2 hours unless `force=1`.
  The confirm dialog warns "already sent on <date>, re-send anyway?".
- In the delivery funnel, WhatsApp "Read" undercounts because some recipients turn off read
  receipts. **Opened form** (link click) is the reliable signal.

## Gotchas

- Sends are de-duplicated: already-submitted or already-sent-this-quarter clients are skipped,
  and clients are counted distinctly. An early bug showed "700+ sent".
- **Domain**: links MUST be `goocampus.org`. The template's button URL is fixed when Meta
  approves the template, so changing it needs re-approval. An older template
  (`client_feedback_request`) pointed at the wrong domain; do not use it.
- Delivery tracking works only for sends made **after** the feature shipped (2026-07-07).
- Bulk sends reach real clients. Only press the button deliberately; the confirm dialog names
  the stage and the count.

---

## Shared WhatsApp + Email infrastructure

- **Email**: `email_utils.send_email()` (Resend), sender "GooCampus <the company info@ sender address (set in env)>" for
  everything client-facing (changed from "GooCampus HR" on 2026-07-24).
  - It retries on Resend's 2-per-second rate limit (429) with 0.7 / 1.4 / 2.1 s backoff.
  - It supports `attachments` (welcome-call `.ics`, receipt PDFs) and `cc_list`.
  - The branded layout comes from `render_branded_email` plus helpers `brand_detail_rows`,
    `brand_button`, `brand_callout`, `brand_photo_block`.
  - Env var `RESEND_API_KEY`.
  - If the goocampus.in domain ever becomes unverified at Resend (for example after DNS
    changes), **all** portal emails stop. Check the Resend dashboard first.
- **Editable email templates**: `/admin/email-templates` (`email_templates` table). Nearly
  every client and team email now reads its subject and body from here through `_sc_render`.
  The internal `notify_*` alerts were seeded **disabled**, and the built-in text is used until
  someone enables them.
- **WhatsApp (Infobip)**: template send to `https://{INFOBIP_BASE_URL}/whatsapp/1/message/template`,
  header `App {INFOBIP_API_KEY}` (env vars; never paste the key into a doc).
  - Users: client registration invite (`_send_client_invite_wa`), feedback bulk send, login and
    partner OTPs (`_send_whatsapp_otp`), and the WhatsApp section's campaigns and Quick Send
    (`wa_*` tables).
  - Since **2026-11-18** every portal WhatsApp message carries its own `notifyUrl`
    (`/api/wa/dlr/<token>`), so the WhatsApp section's delivery report shows
    Delivered / Read / Failed. The feedback module still uses `/webhooks/infobip/dlr`.
- **SMS (TagSolutions, DLT-registered)**: used for login OTPs alongside WhatsApp; either code works.

## Changes since July 2026 (dated)

- **2026-07-17** IST timestamps everywhere on admin feedback pages.
- **2026-07-24** Client-facing sender renamed to "GooCampus"; editable email templates cover all registration and team emails.
- **2026-08-07** Registration-number format standardised in displays and exports.
- **2026-08-10** Client names shown as "Dr. …" through the `dr_name` filter (no "Dr. Dr.").
- **2026-09-28** SMS OTP fallback added beside WhatsApp (login, not feedback).
- **2026-11-18** Portal-wide WhatsApp delivery tracking (`/api/wa/dlr/<token>`) in the WhatsApp section.
