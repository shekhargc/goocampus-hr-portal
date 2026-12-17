# goocampus.in — the WEBSITE (front end) handover

> **Who this is for:** a developer taking over the goocampus.in website without Claude.
> This page covers the **Next.js front end** only. The data, admin screens and APIs live in the portal
> (goocampus.org) and are documented in this same folder — start at [README.md](README.md).
> Checked against the website code on **2026-12-17** (repo `shekhargc/goocampus-pg`, branch `main`,
> last commit `730ee85`). Anything marked **"to verify"** was not confirmed in code.

**Flowcharts** for login, dashboards, leads, events, mentors and Management/NRI are in
[website-flows.md](website-flows.md).

---

## 1. The one-paragraph version

goocampus.in is a **Next.js 14 (App Router) + TypeScript + Tailwind** site, deployed as one Render web
service (`goocampus-pg-site`). It has **no database, no file storage and no admin panel**. Every piece of
data — news, results, seat matrices, cut-offs, colleges, mentors, plans, the doctor's profile — is read
from the portal's `/api/pg/*` APIs **on the server**, using a shared service key (`X-PG-Key`). Doctors log
in with a **mobile number + one-time code** that the portal sends (WhatsApp, with an SMS copy). The site has
two halves: **public SEO pages** (anyone, indexed by Google) and the **doctor dashboard** under
`/dashboard` (logged-in only, never indexed). The dashboard itself has two sides: **India (NEET PG)** and
**International pathways**.

```mermaid
flowchart LR
    V["Doctor's browser"] -->|HTML pages| W["goocampus.in<br/>Next.js on Render<br/>(no DB, no disk)"]
    W -->|"server-side fetch<br/>X-PG-Key (+ Bearer token for a logged-in doctor)"| P["goocampus.org<br/>Flask portal /api/pg/*"]
    P --> DB[("Postgres + R2")]
    P -. "POST /api/revalidate<br/>X-Revalidate-Key, after a data change" .-> W
    V -. "Razorpay popup (checkout.js)" .-> RZ["Razorpay"]
    V -. "gtag.js" .-> GA["Google Analytics 4"]
```

---

## 2. Framework, versions, folder structure

| Item | Value |
|---|---|
| Framework | Next.js **14.2.15**, App Router only (`src/app`) |
| UI | React 18.3, Tailwind CSS 3.4, TypeScript 5.5 |
| Runtime | Node **20.11.1** on Render (`NODE_VERSION` env). Any Node 20+ works locally. |
| Other deps | only `server-only` (guards server modules). No UI kit, no state library, no ORM. |
| Font | Plus Jakarta Sans via `next/font/google` (weights 400–800, CSS var `--font-jakarta`) |
| Path alias | `@/*` → `src/*` |

```
goocampus-pg/
├── render.yaml            Render blueprint (one web service, no database)
├── next.config.mjs        distDir switch, instrumentation, memory settings, image cache
├── tailwind.config.ts     brand colours, radius, shadows, gradients
├── .env.local.example     env var names (no values)
├── CLAUDE.md, PLAN.md …   older design notes (see "Stale docs" in §14)
├── public/                logo files, event logo, Google site-verification file
├── reference/             original HTML mockups — read-only
├── goocampus-rank-predictor-main/   old platform source, reference only, git-ignored — never run it
└── src/
    ├── app/               every route (pages, layouts, API routes, server actions)
    │   ├── actions/lead.ts        the lead form server actions (→ CRM)
    │   ├── api/                   the site's own small API routes (proxies, revalidate, health)
    │   ├── dashboard/             the logged-in doctor dashboard (+ *-actions.ts server actions)
    │   ├── login/                 login page + actions.ts (OTP send/verify, logout)
    │   ├── sitemap.ts, robots.ts  SEO files
    │   └── layout.tsx, globals.css
    ├── components/
    │   ├── site/          public-site sections (Nav, Footer, Hero, CTABand, cards, tables…)
    │   ├── dashboard/     dashboard widgets (predictor, choice list, gates, plans, nav)
    │   ├── desk/          Counselling Desk (team-only) widgets
    │   ├── intl/          International dashboard widgets (planner, reader, CV, portfolio)
    │   ├── intl-public/   public country guide page
    │   ├── login/, mentors/, events/, news/, mgmt/, predictor/, illustrations/
    │   └── Analytics.tsx, JsonLd.tsx
    ├── content/           hand-written page content as TypeScript (specialities, services,
    │                      counselling guides per state, events, intl, reviews)
    ├── data/              static data files
    ├── lib/               all portal clients + helpers (one file per area — see §7)
    ├── middleware.ts      runs on /dashboard/* (now a pass-through — see §6)
    └── instrumentation.ts portal time-out + optional cache warm-up (see §8)
```

---

## 3. Run locally and build

```bash
cd goocampus-pg
npm ci                      # install exact versions from package-lock.json
cp .env.local.example .env.local   # then fill in values (ask the founder; never commit)
npm run dev                 # http://localhost:3000
npm run typecheck           # tsc --noEmit — run after every change
npm run build               # production build — run before calling anything "done"
npm run build:verify        # same build into .next-verify/, so a running `npm run dev` isn't broken
npm start                   # serve a production build (Render runs this)
```

- **Without `PORTAL_API_BASE` / `PORTAL_API_KEY`** the site still runs in development: login accepts a fixed
  dev code, leads are logged to the console instead of sent, and data sections show their "unavailable"
  fallback. In **production** the same missing values make login and leads **fail safely** (an honest error),
  never fake success. (`lib/auth.ts`, `lib/portal.ts`)
- If `build:verify` fails on stale type files from another branch: delete `.next-verify/types` and
  `.next/types` and rebuild.
- The founder's habit is a dev server on port **3100** (to verify).

---

## 4. Environment variables (names only)

Set in Render → `goocampus-pg-site` → Environment. **Never put values in git or chat.**

| Name | Where used | Notes |
|---|---|---|
| `PORTAL_API_BASE` | every portal call | the portal origin (render.yaml sets it to goocampus.org) |
| `PORTAL_API_KEY` | every portal call, as header `X-PG-Key` | secret. Same value as the portal's `PG_API_KEY`. Server-side only — must never be `NEXT_PUBLIC_…` |
| `REVALIDATE_KEY` | `POST /api/revalidate` | secret. Same value as the portal's `SITE_REVALIDATE_KEY` |
| `NEXT_PUBLIC_SITE_URL` | set in render.yaml | informational; the canonical origin is a **constant** in `src/lib/site.ts` (`https://goocampus.in`) on purpose |
| `NODE_VERSION` | Render build | 20.11.1 |
| `NEXT_PUBLIC_GA_ID` | optional | overrides the GA4 ID hard-coded in `components/Analytics.tsx` |
| `NEXT_PUBLIC_GSC_VERIFICATION` | optional | Search Console meta tag (a verification HTML file is also in `public/`) |
| `PORTAL_TIMEOUT_MS` | optional | how long to wait for the portal to start answering (default 15 000 ms) |
| `WARMUP` | optional | `1` turns on the post-deploy cut-off page warm-up (off by default — it overloaded the portal once) |
| `DEV_INTL_DIR`, `DEV_CONF_SAMPLE` | local dev only | sample data for International pages |
| `NODE_ENV`, `PORT`, `NEXT_RUNTIME`, `NEXT_PHASE` | set by Node/Next/Render | not set by hand |

There is **no** Razorpay key on the website: the portal's create-order response returns the public
`key_id` that opens the popup. There is **no** `DATABASE_URL` and there must never be one.

---

## 5. Deploy

```mermaid
flowchart LR
    A["Change code locally"] --> B["npm run typecheck<br/>npm run build (or build:verify)"]
    B --> C["Founder says OK to push"]
    C --> D["git push to main<br/>(GitHub shekhargc/goocampus-pg)"]
    D --> E["Render auto-builds<br/>npm ci && npm run build"]
    E --> F["npm start<br/>health check /api/health"]
    F --> G["Confirm: buildId in /login HTML changed"]
```

- **There is no staging site for goocampus.in.** `main` is live. "Test on staging" for the website means:
  test locally (desktop + 375 px mobile), run the production build, then push with the founder's OK.
  The staging service in the Render account belongs to the portal — don't touch it.
- **Render service:** `goocampus-pg-site`, runtime Node, plan Starter (512 MB), branch `main`,
  build `npm ci && npm run build`, start `npm start` (which sets `--max-old-space-size=320`),
  health check `/api/health` (a route that touches nothing). Custom domains `goocampus.in` + `www`.
- **Batch your pushes.** Each push is a full Next.js build and costs Render pipeline minutes.
  Founder rule: push at most twice a day, always ask first.
- **Joint releases:** when a feature needs a new portal API, the portal goes live first, then the website
  (unless the website must ship first because the portal sends a new field type — say which in the brief).
- **How to confirm a deploy is live (the buildId check):**
  1. Before pushing: `curl -s https://goocampus.in/login | grep -o 'buildId\\":\\"[^\\]*'` and note the id.
  2. After pushing, repeat until the id changes. (The `webpack-*.js` hash is **not** reliable — it often stays the
     same.)
  3. Then curl a few sitemap URLs (e.g. a `/counselling/<state>` page and a `/neet-pg-cutoff/<state>` page) —
     `/` and `/login` answering 200 does not prove the dynamic routes are fine.
- **Rollback:** Render → the service → Deploys → "Rollback" to the previous deploy, or `git revert` and push.

---

## 6. Route map

### 6a. Public pages — India (NEET PG) — indexed

| Route | What it is | Rendering |
|---|---|---|
| `/` | Home: results banner, MCC predictor box, live news feed, MCC round tracker, upcoming deadlines, results grid by state, event banner, services, mentors, FAQ | ISR 300 s + hook |
| `/predictor` | Public College Predictor (MD/MS, MCC + states; Round 1 free, more with free login) | ISR 3600 s |
| `/neet-pg-result-2026` | Results hub (every MCC + state round) | ISR 300 s |
| `/neet-pg-result-2026/[counselling]/[round]` | One round's public result page (rank checker, closing ranks) | ISR 300 s, new rounds built on first visit |
| `/neet-pg-mcc-round-1-result-2026` | MCC Round 1 rank checker (no login) | ISR 300 s |
| `/neet-pg-seat-matrix-2026` | Public seat-matrix summary | ISR 3600 s |
| `/neet-pg-counselling-dates-2026` | All authorities' dates | ISR 300 s |
| `/neet-pg-cutoff` | Cut-off hub | ISR 86 400 s (24 h) + hook |
| `/neet-pg-cutoff/[slug]` | One authority's cut-offs (e.g. `/neet-pg-cutoff/karnataka`) | ISR 24 h, built on first visit |
| `/neet-pg-cutoff/speciality/[slug]` | One speciality's cut-offs | ISR 24 h, built on first visit |
| `/neet-pg-management-nri-quota-2026` (+ `/[slug]` per area) | Management/NRI quota data pages with the inquiry form | ISR 24 h |
| `/management-nri-quota-counselling` | Management/NRI service page with the inquiry form | static + hook |
| `/counselling`, `/counselling/[slug]` | 2026 counselling guide per authority (MCC + every state, e.g. `/counselling/karnataka`) with live updates, schedule, results | ISR 300 s / static params + hook |
| `/news`, `/news/[slug]` | NEET PG news list + article | ISR 300 s |
| `/specialities`, `/specialities/[slug]` | Editorial speciality guides (content in `src/content/specialities`) | static |
| `/services`, `/services/[slug]` | GooCampus services | static |
| `/pricing` | Plans (from portal `/api/pg/plans`) | ISR 3600 s |
| `/mentors`, `/mentors/[id]` | Mentor teaser (4 shown, rest behind free login) + public mentor profiles | static/ISR 3600 s |
| `/events`, `/events/[slug]` | On-ground events ("After NEET 2026") | static (content in `src/content/events`) |
| `/events/[slug]/register`, `/events/ticket/[code]` | Open event registration + printable ticket (noindex) | dynamic |
| `/book` | "Book Free Counselling Call" lead form | static |
| `/contact`, `/terms`, `/privacy`, `/refund-policy`, `/delivery-policy` | Contact + policies | static |
| `/nmc-approved-pg-seats-2026` | NMC seats page (to verify: not in the sitemap) | — |
| `/counselling-session` | ₹4,999 one-to-one session — **hidden** (`SESSION_OFFER_LIVE = false`, noindex) | — |

### 6b. Public pages — International pathways

| Route | What it is |
|---|---|
| `/international` | Hub of country guides |
| `/uk`, `/uae`, `/saudi-arabia`, `/australia`, `/qatar`, `/germany`, `/canada`, `/usa` | Country guide pages (`components/intl-public/CountryGuidePage.tsx`), ISR 3600 s |

These pages and their sitemap entries, plus the "India / International" choice on `/login`, **follow the
portal's International switch** (`lib/intl-public.ts → intlPublicOpen()`): hidden while the portal is on
"Only pilot numbers", shown on "Everyone" — no website push needed. `INTL_PUBLIC_LIVE` in
`lib/features.ts` forces them on. On 2026-12-17 the switch was on pilot, so `/login` showed no pathway choice
(see the login screenshot below).

### 6c. Login and dashboard — private (noindex, disallowed in robots.txt)

`/login` — mobile + OTP. `/dashboard/*` — the layout redirects to `/login` when there is no session.

**India (NEET PG) dashboard** — menu in `components/dashboard/nav-items.ts`:

| Route | Menu label |
|---|---|
| `/dashboard` | Dashboard (home: plan badge, offers, glimpses, "What are you planning?" card) |
| `/dashboard/my-allotments` | My Allotments (doctor's seats matched by rank) |
| `/dashboard/authorities`, `/[code]` | 2026 Counselling Updates (per-authority tabs: seat matrix, documents, news) |
| `/dashboard/deadlines` | 2026 Upcoming Deadlines |
| `/dashboard/seat-matrix` (+ `/dashboard/updates/seat-matrix`, `…-graph`) | 2026 PG Seat Matrix |
| `/dashboard/results`, `/dashboard/dnb-results` | 2026 Counselling Results (MD/MS, DNB) |
| `/dashboard/round-analysis` | 2025 vs 2026 Result Analysis |
| `/dashboard/dnb-closing-ranks` | 2026 DNB Closing Ranks |
| `/dashboard/predictor` | College Predictor |
| `/dashboard/choice-list`, `/round/[n]` | Choice List (per round) |
| `/dashboard/team-choice-list` | GooCampus Team Choice List |
| `/dashboard/rankings` | College Rankings 2026 |
| `/dashboard/cutoff-explorer`, `/colleges[/id]`, `/fees[/id]`, `/stipend-bond[/id]`, `/saved`, `/resources` | Research colleges group (Cut-off Explorer, College Database, Fees, Stipend/Bond, Saved, Official Documents) |
| `/dashboard/mentors[/id]`, `/dashboard/book/[mentorId]`, `/dashboard/bookings`, `/dashboard/events…` | Mentors & guidance group |
| `/dashboard/portfolio` | Portfolio (India side; portal decides per doctor) |
| `/dashboard/pricing` | Plans & Upgrade (Razorpay checkout) |
| `/dashboard/settings` | Edit profile |
| `/dashboard/news/[slug]`, `/dashboard/updates`, `/dashboard/nmc-seats`, `/dashboard/session`, `/dashboard/onboarding` | supporting pages (onboarding = paid-client PGCP form / legacy state step) |

**International dashboard** — behind the "NEET PG | International" switch in the sidebar
(`INTERNATIONAL_LIVE = true`, and the portal's `enabled` flag per doctor):

| Route | What it is |
|---|---|
| `/dashboard/international/choose` | Pick countries after an "International" login |
| `/dashboard/international` | All countries |
| `/dashboard/international/[code]` | Country overview (explore-first). Codes: `uae`, `saudi`, `australia`, `qatar`, `germany`, `canada`, `usmle`, `india` (guide only) |
| `…/[code]/start` | "Where are you now?" onboarding |
| `…/[code]/regulators` | Licensing exams / Emirates |
| `…/[code]/planner` | Pathway planner (stages checklist) |
| `…/[code]/course`, `…/[code]/read` | E-book guide (chapter 1 free, rest bought) + secure reader |
| `/dashboard/international/documents`, `/portfolio`, `/cv`, `/events`, `/my-ebooks` | My Documents (upload), Portfolio, CV Builder, Conferences & Events, My e-books |

**Counselling Desk (team only)** — `/dashboard/desk`, `/desk/[id]`, `/desk/college-lists`, `/desk/rankings`,
`/desk/sessions`, `/desk/tiers`. Team members log in on the same `/login`; the portal says whether the
token is a Desk account (`lib/desk.ts`, cookie hint `pg_desk`). Back end: [desk-events-mentors.md](desk-events-mentors.md).

### 6d. The site's own API routes (`src/app/api`)

These exist so the browser never talks to the portal directly (the key stays on the server).

| Group | Routes | Purpose |
|---|---|---|
| Ops | `/api/health`, `/api/revalidate` | Render health check; portal → site cache refresh |
| Auth | `/api/auth/expired` | re-checks a replaced login, clears cookies, redirects to `/login?signed_out=device` |
| Files (proxies) | `/api/news/[id]/pdf`, `/api/authority/[code]/doc/[id]`, `/api/authority/[code]/brochure`, `/api/pdfs/[id]/file`, `/api/seat-matrix/pdf`, `/api/results/pdf`, `/api/rankings/pdf|xlsx`, `/api/desk/…/pdf`, `/api/career/documents[/id/file]`, `/api/intl/page` | stream portal files with `X-PG-Key` (login required) |
| Data for client widgets | `/api/colleges`, `/api/college-lookup`, `/api/cutoff-explorer`, `/api/fees`, `/api/stipend`, `/api/seat-matrix`, `/api/predictor/options`, `/api/results/*`, `/api/news*`, `/api/entitlement`, `/api/choice-entitlement`, `/api/me/*` | thin server-side wrappers around `/api/pg/*` |
| Tracking | `/api/track` | dashboard section views → portal profile history |

---

## 7. How the site calls the portal

- **Always server-side.** Server Components, Server Actions (`"use server"` files such as
  `app/actions/lead.ts`, `app/login/actions.ts`, `app/dashboard/*-actions.ts`) and the API routes above.
  Every portal client file starts with `import "server-only"` so it can't be bundled into the browser.
- **Headers:** `X-PG-Key: <PORTAL_API_KEY>` on every call. For a logged-in doctor also
  `Authorization: Bearer <token>` (some calls also send `X-PG-User-Token`). The token comes from the
  `pg_session` cookie (see §9).
- **One file per area in `src/lib/`:** `portal.ts` (leads), `auth.ts` (OTP), `plans.ts` (plans/entitlements/login
  state), `news.ts`, `authorities.ts`, `results.ts`, `seat-matrix.ts`, `cutoff-explorer.ts`, `cutoff-pages.ts`,
  `predictor.ts`, `pg-colleges.ts`, `fees.ts`, `mentors.ts`, `bookings.ts`, `event-registration.ts`,
  `ebooks.ts`/`career.ts`/`intl-public.ts` (International), `desk.ts`, `profile.ts`, `track.ts`, `pdf-proxy.ts`.
- **About 70 portal endpoints are used** (`grep -rhoE "/api/pg/[a-z/_-]+" src`). Their contracts and data are
  documented on the portal side: [doctors-and-plans.md](doctors-and-plans.md),
  [counselling-data.md](counselling-data.md), [news-documents-calendar.md](news-documents-calendar.md),
  [desk-events-mentors.md](desk-events-mentors.md), and `API_CONTRACT.md` in the website repo (history).
- **Files:** the portal's file endpoints require `X-PG-Key`, so a browser link to them gets 401. Always link the
  site's own proxy routes, which call `proxyPortalFile()` in `lib/pdf-proxy.ts`. It sends a visitor without a
  login to `/login?next=…`. For big files the portal replies with a short-lived signed storage link and the
  logged-in user is redirected there, so large PDFs don't stream through this 512 MB server.
- **Uploads (two only, both pass-through, founder-approved):** My Documents (`/api/career/documents`) and the
  NEET-PG scorecard (`/api/pg/scorecard`). The file goes **in memory** straight to the portal; nothing is written
  to disk here.
- **Time-out:** `src/instrumentation.ts` wraps `fetch` so any call to `PORTAL_API_BASE` gives up if the portal
  hasn't *started* answering within `PORTAL_TIMEOUT_MS` (15 s). Streaming bodies are never cut off.

---

## 8. Rendering and caching

- **Public pages are server-rendered.** Static where the content is in the repo (specialities, services, policies,
  events); **ISR** (Incremental Static Regeneration) where data comes from the portal: the page is cached and
  rebuilt in the background after its `revalidate` time. Times are in the table in §6a (home/news/results/dates
  300 s, predictor/seat matrix/pricing/country pages 3600 s, cut-off and Management/NRI pages 24 h,
  sitemap 1 h).
- **Individual portal reads are cached too**, with `next: { revalidate, tags }` (typically 120–900 s). A logged-in
  doctor's reads use `cache: "no-store"` so personal data is never cached.
- **Dashboard pages** read cookies, so they render per request; many also declare `dynamic = "force-dynamic"`.
- **On-demand refresh (the hook):** when the team saves or loads data, the portal calls
  `POST https://goocampus.in/api/revalidate` with header `X-Revalidate-Key` and a body
  `{ "tags": [...], "paths": [...] }`. The route (`src/app/api/revalidate/route.ts`) clears those cache tags and
  also revalidates the public paths each tag feeds. The portal side is `pg_admin/site_refresh.py`
  (env `SITE_REVALIDATE_URL` + `SITE_REVALIDATE_KEY`; if either is missing the portal silently skips the call).

| Tag (`lib/cache-tags.ts`) | Public pages refreshed |
|---|---|
| `seat-matrix` | `/neet-pg-seat-matrix-2026`, Management/NRI pages, `/counselling/*` |
| `cutoffs` | `/neet-pg-cutoff/*`, `/predictor`, Management/NRI pages, `/specialities/*` |
| `news` | `/`, `/news/*`, `/neet-pg-counselling-dates-2026`, `/counselling/*` |
| `authority` / `authority:<code>` | `/`, `/counselling/*`, dates page |
| `results` | `/`, `/neet-pg-mcc-round-1-result-2026`, `/neet-pg-result-2026/*`, `/counselling/*`, `/news/*`, dates page |
| `mentors` | `/`, `/mentors/*` |
| `colleges` | `/neet-pg-cutoff/*` |
| `plans` | `/pricing` |
| `intl-public` | `/international`, every country page, `/login`, `/sitemap.xml` |
| `rankings` | (dashboard only) |

- **To check the hook worked:** request a page the tag covers and look at the `x-nextjs-cache` response header —
  `MISS` right after the call, then `HIT`.
- **Memory:** `next.config.mjs` sets `cacheMaxMemorySize: 0` so cached pages live on Render's local disk cache
  instead of RAM (an out-of-memory restart happened on 26 Nov 2026). The disk cache is emptied on every deploy,
  so the first visit to each page after a deploy is slower (cut-off pages 3–5 s).

---

## 9. Login, session and gates (front-end side)

Flowchart: [website-flows.md → Login](website-flows.md#1-login). Back end: [doctors-and-plans.md](doctors-and-plans.md).

- `/login` (`components/login/LoginForm.tsx`, `app/login/actions.ts`): step 1 mobile (10-digit Indian),
  step 2 the 6-digit code. Server Actions call portal `POST /api/pg/otp/send` and `/api/pg/otp/verify`.
  The portal sends the code by WhatsApp and also by SMS (either works) — the UI text mentions WhatsApp only.
  First login creates the account (no separate sign-up). Optional `?path=international&country=…&utm_…`.
- **Cookies** set by the site: `pg_session` (httpOnly, the portal token, 30 days), `pg_auth` (readable "logged in"
  hint for the Nav), `pg_name` (greeting), `pg_onboarded` (profile hint), `pg_desk` (team account hint),
  `pg_profile`. Logout clears all of them and tells the portal (`/api/pg/track` logout event).
- **One device per doctor:** a new login elsewhere replaces the portal token. `getLoginState()` (`lib/plans.ts`)
  signs the browser out **only** when `/api/pg/entitlements` answers 200 + `ok:true` + `logged_in:false` **twice**;
  never on 401/5xx/network errors. Don't loosen this.
- **After login:** International pathway → `/dashboard/international/choose`; otherwise a safe `next`
  (only `/dashboard…` paths accepted) or `/dashboard`.
- **Gates in the dashboard layout** (all decided by portal flags, never recomputed on the site):
  `ProfileGate` (name + state + NEET-PG rank, + score when the portal requires it — for free doctors the pop-up
  opens at once and can't be closed until complete), `RankConfirmGate`, `GuidanceGate` (optional profile steps),
  `FeedbackGate`. `lib/profile-gate.ts` lists the pages that need a complete profile (results, allotments,
  predictor, choice lists, rankings, a state's updates/seat matrix).
- `src/middleware.ts` runs on `/dashboard/*` but no longer redirects anyone (kept as a hook point).

---

## 10. SEO

- **Metadata:** root `layout.tsx` sets `metadataBase`, a title template `"%s | GooCampus PG"`, default description,
  OpenGraph/Twitter defaults and robots. Every public page exports its own `metadata` / `generateMetadata` with a
  unique title, description and canonical. `/login`, `/dashboard/*`, event register/ticket pages and the hidden
  session page are `noindex`.
- **Canonical origin** is the constant `SITE_URL = "https://goocampus.in"` in `src/lib/site.ts` (not an env var —
  a typo there would break every canonical).
- **`/robots.txt`** (`app/robots.ts`): allow `/`, disallow `/dashboard`, `/login`, `/api/`; points to the sitemap.
- **`/sitemap.xml`** (`app/sitemap.ts`, rebuilt hourly): home, services, specialities, counselling guides, events,
  mentors (real mentors only), predictor, news articles with real content (one-liners stay noindex), every
  published result round, seat matrix, dates, Management/NRI pages, cut-off authority + speciality pages,
  pricing, policies, and the International pages once the portal switch is on "Everyone".
- **JSON-LD** (built in `lib/jsonld.ts`, rendered by `components/JsonLd.tsx` as a plain `<script>` in the server HTML):
  `Organization` + `WebSite` on every page; `BreadcrumbList` (≈26 pages); `FAQPage` (≈9 pages);
  `Article` on speciality pages (deliberately not `Course`); `Service`; `Event` (+ `Place`, `Offer`);
  `ProfilePage`/`Person` for mentors; `NewsArticle` on news; `ItemList`. No self-serving `aggregateRating`
  (against Google policy).
- **Internal linking:** every content page ends in the same conversion path (`CTABand` → `/book`); news and
  counselling guides link to that authority's results, dates and seat matrix; footer links all main hubs.
- **Content rules (founder):** no fee amounts on public pages or in news (fees are login-only); no invented
  statistics; say "data-driven", never "AI-powered"; doctors are addressed as "Dr. <name>".

---

## 11. Error handling

- There is **no custom `error.tsx` / `not-found.tsx`** — Next.js's default error and 404 pages are used (to verify
  whether a branded 404 is wanted). Only `/dashboard/international` has a `loading.tsx`.
- **Portal down or slow:** every portal client returns `null` / an "unavailable" state and the page shows its fallback
  section instead of crashing; the 15 s time-out stops pages spinning forever.
- **Leads never fail silently:** if `/api/pg/lead` is not reached, the doctor sees "your details didn't reach us —
  try again or WhatsApp us". The site has no queue and no retry (no database), so a failed lead is lost unless the
  doctor retries.
- **Unknown slugs** call `notFound()`. **Never use `export const dynamicParams = false`** on a route the hook
  revalidates — on Next 14.2 it turned every `/counselling/<state>` page into a 404 after a refresh (19 Nov 2026).
- **Paid data** (e.g. "Open at my rank", "Seats left") is cut server-side in the site's API route for free users; a
  blurred illustrative preview is shown, never the real rows.
- Logs: Render → the service → Logs. Lead failures log the page and status code only, never the doctor's details.

---

## 12. Analytics

- **GA4** (`components/Analytics.tsx`), loaded after the page is interactive. Measurement ID hard-coded (public
  value), overridable with `NEXT_PUBLIC_GA_ID`.
- `send_page_view` is off; a tracker fires exactly one `page_view` per route change (App Router navigations are
  client-side). Extra events: `dashboard_session` (once per browser session on `/dashboard`), `call_click`,
  `whatsapp_click` (any `tel:` / WhatsApp link), plus feature events via `gaEvent()` in `lib/ga.ts`.
- **Portal-side tracking** (separate from GA): `/api/track` → `/api/pg/track` records dashboard section views, logins
  and logouts into the doctor's Profile history on the portal. The portal also reads GA4 for its analytics page
  (see [doctors-and-plans.md](doctors-and-plans.md)).
- Search Console: verified (HTML file `public/google8b7dd875e7ee09a6.html`); sitemap submission to verify.

## 13. PWA

**None on goocampus.in** — no web manifest, no service worker, no push. (The PWA with install + push
notifications is the **client dashboard on goocampus.org**, a different product.)

---

## 14. Design system

### Colours (`tailwind.config.ts`, mirrored as CSS variables in `globals.css`)

| Token | Hex | Use |
|---|---|---|
| `brand` | `#F57C1F` | orange — primary CTA buttons, accents, eyebrows |
| `brand-light` | `#FF8F3C` | hover, orange gradient stop |
| `brand-soft` | `#FFF1E4` | badge / eyebrow backgrounds, soft panels |
| `navy` | `#2952A3` | secondary colour, headers of cards, Razorpay theme |
| `navy-deep` | `#1F3F8B` | deep navy gradient anchor, footer |
| `ink` | `#0A0A0A` | body text, dark buttons |
| `ink-2` | `#1A1F2E` | dark surfaces |
| `muted` | `#5A6078` | secondary text |
| `line` | `#E6E8EF` | borders |
| `soft` | `#F6F7FA` | light section backgrounds |
| Events accent | `#1B2A6B` | "After NEET 2026" navy |

Gradients: `bg-grad-brand` / `bg-grad-navy` (navy → deep navy), `bg-grad-orange`. Brand fills are navy only —
no blue→orange blends. Shadow `shadow-brand` (soft orange glow). Radius `xl` 16 px, `2xl` 24 px.

### Type
Plus Jakarta Sans everywhere. Headings `font-extrabold`, tight tracking, `text-wrap: balance`; paragraphs
`text-wrap: pretty`; body line-height 1.55.

### Global classes (`globals.css`)
`.container-x` (page width, grows to 1800 px on very wide screens) · `.eyebrow` (small orange pill label with a
dot) · `.btn` + `.btn-primary` (ink) / `.btn-cta` (orange) / `.btn-ghost` · `.card` / `.card-hover` · `.section` ·
`.print-ticket` (event ticket print isolation) · `.hero-ecg-pulse` (the ECG line motif).

### Key components (`src/components/site/` unless noted)
| Component | What it does |
|---|---|
| `Nav` | Top bar (phone + WhatsApp), logo, 11 links, "Log in" + "Book Free Call" (or "Dashboard" when the `pg_auth` cookie is present); mobile drawer |
| `Footer` | Navy footer: Product / GooCampus / Support columns, socials, policy links |
| `CTABand` | Navy "Talk to a PG advisor — free" band at the end of content pages; links to `/book?from=<page>&speciality=…` so attribution survives |
| `CTABlock` / `LeadForm` | Full inline lead form (home, `/book`) |
| `StickyMobileCTA` | Phone-only bottom bar: "Book Free Counselling Call" (home variant: "Predict my colleges" + "Book free call") |
| `WhatsAppFab` | Floating "Chat on WhatsApp" button on every page (root layout) |
| `SectionHero`, `Hero`, `HeroMccPredictor`, `HeroNewsFeed` | Page heroes (one H1 per page) |
| Cards | `AuthorityCard`, `EventCard`, `SpecialityCard`, `mentors/MentorCard(Compact)`, `ResultBanner`, `HomeResults` grid |
| Tables | `CutoffTable`, `news/ScheduleTable`, `SeatMatrixPublicView`, `dashboard/ResultsList`, `dashboard/SeatMatrix2026` |
| Trackers | `news/RoundStepper`, `CounsellingStatusBar`, `DeadlinesStrip`/`DeadlinesMarquee` |
| Gating UI | `GatedLink`, `DocAccess`, `dashboard/LockedPreview` (blurred preview for free users) |
| Dashboard shell | `app/dashboard/layout.tsx` + `DashboardNavLinks`, `DashboardMobileNav`, `PlanBadge`, `IntlSwitch` |

### Layout patterns
Public page = `Nav` → hero with breadcrumb + eyebrow + H1 → content sections in `.container-x` → `CTABand` →
`Footer` (+ `StickyMobileCTA` on phones, `WhatsAppFab` always). Dashboard = left sidebar (collapsible groups) +
top bar with plan badge, mobile drawer under 768 px, pop-up gates stacked in the layout.

---

## 15. Screenshots (public pages, logged out, 17 Dec 2026)

Taken with a fresh browser profile (no login, no cookies). Desktop width 1440 px; mobile 390 px.

| | |
|---|---|
| Home (desktop) ![home](../assets/goocampus-in/home-desktop.png) | Home (mobile) ![home mobile](../assets/goocampus-in/home-mobile.png) |
| Login (desktop) ![login](../assets/goocampus-in/login-desktop.png) | Login (mobile) ![login mobile](../assets/goocampus-in/login-mobile.png) |

**Counselling hub** — ![counselling](../assets/goocampus-in/counselling-desktop.png)

**Counselling guide, Karnataka** — ![counselling karnataka](../assets/goocampus-in/counselling-karnataka-desktop.png)

**Cut-offs hub** — ![cut-offs](../assets/goocampus-in/cutoff-desktop.png)

**Cut-offs, Karnataka** — ![cut-offs karnataka](../assets/goocampus-in/cutoff-karnataka-desktop.png)

**Seat matrix 2026** — ![seat matrix](../assets/goocampus-in/seat-matrix-2026-desktop.png)

**News** — ![news](../assets/goocampus-in/news-desktop.png)

**News article** — ![news article](../assets/goocampus-in/news-article-desktop.png)

**College Predictor** — ![predictor](../assets/goocampus-in/predictor-desktop.png)

**Pricing** — ![pricing](../assets/goocampus-in/pricing-desktop.png)

**Mentors** (cropped to the hero; mentor names/photos left out) — ![mentors](../assets/goocampus-in/mentors-desktop.png)

**Events** — ![events](../assets/goocampus-in/events-desktop.png)

**Dashboard screens** (India dashboard, predictor, choice list, My Allotments, plans/checkout, International
overview/planner/reader, Desk): *screenshot from founder's test login to be added.* They are described from the
code in §6c and in [website-flows.md](website-flows.md).

---

## 16. Gotchas (read before changing anything)

1. **Never give the website a database, disk writes or a DB credential.** Render has no persistent disk; anything
   written is lost on deploy. Uploads are pass-through only.
2. **No staging.** `main` = live. Test locally, build, ask the founder, push, then do the buildId check.
3. **Never `dynamicParams = false`** on hook-refreshed routes (404s after a refresh). Use `notFound()`.
4. **Redirects in route handlers must use `absoluteUrl()`** from `lib/site.ts`. Behind Render's proxy
   `request.url` is `https://localhost:10000/…` — this bug shipped once in `/api/auth/expired`.
5. **Never link a portal file URL** in a page — it 401s. Link the site's proxy routes.
6. **Memory is tight (512 MB).** Don't fire unbounded parallel portal fetches (the seat-matrix summary fetches 4
   pages at a time); keep heavy work off the health check; don't re-enable the warm-up without a rate limit.
   Next options if memory stays high: lighter dates page, longer revalidate, or the 2 GB plan (founder's cost call).
7. **If the dashboard "just spins", check the portal first:** `curl` a goocampus.org `/api/pg/...` URL — a fast
   401 means the portal is healthy.
8. **Portal data is the source of truth.** Don't re-filter or re-classify portal data on the site (e.g.
   clinical/non-clinical, plan access, profile completeness).
9. **Feature flags** in `src/lib/features.ts`: `SHOW_DNB=false` (DNB hidden from predictor/cut-off tools),
   `SESSION_OFFER_LIVE=false` (₹4,999 session hidden everywhere), `INTERNATIONAL_LIVE=true`,
   `PORTFOLIO_INDIA_LIVE=true`, `INTL_PUBLIC_LIVE=false` (public International follows the portal switch).
10. **macOS " 2" duplicate files** (e.g. `FeeValue 2.tsx`, `lib/career 2.ts`) are created by a sync tool on the Mac.
    They are untracked — never `git add -A`; add your own files by name. Don't delete them without the founder's OK.
11. **`npm run build` while `npm run dev` is running corrupts the dev server** — use `npm run build:verify`.
12. **Ranks:** always show AIR first and the state rank under it; compare on AIR only.
13. **Stale docs in the website repo:** `README.md` still says Vercel/Supabase/MSG91 and a password tab;
    `CLAUDE.md`, `PLAN.md`, `GO-LIVE.md`, `SETUP.md`, `INTEGRATION.md` describe July 2026 plans (e.g. "lead API not
    built", "isolated Express backend"). Trust the code and this page over them.
