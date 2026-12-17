# goocampus.in website — flowcharts

> Companion to [website.md](website.md). These show what the **website** does, step by step, and which portal API
> each step calls. The portal side of each flow (tables, admin screens, rules) is in
> [doctors-and-plans.md](doctors-and-plans.md), [counselling-data.md](counselling-data.md) and
> [desk-events-mentors.md](desk-events-mentors.md).
> Checked against the website code on 2026-12-17. "To verify" = not confirmed in code.

All portal calls are made **by the website's server** with header `X-PG-Key`; calls for a logged-in doctor also
carry `Authorization: Bearer <token>`. The browser never talks to goocampus.org directly (except the Razorpay
popup, which talks to Razorpay).

---

## 1. Login

Files: `src/app/login/page.tsx`, `src/components/login/LoginForm.tsx`, `src/app/login/actions.ts`,
`src/lib/auth.ts`, `src/app/dashboard/layout.tsx`, `src/components/dashboard/ProfileGate.tsx`.

```mermaid
flowchart TD
    A["Doctor opens /login<br/>(optional ?next=, ?path=international, ?country=, ?utm_…)"] --> B{"Portal International switch<br/>on 'Everyone'?"}
    B -- "yes" --> C["Choose: India (NEET PG)<br/>or International pathways"]
    B -- "no (pilot)" --> D["India (NEET PG) only"]
    C --> E["Enter 10-digit mobile<br/>(name optional)"]
    D --> E
    E --> F["Server action sendOtpAction<br/>→ POST /api/pg/otp/send"]
    F --> G["Portal sends 6-digit code<br/>by WhatsApp AND SMS"]
    G --> H["Doctor types the code"]
    H --> I["Server action verifyOtpAction<br/>→ POST /api/pg/otp/verify"]
    I -- "wrong / expired" --> H
    I -- "ok + token<br/>(first login = account created)" --> J["Set cookies: pg_session (httpOnly token),<br/>pg_auth, pg_name, pg_onboarded, pg_desk"]
    J --> K["GET /api/pg/profile — name, state on file?<br/>Desk check — is this a team account?"]
    K --> L{"Which pathway?"}
    L -- "International" --> M["/dashboard/international/choose<br/>(pick countries)"]
    L -- "India + safe ?next=/dashboard…" --> N["that dashboard page"]
    L -- "India" --> O["/dashboard"]
    O --> P{"Portal says profile_gate = true<br/>and profile incomplete?<br/>(free doctors only)"}
    N --> P
    P -- "yes" --> Q["Profile pop-up opens at once, cannot be closed:<br/>name + domicile state + NEET-PG rank<br/>(+ score if the portal requires it)<br/>saved via portal profile API"]
    P -- "no" --> R["Dashboard ready"]
    Q --> S["Then: rank-confirm pop-up, optional guidance steps,<br/>optional scorecard upload (asked once), feedback pop-up"]
    S --> R
```

Sign-out rules: logout clears every cookie and records a logout in the portal's Profile history. A login on
another device replaces the token; the site signs this browser out only after the portal twice reports
`logged_in:false` → `/api/auth/expired` → `/login?signed_out=device`.

---

## 2. NEET-PG doctor dashboard

Files: `src/app/dashboard/*`, `src/components/dashboard/*`, `src/lib/plans.ts`, `src/lib/profile-gate.ts`,
`src/app/dashboard/checkout-actions.ts`, `src/lib/razorpay-client.ts`.

### 2a. What a doctor can open, and what gates it

```mermaid
flowchart TD
    H["/dashboard home<br/>plan badge · offers · glimpses"] --> PRED["College Predictor<br/>/dashboard/predictor"]
    H --> CL["Choice List<br/>/dashboard/choice-list"]
    H --> AL["My Allotments<br/>/dashboard/my-allotments"]
    H --> UPD["2026 Counselling Updates · Deadlines · Seat Matrix"]
    H --> RES["Results (MD/MS, DNB) · 2025 vs 2026 analysis"]
    H --> RESEARCH["Research: Cut-off Explorer · College DB · Fees ·<br/>Stipend/Bond · Saved · Official Documents"]
    H --> MENT["Mentors · My Bookings · Events"]
    H --> PLANS["Plans & Upgrade /dashboard/pricing"]

    PRED --> PG1{"Rank in profile?"}
    PG1 -- "no" --> SET["'Complete my profile' →<br/>/dashboard/settings?for=predictor<br/>(rank is entered ONLY in Edit Profile)"]
    SET --> PRED
    PG1 -- "yes" --> PR2["GET /api/pg/predictor…<br/>MCC or state · quota · category · speciality<br/>chances graded on 2025 closing ranks"]
    PR2 --> FAV["★ save college → /api/pg/college-favorites"]
    PR2 --> ADD["Add to choice list"]

    CL --> CE["GET /api/pg/choice-entitlement"]
    CE --> CE2{"Plan"}
    CE2 -- "Free" --> MAN["One home-state list,<br/>colleges added manually"]
    CE2 -- "Starter" --> AUTO1["MCC + home state,<br/>auto Round 1/2/3 builder"]
    CE2 -- "Standard" --> AUTO2["+ 1 other state"]
    CE2 -- "Premium" --> AUTO3["any state"]
    MAN & AUTO1 & AUTO2 & AUTO3 --> SETS["/api/pg/choice-sets · choice-items<br/>reorder · per-round view · PDF"]
    SETS --> LOCK["After downgrade: out-of-plan lists<br/>become view-only, never deleted"]

    AL --> AL2["GET /api/pg/my/allotments<br/>seats matched on AIR across MCC + states"]
    AL2 --> AL3["'This isn't me' → /api/pg/my/allotment-not-me"]

    RES --> RL{"Paid parts?"}
    RL -- "free login" --> RF["Allotment lists, closing ranks,<br/>New in 2026, trends"]
    RL -- "paid plan" --> RP["'Open at my rank' + 'Seats left'<br/>(free users get a blurred preview,<br/>cut on the server)"]

    RESEARCH --> DOCS["Official Documents / PDFs<br/>streamed via the site's proxy routes<br/>(/api/pdfs, /api/authority/…/doc, /api/news/…/pdf)"]
```

Notes:
- Pages listed in `lib/profile-gate.ts` (results, allotments, predictor, choice lists, rankings, a state's
  updates/seat matrix) need a complete profile. MCC updates and the MCC seat matrix stay free.
- Free vs paid for news/updates/deadlines: every paid plan (and Internal/team) sees all states; free sees MCC +
  home state. Plan tiers differ mainly in choice-list scope.
- DNB is hidden from the predictor and cut-off tools (`SHOW_DNB = false`); the DNB results sections are shown.

### 2b. Buying a plan (Razorpay)

```mermaid
sequenceDiagram
    participant D as Doctor (browser)
    participant W as goocampus.in server
    participant P as goocampus.org portal
    participant R as Razorpay
    D->>W: Open /dashboard/pricing
    W->>P: GET /api/pg/plans + /api/pg/entitlements
    P-->>W: plans, prices (+GST), current plan
    D->>W: (optional) coupon code
    W->>P: POST /api/pg/coupons/validate
    P-->>W: discounted breakdown
    D->>W: "Buy" (createOrderAction)
    W->>P: POST /api/pg/checkout/create-order
    P-->>W: order_id, amount, public key_id
    W-->>D: open Razorpay popup (checkout.js)
    D->>R: pays
    R-->>D: payment_id, order_id, signature
    D->>W: verifyPaymentAction(…)
    W->>P: POST /api/pg/checkout/verify
    P-->>W: ok — subscription active
    W-->>D: page refresh → new plan badge, unlocked features
```

- Team-negotiated **PGCP packages** with instalments: `/dashboard/pricing` shows the invitation; balances are paid
  with `POST /api/pg/my-plan-payments/balance/create-order` → Razorpay → `/balance/verify`. Paid clients also fill
  the PGCP onboarding form (`/dashboard/onboarding`, `/api/pg/pgcp/onboarding[/submit]`).
- A 100 % coupon can complete without the popup (the page just refreshes) — to verify on the portal side.
- The ₹4,999 one-to-one session uses the same pattern (`/api/pg/session/*`) but is **hidden**
  (`SESSION_OFFER_LIVE = false`).

---

## 3. International dashboard

Files: `src/app/dashboard/international/*`, `src/components/intl/*`, `src/lib/ebooks.ts`, `src/lib/career.ts`,
`src/app/dashboard/international/actions.ts`, `career-actions.ts`. Portal side:
[../sections/international-pathways.md](../sections/international-pathways.md).

```mermaid
flowchart TD
    A["Login with 'International pathways'<br/>or sidebar switch 'NEET PG | International'"] --> B{"Portal says this doctor<br/>is enabled? (pilot / everyone)"}
    B -- "no" --> X["Quietly sent to /dashboard (NEET PG)"]
    B -- "yes" --> C["/dashboard/international/choose<br/>tick countries"]
    C --> D["/dashboard/international<br/>All countries"]
    D --> E["Pick a country<br/>UAE · Saudi · Australia · Qatar · Germany · Canada · USA (USMLE)<br/>(India = guide only)"]
    E --> F["Overview /[code]<br/>explore-first: stages grouped by phase<br/>GET /api/pg/pathway?generic=1"]
    F --> G["'Where are you now?' /[code]/start<br/>onboarding answers (prefilled from NEET-PG profile)<br/>POST /api/pg/pathway/onboard"]
    G --> H["Pathway planner /[code]/planner<br/>stage checklist: todo/doing/done, target dates<br/>POST /api/pg/pathway/stage — free"]
    F --> I["Licensing exams /[code]/regulators"]
    F --> J["User Guide (e-book) /[code]/course<br/>chapter 1 free, rest locked"]
    J --> K{"Bought?"}
    K -- "no" --> L["Buy ₹999 + GST, 365 days<br/>/api/pg/ebooks/create-order → Razorpay → /verify"]
    L --> M
    K -- "yes" --> M["Secure reader /[code]/read<br/>watermarked page images via /api/intl/page<br/>(no PDF, no print/copy)"]
    D --> N["My career (shared India + International)"]
    N --> N1["My Documents — upload passes straight<br/>to portal storage (/api/career/documents)"]
    N --> N2["Portfolio — /api/pg/my/portfolio"]
    N --> N3["CV Builder — print Classic / Modern"]
    N --> N4["Conferences & Events — status, add to portfolio"]
    N --> N5["My e-books"]
    F & H & J --> S["'Talk to a counsellor' / 'GooCampus can do this'<br/>→ Pathway Support request (/api/pg/pathway/support)<br/>fallback: CRM lead 'International — country name'"]
    F --> R["'Report an error' → /api/pg/pathway/report"]
```

---

## 4. Lead capture points (all end in the portal CRM)

Files: `src/app/actions/lead.ts`, `src/lib/portal.ts` (`postLeadToPortal`), `src/components/site/LeadForm.tsx`,
`CTABand.tsx`, `CTABlock.tsx`, `src/components/dashboard/TalkToUsCard.tsx`, `src/components/mgmt/MgmtLeadForm.tsx`,
`src/components/intl/CounsellorButton.tsx`.

```mermaid
flowchart LR
    subgraph PUBLIC["Public site"]
      P1["Content pages: CTABand<br/>'Book Free Counselling Call'<br/>→ /book?from=page&speciality=…"]
      P2["/book — LeadForm"]
      P3["Home — CTABlock inline form"]
      P4["Result pages — talk-to-us form"]
      P5["Management/NRI pages — MgmtLeadForm"]
      P6["Public country guides — counsellor CTA"]
      P7["Nav/Footer/StickyMobileCTA → /book"]
    end
    subgraph DASH["Dashboard (logged in)"]
      D1["TalkToUsCard"]
      D2["International 'Talk to a counsellor'"]
    end
    P1 --> P2
    P7 --> P2
    P2 & P3 & P4 & D1 --> S1["Server action submitLead<br/>validate name, Indian mobile, NEET-PG year"]
    P5 --> S2["Server action submitMgmtLead<br/>profile values reused if logged in"]
    D2 --> S3["intlCounsellorAction<br/>support queue first, lead as fallback"]
    P6 --> S1
    S1 & S2 & S3 --> L["postLeadToPortal()<br/>POST /api/pg/lead (X-PG-Key)<br/>phone normalised to +91…, source 'goocampus.in',<br/>source_page, speciality, plan, interest, budget"]
    L -- "2xx" --> OK["'Thanks' message"]
    L -- "error" --> ERR["Honest error: 'didn't reach us —<br/>try again or WhatsApp us' (no retry, no queue)"]
    L --> CRM["Portal: Sales leads (CRM)<br/>or Management/NRI Inquiries (by interest)"]
    W["WhatsApp button / tel: links"] -. "GA events only<br/>whatsapp_click, call_click" .-> GA["GA4"]
```

Other inbound points that are **not** CRM leads: event registrations (§5), mentor session requests (§6), free
sign-ups via login (Registered Doctors on the portal).

---

## 5. Event registration

Files: `src/app/events/*`, `src/content/events/*`, `src/lib/event-registration.ts`,
`src/components/events/EventRegisterForm.tsx`, `EventTicketCard.tsx`.

```mermaid
flowchart TD
    A["Home EventBanner / Nav 'Events'"] --> B["/events — hub (After NEET 2026)"]
    B --> C["/events/[slug] — detail: agenda, venue, FAQs<br/>(content file + portal event data)"]
    C --> D["'Reserve my seat' → /events/[slug]/register<br/>(open — no login; noindex)"]
    D --> E["Form: name, email, mobile (required)<br/>+ optional rank, score, state, college,<br/>speciality, city, notes"]
    E --> F["Server action → POST /api/pg/events/[slug]/register"]
    F -- "ok" --> G["Printable seat ticket shown inline<br/>(code, name, event)"]
    F -- "error" --> E
    G --> H["Re-print any time: /events/ticket/[code]<br/>→ GET /api/pg/events/ticket/[code]"]
    I["Logged-in doctor: /dashboard/events"] --> J["/dashboard/events/[slug]/register<br/>→ same portal API, profile prefilled (to verify)"]
    J --> G
```

To add an event: the team creates it in the portal admin (that gives the live `slug`), and a developer adds one
content file in `src/content/events/` plus one line in its `index.ts` (it then appears on the hub and in the
sitemap).

---

## 6. Mentor booking

Files: `src/app/mentors/*`, `src/app/dashboard/mentors/*`, `src/app/dashboard/book/*`,
`src/lib/mentors.ts`, `src/lib/bookings.ts`, `src/components/mentors/*`, `src/components/dashboard/BookingForm.tsx`.

```mermaid
flowchart TD
    A["/mentors — public teaser<br/>(first 4 mentors per type, from /api/pg/mentors)"] --> B["/mentors/[id] — public profile (indexed)"]
    A --> C["'Log in to see all mentors'"]
    B --> C
    C --> L["/login (see flow 1)"]
    L --> D["/dashboard/mentors — full directory<br/>Specialist / Peer-to-peer, filter by speciality"]
    D --> E["/dashboard/mentors/[id] — profile"]
    E --> F["'Request a session' → /dashboard/book/[mentorId]"]
    F --> G["Form: session mode (video …), current medical status,<br/>what to discuss"]
    G --> H["requestBookingAction → POST /api/pg/bookings<br/>(Bearer token)"]
    H -- "ok" --> I["/dashboard/bookings?requested=1<br/>'My Bookings' list (GET /api/pg/bookings)"]
    H -- "error" --> G
    I --> J["Team handles it in the portal:<br/>goocampus.in Admin → Session Requests"]
    I -. "payment step not built:<br/>'Pay' shows ?pay=soon" .-> K["(future) Razorpay for paid sessions"]
```

---

## 7. Management / NRI quota inquiry

Files: `src/app/neet-pg-management-nri-quota-2026/*`, `src/app/management-nri-quota-counselling/page.tsx`,
`src/components/mgmt/MgmtLeadForm.tsx`, `MgmtBlocks.tsx`, `src/lib/management-quota.ts`, `src/app/actions/lead.ts`.

```mermaid
flowchart TD
    A["Google / Nav 'Management & NRI'"] --> B["/neet-pg-management-nri-quota-2026<br/>+ per-area pages /[slug]<br/>(cut-offs + seat data, ISR 24 h)"]
    A --> C["/management-nri-quota-counselling<br/>(service page)"]
    B & C --> D["MgmtLeadForm — all dropdowns:<br/>name, mobile, domicile state, NEET-PG rank,<br/>up to 3 specialities (MD/MS names), interest, budget band"]
    D --> E{"Logged in?"}
    E -- "yes" --> F["Name, mobile, rank, state taken from the profile;<br/>a rank/state typed here is also saved to the profile"]
    E -- "no" --> G["Use what was typed"]
    F & G --> H["submitMgmtLead → POST /api/pg/lead<br/>interest 'Management / NRI quota', rank, state,<br/>specialities, budget_range, message"]
    H --> I["Portal files it under goocampus.in Admin →<br/>Management/NRI Inquiries (not the Sales board)"]
    H -- "error" --> J["Honest error + WhatsApp link (WHATSAPP_MGMT_HREF)"]
```
