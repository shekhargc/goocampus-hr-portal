# Logins & Sessions — how every kind of user signs in

Last updated: **17 Dec 2026**. Read this before changing anything about login, OTP or sessions.
A mistake here can let one person into someone else's account.

There are **four kinds of user**, and they sign in to **two different websites**:

| Who | Where they sign in | How | Where their account lives |
|---|---|---|---|
| **Staff / employees** | goocampus.org (`/login`, "Employee" toggle) | WhatsApp OTP to their mobile (default tab) **or** employee code + password | `employees` |
| **Clients** (paying doctors in a pathway) | goocampus.org (`/login` or `/client/login`, the main card) | mobile + password **or** WhatsApp OTP to their registered mobile | `client_accounts` |
| **Partners** (agents / institutions) | goocampus.org (`/login`, "Partner" toggle) | mobile + WhatsApp OTP (default) **or** email + password | `partners` |
| **Doctors on goocampus.in** | goocampus.in (the Next.js site) | mobile + OTP sent by **WhatsApp and SMS at the same time** | `pg_users` (in the portal database) |

The first three use the portal's own **Flask session cookie**. goocampus.in doctors use a separate
**token** system: the website asks the portal's `/api/pg/*` APIs to send and check the code, and the
portal gives the website a 30-day token.

```mermaid
flowchart LR
    subgraph ORG["goocampus.org (Flask portal)"]
      L["/login page<br/>(client card + Employee / Partner toggle)"]
      S[(Flask session cookie<br/>session['user_id'] + flags)]
    end
    subgraph IN["goocampus.in (Next.js site)"]
      W[Doctor login page]
      C[(httpOnly cookie on goocampus.in<br/>holds the portal token)]
    end
    E[Employee] --> L
    CL[Client] --> L
    P[Partner] --> L
    L --> S
    D[Doctor] --> W
    W -- "server-to-server, X-PG-Key<br/>/api/pg/otp/send + /verify" --> API["/api/pg/* in pg_admin/routes/api.py"]
    API --> T[(pg_users.session_token<br/>+ pg_team_sessions)]
    W --> C
```

---

## 1. The session model (goocampus.org)

**Code:** top of `app.py` (session config ~L38–83), `core/auth.py`, `core/users.py`, `core/otp_store.py`.

- Flask's default **signed cookie** session. Signed is **not** encrypted: anyone can decode their own
  cookie and read what is in it. So **never put a secret (like an OTP code) in the session**.
- **One shared key for everyone:** employees, clients and partners all store their id in
  `session['user_id']`. These ids come from three different tables and **can collide** (client #15 and
  employee #15 both exist). They are told apart only by flags:
  - `session['is_client'] = True` → a client
  - `session['is_partner'] = True` → a partner
  - neither flag → an employee (`session['is_admin']`, `session['emp_code']` are also set)
- **Invariants that stop cross-account leaks (keep them!):**
  - `core/users.py get_user()` returns nothing for a client/partner session, and only matches
    `employees ... AND is_active = 1`.
  - `core/auth.py login_required` and `admin_required` send client sessions to the client dashboard,
    partner sessions to `/login`, and **clear the session** of any employee who is missing or
    `is_active = 0` (a resigned person is logged out on their very next click).
  - Every login handler calls `session.clear()` before setting new keys.
- **30-day login:** `PERMANENT_SESSION_LIFETIME = 30 days`, `session.permanent = True` is set once, in
  the login handlers. `SESSION_REFRESH_EACH_REQUEST = False` so the cookie is **not** re-sent on every
  response (re-sending it once let a shared cache hand one user's cookie to another).
- **Cookie hardening:** `SESSION_COOKIE_SECURE`, `SESSION_COOKIE_HTTPONLY`, `SESSION_COOKIE_SAMESITE='Lax'`.
  The `_no_store_authenticated` after-request hook marks every logged-in page
  `Cache-Control: private, no-store`.
- **Signing key:** `app.secret_key = SECRET_KEY env var + '|' + SESSION_KEY_ROTATION` (a salt in code).
  **To log everyone out at once, bump `SESSION_KEY_ROTATION`** in `app.py` and deploy. Changing only
  the Render env var also works if it is set. If `SECRET_KEY` is missing, the code falls back to a
  built-in default, so **always set `SECRET_KEY` on both Render services**.
- **Forced password change:** an employee whose password is still the old default (their first name in
  lowercase) gets `session['must_change_pw']`. The before-request hook `_enforce_password_change`
  then blocks every page except `/change-password` and `/logout` until they set a real password
  (6+ characters, not their first name). This applies to password **and** OTP logins.
- **Passwords** are stored as an unsalted SHA-256 hash (`core/helpers.py hash_password`). It works,
  but it is weak by modern standards. A future developer should move to a salted hash such as
  `werkzeug.security`, re-hashing each password the next time its owner logs in.

```mermaid
flowchart TD
    R[Any request] --> PW{"must_change_pw<br/>in session?"}
    PW -- yes --> CP[Redirect to /change-password]
    PW -- no --> AM["Access Master audit<br/>(see access-permissions.md)"]
    AM --> DEC{"Route decorator"}
    DEC -- "@login_required / @admin_required" --> F1{"is_client or is_partner?"}
    F1 -- client --> CD[Redirect to client dashboard]
    F1 -- partner --> LG[Redirect to /login]
    F1 -- "no (employee)" --> F2{"employees row exists<br/>and is_active = 1?"}
    F2 -- no --> KILL["session.clear() → /login<br/>'Your account is inactive'"]
    F2 -- yes --> OK[Page runs]
    DEC -- "@client_required" --> F3{"is_client?"} 
    F3 -- yes --> OK
    F3 -- no --> CLG[Redirect to client login]
```

### OTP codes are kept on the server (security fix, 12 Nov 2026)
Before 12 Nov 2026, the 6-digit login code was put straight into the cookie, so anyone could ask for a
code for someone else's mobile and read it from their own browser. Now:

- `core/otp_store.py issue(purpose, code, subject)` saves an **HMAC hash** of the code in the table
  **`login_otp_codes`** and returns a random reference. **Only the reference goes in the cookie.**
- `check(purpose, ref, code)` checks expiry (**10 minutes**), allows **5 wrong tries** (then the code is
  burnt), and lets each code be used **once only**.
- Rate limit: at most **5 codes per number per 15 minutes**.
- Purposes in use: `emp_login`, `client_login`, `partner_login`, `partner_onb_phone`.
- The payslip OTP uses its own similar table `payslip_otp` (see [payroll](payroll.md)).
- **Still open (low risk, to verify):** the public country landing-page lead forms (Germany, Georgia,
  JSS Mauritius, Uzbekistan, Vietnam) may still keep their OTP in the session. They only gate lead
  forms, not logins.

### How the OTP is sent
- `_send_whatsapp_otp(mobile10, code)` in `app.py` sends the Infobip WhatsApp template
  `goocampus_otp_verify` (falls back to `otp_verify`). Needs env `INFOBIP_API_KEY` + `INFOBIP_BASE_URL`.
  Note: the sender number is written in this helper, not read from `INFOBIP_SENDER`.
- `_send_otp_fast(jobs, wait=5.0)` sends through every channel **in parallel** and answers the screen
  as soon as one provider accepts, or after 5 seconds. Each provider's time is logged as
  `OTP send <provider>: ok=… in Ns` in the Render logs.
- **"Accepted" is not "delivered".** Infobip returns success when it *accepts* the message. A number
  that is not on WhatsApp silently never receives it. Staff/client/partner logins are WhatsApp-only,
  so the password tab is the fallback. goocampus.in doctors also get SMS (section 5).
- Diagnostics (admin only): `/admin/diag/otp-test?mobile=…` (Infobip reply for a number),
  `/admin/diag/sms-test?mobile=…` (SMS provider reply + the server's outgoing IP),
  `/admin/diag/config` (which integrations are configured on this server).

---

## 2. Employees

**Screens:** `/login` → "Employee" toggle opens a pop-up. It opens on the **WhatsApp OTP** tab; the
**Password** tab is the backup. Also `/change-password`, `/forgot-password` → `/reset-password/<token>`
(email link, 1 hour), `/logout`.

**Code:** `app.py` `login`, `login_send_otp`, `login_verify_otp`, `_find_employee_by_mobile`,
`_employee_otp_number`, `_india_mobile10`, `_mask_mobile`, `change_password`, `forgot_password`,
`_employee_on_default_password`, `_enforce_password_change`. Template `templates/login.html`.

**Rules**
- OTP login asks for the **mobile number**, not the employee code. `_find_employee_by_mobile` looks for
  exactly **one active** employee whose `official_number`, `phone` or `personal_phone` (last 10 digits)
  matches. 0 matches gives "not found". More than 1 match is refused with "use code + password".
- The code is sent to the number they typed. If an employee code is given instead (fallback), it goes to
  `_employee_otp_number()`: official number first, then `phone`, then `personal_phone`.
- **The Official Number is the WhatsApp number.** If OTP does not arrive, check the HR profile has a
  real WhatsApp mobile, not a landline.
- Password login = employee code + password, `is_active = 1` only.
- New employees start with a default password (their first name). They are **forced to change it** on
  first login.
- HR can reset a password from Company → Reset Passwords (`company/reset_passwords` in Access Master).

```mermaid
sequenceDiagram
    autonumber
    actor E as Employee
    participant B as Browser (/login)
    participant P as Portal (app.py)
    participant DB as Postgres
    participant WA as Infobip WhatsApp
    E->>B: Type mobile number
    B->>P: POST /login/send-otp {mobile}
    P->>DB: Find the ONE active employee with this mobile
    P->>DB: otp_store.issue('emp_login') → hashed code in login_otp_codes
    P->>WA: Send template goocampus_otp_verify (in parallel, ≤5 s wait)
    P-->>B: "OTP sent to ••••••NN" (cookie holds only the reference)
    WA-->>E: WhatsApp message with 6-digit code
    E->>B: Type code
    B->>P: POST /login/verify-otp {otp}
    P->>DB: otp_store.check() — expiry 10 min, 5 tries, single use
    P->>P: session.clear(); user_id, is_admin, emp_code; permanent 30 days
    alt still on default password
        P-->>B: redirect /change-password (all other pages blocked)
    else
        P-->>B: redirect /dashboard
    end
```

## 3. Clients

**Screens:** `/login` and `/client/login` show the **same page** (`login.html`, client card in front).
"Sign in with WhatsApp OTP" is on the card. After login → `/client/dashboard`. Account creation happens
through the invitation link `/client/register/<token>` (see
[client-portal-registration](client-portal-registration.md)). Install guide `/get-app` (+ QR
`/get-app/qr.svg`). The client app is a PWA (`/client/manifest.webmanifest`, service worker `/client/sw.js`).

**Code:** `app.py` `client_login_page`, `client_login_send_otp`, `client_login_verify_otp`,
`client_register`, `get_app`. Decorator `@client_required`.

**Rules**
- Login id = the **mobile** in `client_accounts.mobile` (unique). A +91 / leading 0 is stripped.
- Client password minimum is **4 characters**, set at registration. Re-registering from a new invite
  with the same mobile and same email **updates** the password. A different email is refused.
- Only `client_accounts.is_active = 1` can log in. Whether a client can see the dashboard after login
  depends on their client status. See the client access rules in
  [client-portal-registration](client-portal-registration.md).
- `session['first_login']` decides "Welcome" vs "Welcome back".

```mermaid
sequenceDiagram
    autonumber
    actor C as Client
    participant B as Browser (/client/login)
    participant P as Portal
    participant DB as Postgres
    participant WA as Infobip WhatsApp
    alt Password
        C->>B: mobile + password
        B->>P: POST /client/login
        P->>DB: client_accounts WHERE mobile AND is_active=1; compare hash
    else WhatsApp OTP
        C->>B: mobile
        B->>P: POST /client/login/send-otp
        P->>DB: account exists? otp_store.issue('client_login')
        P->>WA: send code
        WA-->>C: code
        C->>B: code
        B->>P: POST /client/login/verify-otp {mobile, otp}
        P->>DB: otp_store.check(); mobile must match the one that asked
    end
    P->>P: session.clear(); user_id=<client id>, is_client=True, permanent
    P->>DB: UPDATE client_accounts.last_login
    P-->>B: redirect /client/dashboard
```

## 4. Partners

**Screens:** `/login` → "Partner" toggle (mobile + WhatsApp OTP first, email + password as backup),
form posts to `/partner-login`. Partner onboarding (`partner_onboard.html`) verifies the mobile by
WhatsApp OTP before the account is created (`/partner/onboard/send-phone-otp`,
`/partner/onboard/verify-phone-otp`). Setting a password there is optional.

**Code:** `app.py` `partner_login_send_otp`, `partner_login_verify_otp`, the `/partner-login` handler,
`partner_onboard_*`, `_normalise_in_mobile`.

**Rules**
- OTP login finds the **active** partner whose `partners.phone` (last 10 digits) matches. It needs
  **exactly one** match.
- On verify: `session.clear()`, then `user_id = partner id`, `is_partner = True`, `partner_name`,
  `partner_email`. What a partner sees inside their portal is controlled by Access Master rows with
  `subject_type='partner'` (group "Partner Logins").
- Password reset for partners goes by email (`/forgot-password`, login type partner).

```mermaid
sequenceDiagram
    autonumber
    actor PA as Partner
    participant B as Browser
    participant P as Portal
    participant DB as Postgres
    participant WA as Infobip WhatsApp
    PA->>B: mobile
    B->>P: POST /partner/login/send-otp
    P->>DB: exactly one ACTIVE partner with this phone?
    P->>DB: otp_store.issue('partner_login')
    P->>WA: send code
    WA-->>PA: code
    PA->>B: code
    B->>P: POST /partner/login/verify-otp
    P->>DB: otp_store.check()
    P->>P: session.clear(); user_id=<partner id>, is_partner=True
    P-->>B: partner portal
```

## 5. goocampus.in doctors (and team members on goocampus.in)

goocampus.in has **no database of its own for logins**. Its server calls the portal:

| API (portal) | What |
|---|---|
| `POST /api/pg/otp/send {mobile}` | creates a 6-digit code (5-minute expiry) in `pg_otps`, sends it over **WhatsApp + SMS in parallel**; OK if either provider accepts |
| `POST /api/pg/otp/verify {mobile, otp, name?}` | checks the code, finds or creates the `pg_users` row (first login = sign-up), returns a **30-day token** + profile-completeness flags |

Both need the shared secret header **`X-PG-Key`** (must equal env `PG_API_KEY`). The website stores the
token in an httpOnly cookie on goocampus.in and sends it to the portal as a Bearer token on every call.

**Code:** `pg_admin/routes/api.py` `api_pg_otp_send`, `api_pg_otp_verify`, `_authorized`,
`_pg_user_by_token`, `_team_extra_login`, `_team_session_user`. SMS: `sms_utils.py send_sms_otp`.

**Rules**
- **One device per doctor.** Each login writes a new `pg_users.session_token`, which signs out the
  doctor's other device. The website then shows a "couldn't load" message and, on repeated
  `logged_in:false`, clears its cookie and sends the doctor to the login page.
- **Team members** (`pg_users.is_team_member = 1`) may stay signed in on several devices. Extra tokens go
  in `pg_team_sessions`, and they only work while the account is still a team member and not blocked.
- Accounts are matched by the **last 10 digits** of the mobile, oldest account first, so a stored
  "+91…" number does not create a duplicate.
- `pg_users.is_blocked = 1` blocks the token.
- **SMS fallback** (TagSolutions, DLT-registered): needs the six `SMS_*` env vars. The SMS provider only
  accepts calls from **whitelisted IP addresses**. Render's outgoing IPs rotate inside two ranges, so
  both ranges must be whitelisted with the SMS provider (see [platform-operations](platform-operations.md)).
  Use `/admin/diag/sms-test` to check.
- **Gotcha:** `pg_otps` stores the code itself (server-side, never sent to the browser). A wrong-attempt
  counter is recorded but **not enforced**. The only protection is that the website, not the public,
  calls this API with `X-PG-Key`. Worth hardening (hash + try limit like `core/otp_store.py`).

```mermaid
sequenceDiagram
    autonumber
    actor D as Doctor
    participant W as goocampus.in (Next.js server)
    participant P as Portal /api/pg/*
    participant DB as Postgres
    participant WA as Infobip WhatsApp
    participant SMS as SMS provider (DLT)
    D->>W: mobile number
    W->>P: POST /api/pg/otp/send (X-PG-Key)
    P->>DB: pg_otps: delete old, insert new code (5 min)
    par WhatsApp
        P->>WA: goocampus_otp_verify
    and SMS
        P->>SMS: DLT template text with code
    end
    P-->>W: ok as soon as one is accepted (≤5 s)
    WA-->>D: code
    SMS-->>D: same code
    D->>W: code
    W->>P: POST /api/pg/otp/verify (X-PG-Key)
    P->>DB: check code + expiry; find/create pg_users by last-10 digits
    alt team member with a live token
        P->>DB: add extra token in pg_team_sessions (other devices stay in)
    else doctor
        P->>DB: replace pg_users.session_token (other device signed out)
    end
    P-->>W: {token (30 days), is_new, onboarded, profile_complete, missing}
    W->>D: sets httpOnly cookie, opens dashboard
```

---

## 6. Common problems

| Symptom | Likely cause | Fix |
|---|---|---|
| Staff says "OTP never comes" | No WhatsApp mobile on their HR profile, or the number is a landline / not on WhatsApp | Fill **Official Number** with their WhatsApp mobile; use `/admin/diag/otp-test`; password tab still works |
| "This number is on more than one account" | Same mobile on two active employees | Correct one of the profiles |
| Everyone suddenly logged out | `SESSION_KEY_ROTATION` or `SECRET_KEY` changed | Expected after a deliberate rotation |
| Resigned employee still inside | Not possible if `is_active = 0`: next click clears the session | Make sure HR set the status to resigned (which sets `is_active=0`) |
| Client lands in a staff page | Must never happen: the is_client guard in `core/auth.py` | If seen, treat as a security incident: rotate `SESSION_KEY_ROTATION` and review recent auth changes |
| goocampus.in doctor keeps getting signed out | They logged in on another phone (one device per doctor) | Expected; team accounts can be marked team member |
| Doctor gets no SMS | Live server's outgoing IP not whitelisted at the SMS provider | Run `/admin/diag/sms-test` on goocampus.org; ask the provider to whitelist both Render ranges |

## 7. Tables

| Table | Holds |
|---|---|
| `employees` | staff; `password` (SHA-256), `is_active`, `is_admin`, `official_number`, `phone`, `personal_phone` |
| `client_accounts` | clients; `mobile` (login id, unique), `password_hash`, `is_active`, `last_login` |
| `partners` | partners; `phone`, `email`, `status='Active'` |
| `login_otp_codes` | hashed staff/client/partner login codes (purpose, ref, subject, code_hash, tries, used) — rows older than a day are deleted automatically |
| `pg_users` | goocampus.in doctors; `session_token`, `token_expires_at`, `is_team_member`, `is_blocked` |
| `pg_otps` | goocampus.in login codes (5 min) |
| `pg_team_sessions` | extra goocampus.in tokens for team members |

## 8. Changes since July 2026

- **2026-07-21** Partners: WhatsApp OTP on mobile during onboarding; mobile + OTP login (email + password kept).
- **2026-07-24** goocampus.in doctor OTP login APIs `/api/pg/otp/send` + `/verify`.
- **2026-08-05** WhatsApp OTP login added for employees and clients (password kept). Homepage rebuilt as client-login-first; Employee/Partner logins moved to pop-ups. `/get-app` install guide + QR.
- **2026-08-07** Employee OTP by **mobile number**; Official Number = WhatsApp number; OTP tab opens first; partner OTP clears the session; `/admin/diag/otp-test`.
- **2026-08-19** Security: client sessions can no longer resolve as employees; `is_active` enforced on every request; forced password change away from the first-name default; mass-logout salt `SESSION_KEY_ROTATION`.
- **2026-09-22** goocampus.in: accounts matched by last 10 digits (no duplicate sign-ups).
- **2026-09-28** goocampus.in: SMS fallback alongside WhatsApp; `/admin/diag/sms-test`.
- **2026-10-31** OTP sent on all channels in parallel (`_send_otp_fast`); goocampus.in: one device per doctor, several for team members.
- **2026-11-12** Security: login OTP codes moved out of the cookie into `login_otp_codes` (hashed, 5 tries, single use, 5 sends / 15 min).
