# Partners & College

> Last full review: **2026-12-17** (previous version 2026-07-09).
> The big **NEET-PG college database, predictor, seat matrices and counselling data** that power
> goocampus.in now live in the goocampus.in admin (`pg_admin/`), not in this `college/` module.
> See [goocampus-in.md](goocampus-in.md). This page covers the older portal-side College module
> and the Partner portal.

---

## Partners

### What it is for (plain English)

Referral and recruitment **partners** (agencies, schools) get their own login on goocampus.org.
There they add student leads (B2C) and school/college leads (B2B) and, if allowed, use the
College portal and the MBBS predictor. The GooCampus team invites partners, manages them and
sees all their leads.

### Who uses it and the permissions

There are two separate Access Master groups:

| Group | For | Sub-sections |
|---|---|---|
| **`partners`** (team-facing, own top-level group since 2026-07-22) | staff managing partners | `dashboard`, `directory`, `invitations`, `leads` |
| **Partner Logins** (`subject_type='partner'`, the partners' own portal) | each partner account | dashboard, student_leads, b2b_leads, team, products, commissions, reports, **college_portal**, **medical_predictor**, profile (`get_partner_visible_sections`) |

- Partner admin routes check `is_admin OR has_section_permission(user, 'partners', <sub>, <action>)`.
  The old hard "admin required" check was removed on 2026-07-22, so a granted team member can
  send invitations.
- Add / edit / delete / products stay `edit` (in practice admins).
- `has_partners_access` adds a **Partners** item to the non-admin top menu.

### Flow

```mermaid
flowchart TD
    INV[Team: Partners → Invitations<br/>/partners/invitations] -->|email link| REG[/partner/register/&lt;token&gt;<br/>email OTP/]
    REG --> ONB[/partner/onboard/&lt;token&gt;<br/>company details · auto-save draft/]
    ONB --> MOTP[Verify mobile by WhatsApp OTP<br/>/partner/onboard/send-phone-otp + verify]
    MOTP --> ACC[(partners row<br/>password optional)]
    ACC --> LOGIN{Login}
    LOGIN -->|primary| L1[Mobile + WhatsApp OTP<br/>/partner/login/send-otp + verify-otp]
    LOGIN -->|fallback| L2[Email + password<br/>/partner-login]
    L1 & L2 --> DASH[/partner/dashboard/]
    DASH --> LEADS[Add/track student leads<br/>/partner/leads · B2B /partner/b2b-leads]
    DASH --> COL[College portal + MBBS predictor<br/>/partner/colleges · /partner/medical-predictor<br/>if granted]
    LEADS --> TEAM[Team sees all leads<br/>/partners/leads · /partners/b2b-leads]
```

### Step by step

1. **Invite**: staff open `/partners/invitations` (grant `partners / invitations`), enter the
   partner's email and send. **Resend** is `/partners/invitations/<id>/resend`.
2. **Register**: the partner opens `/partner/register/<token>` and verifies their email with an OTP.
3. **Onboard**: `/partner/onboard/<token>`. The form **auto-saves as they type**
   (`/partner/onboard/<token>/save-draft`), so they can leave and come back. The mobile number
   must be verified by **WhatsApp OTP** before the account is created. Setting a password is optional.
4. **Login**: mobile + WhatsApp OTP. The active partner is found by the **last 10 digits** of
   their phone, and exactly one match is required. Email + password still works.
5. **Use**: dashboard, profile, B2C and B2B leads, plus college/predictor pages if granted.
6. **Team**:
   - directory `/partners` and `/partners/dashboard`;
   - add/edit `/partners/add`, `/partners/<id>/edit`, which products a partner sells
     (`/partners/<id>/products`);
   - all leads at `/partners/leads` and `/partners/b2b-leads`, detail `/partners/leads/<id>`.
7. **Debug**: `/admin/partner-diag` traces a partner's onboarding state (admin).

### Tables

`partners` (company, contact, email, phone, password_hash, partner_type, status) ·
`partner_products` · `partner_team_members` · `partner_leads` (B2C students) ·
`partner_b2b_leads` (schools/colleges) · `partner_lead_activities` (audit) ·
`partner_invitations` · `partner_otps`. Login OTP codes are kept **server-side**
(`core/otp_store.py`, since 2026-11-12), never in the browser cookie.

### Messages sent

- Invitation email (Resend).
- WhatsApp OTP through Infobip using the shared `_send_whatsapp_otp(mobile10, otp)` helper
  (OTP template, the GooCampus WhatsApp sender). The same helper serves staff and client login OTPs.

---

## College module (`college/` folder, goocampus.org)

### What it is for

An internal and partner-facing **directory of Indian + international medical colleges** (courses,
fees in INR with live currency conversion), an **MBBS cut-off predictor**, and a public
**NEET-PG PDF library** with lead capture.

### Who uses it and the permissions

Access Master group `colleges` (grantable to team members and partners, **view-only**, since 2026-07-21):

| Sub-section | Opens |
|---|---|
| `college_portal` | `/colleges`, `/colleges/<slug>` |
| `mbbs_predictor` | `/medical-predictor` |
| `fees` | the NEET-PG PDFs admin `/admin/neetpg-pdfs` (the sidebar labels it under this grant) |

Partners reach `/partner/colleges`, `/partner/colleges/<slug>`, `/partner/medical-predictor`
through their own `college_portal` / `medical_predictor` grants. Adding, editing and deleting
colleges is admin work.

### Structure

The module is wired by `register_college(app)` in `college/__init__.py`. It uses plain
`app.add_url_rule`, not Blueprints. At boot it creates its tables and auto-seeds colleges if
the table is empty (Russian + Indian JSON).

| Part | File | Routes | Tables |
|---|---|---|---|
| College Portal (CRUD) | `college/routes/portal.py` | `/colleges`, `/colleges/<slug>`, `/colleges/admin/add|edit|delete`, `.../course/add`, `.../fee/add|delete`, `/colleges/admin/import-all`, `/seed` | `colleges`, `college_courses`, `college_fee_structure`, `countries` |
| MBBS Predictor | `college/routes/predictor.py` | `/medical-predictor`, `/api/predictor/{filters,search,import}` | `mbbs_cutoffs` |
| NEET-PG PDF library (public) | `college/routes/neetpg.py` | `/neet-pg-2025` (+ capture-lead, check-phone, send-otp, verify-otp, request, view/download), admin `/admin/neetpg-pdfs*` (upload, bulk upload/delete, publish, schedule, WhatsApp blast, find-missing, all uploads), `/admin/neetpg-leads/export` | `neetpg_pdfs`, `neetpg_leads`, `neetpg_requests`, `neetpg_page_visits` |
| Partner pages | `college/routes/partner.py` | `/partner/colleges*`, `/partner/medical-predictor` | (reuses the above) |

```mermaid
flowchart LR
    ADM[Admin adds/edits colleges<br/>courses · fees] --> DB[(colleges · college_courses ·<br/>college_fee_structure)]
    DB --> TEAM[Team / partners browse<br/>/colleges · /partner/colleges]
    CUT[(mbbs_cutoffs)] --> PRED[/medical-predictor<br/>/partner/medical-predictor/]
    UP[Admin uploads NEET-PG PDFs<br/>publish now / schedule per tab] --> PUB[/neet-pg-2025 public library/]
    PUB --> OTP[Visitor: WhatsApp OTP → lead] --> LEADS[(neetpg_leads)]
```

> **Domains:** goocampus.in (the NEET-PG doctor website with its own predictor and college
> database) is a separate product documented in [goocampus-in.md](goocampus-in.md). Don't
> confuse it with `/neet-pg-2025` here.

Other public country landing pages that capture leads into `*_leads` tables live in app.py:
`/germany-pathway`, `/russia`, `/georgia`, `/vietnam`, `/uzbekistan`, `/jss-mauritius`.

## Gotchas

- The College module auto-seeds colleges at boot if the table is empty.
- FX rates are cached; international fees are converted live (`college/utils.py`).
- Partner college/predictor access needs **partner-subject** grants (`college_portal`,
  `medical_predictor`). Team access needs the `colleges` group. These are two separate settings.
- Partner routes must use `has_section_permission`, never a bare `is_admin` check. Otherwise a
  granted team member is wrongly told "admin access required".
- When moving Access Master groups, re-key existing grants **before** the orphan-grant cleanup
  runs (`migrate_partners_to_own_group_once()` does this for Partners).

## Changes since July 2026 (dated)

- **2026-07-10 → 07-13** NEET-PG admin: bulk upload/delete, per-file results, duplicate skip, "Find Missing", per-tab auto-publish scheduling, official course and college-name lists, NEET PG / DNB filter.
- **2026-07-21** Partner flow: WhatsApp OTP on mobile during onboarding; password-less mobile + OTP login (email + password kept); team access to Partners split into Directory / Invitations / Leads. College section grantable to team and partners (view-only).
- **2026-07-22** Partners promoted to their own Access Master group; Access Master grants honoured on partner routes; invitation **Resend** route added.
- **2026-07-29** Partner onboarding auto-save + "save and continue later"; `/admin/partner-diag`.
- **2026-07-30** Profile-style editor for international colleges; NEET-PG admin publish-status filter.
- **2026-08-07** Partner OTP login clears any previous session first.
- **2026-11-12** Security: partner login and mobile-check OTPs kept server-side.
