# Counselling data: colleges, cut-offs, seats, fees, results

← [Index](README.md). How these files reach the portal is in [mac-routines](mac-routines.md).

This is the heart of goocampus.in: last year's cut-offs, this year's seat matrices, fees and round-by-round results,
all tied to **one college list**.

---

## 0. The load pipeline (how any official PDF becomes website data)

```mermaid
flowchart TD
    A["Official PDF published<br/>(seat matrix / result / merit list / fee order)"] --> B["News fetcher picks it up<br/>→ News Inbox + Documents (archived, R2)"]
    B --> C["Download stored copy on Mac<br/>routine/dl.py &lt;dir&gt; &lt;inbox id&gt;"]
    C --> S0["snapshot.py before_MMDD<br/>(audit baseline)"]
    S0 --> D["Run the authority's READER<br/>tools/results · tools/seat_matrix · tools/merit_lists"]
    D --> E{"Reader checks pass?<br/>totals = printed totals,<br/>no unknown college/course/quota"}
    E -- no --> D2["Stop. Fix reader or map name.<br/>Never guess."] --> D
    E -- yes --> F["POST to loader API (X-News-Key)<br/>results/ingest · seat-matrix/ingest ·<br/>state-merit/ingest · fees/import"]
    F --> G["Portal matches college names<br/>(name memory → clean names)"]
    G --> H{"Unmatched MD/MS rows?"}
    H -- yes --> H2["/admin/pg/name-memory → confirm<br/>(back-fills the rows)"] --> I
    H -- no --> I["snapshot.py after_MMDD → diff<br/>explain every VANISHED/DROPPED line"]
    I --> J["Site refresh: site_refresh.py fires on live<br/>(staging loads: wait 5 min cache)"]
    J --> K["Result day extras: closing-rank Excel,<br/>calendar/notice update, news draft,<br/>brief the website team"]
```

**Golden rules for every load**
1. Each reader **stops on anything it doesn't recognise**. Never "make it fit".
2. **Totals must equal the PDF's printed totals.** For results, status counts (fresh/upgraded/retained) must equal
   the PDF's remark counts.
3. **No candidate names** are stored or printed. Roll numbers are dropped from results.
4. The label follows the authority's own wording (provisional / final / revised). When an authority declares a
   round final, re-post it as `final`, which is routine.
5. A later-round list is **added as its own body/round**, never replacing Round 1.
6. Loading routine official data needs no permission. Pushing code does.

---

## 1. College master — the single source of truth

**What & why.** One row per real college. Every file (2025 cut-offs, 2026 seat matrices, results, merit lists,
fees) maps back to one master id, so a college is never split across spellings. This was a founder decision on
2026-11-02.

```mermaid
flowchart LR
    WB[College DB workbook] -->|upload| M[(pg_college_master<br/>kind medical / dnb / merged)]
    MATCH[Matching list] -->|upload| AL[(pg_college_alias<br/>canonical / cutoff / former / variant)]
    M --> CO[(pg_college_course)]
    NM[(pg_name_memory<br/>raw spelling → standard name)] --> CN[clean_names.lookup_fn]
    AL --> CN
    M --> CN
    CN --> APIS["APIs add college_id + college_clean<br/>to results, cut-offs, seat matrix, predictor,<br/>fees, choice items, rankings, My Allotments"]
```

- **Code:**
  - `pg_admin/data/college_master_tables.py`.
  - `pg_admin/routes/college_master_admin.py` (uploads run in a background thread, `_dup_groups`).
  - `pg_admin/routes/college_merge.py`: pair finder, merge, undo, rename, add one college.
  - `pg_admin/data/clean_names.py`: `lookup_fn`, `search_clause`, `keys_for_id`.
  - `pg_admin/data/name_history.py`.
  - `pg_admin/name_memory.py`: `resolve`, `confirm`, `seed`, `rematch_pending`.
- **Admin:**
  - `/admin/pg/college-master`: the importer. **Always upload the workbook first, then the matching list.**
    Re-uploading rebuilds masters and cut-off aliases and **would undo merges**.
  - `/admin/pg/college-database` (+ `/<id>`, `/<id>/edit`, `/<id>/name-history`, `/name-history.xlsx`).
  - `/admin/pg/college-merge`: pairs, "2 cut-off spellings", rename, add.
  - `/admin/pg/college-dupes`: the old tool. Its "merge all" **deletes rows. Don't use it.**
  - `/admin/pg/name-memory` (+ `/confirm`): the Name Matching queue. Its "DNB-only hospitals" tab exists on
    purpose.
- **Website APIs:** `/api/pg/pg-colleges` (+ `/facets`, `/<id>`), `/api/pg/college-lookup?q=` (MBBS-college
  picker), `/api/pg/college-favorites` (GET/POST, DELETE `/<master_id>`).
- **Tables:** `pg_college_master`, `pg_college_course`, `pg_college_alias`, `pg_college_import_log`,
  `pg_college_merge_log`, `pg_college_pair_decision`, `pg_name_memory`, `pg_college_favorites`. The older
  `pg_colleges` and `pg_favorites` are the first college table.
- **Rules / gotchas**
  - A merge moves aliases, courses, favourites and choice items, and hides the duplicate as `kind='merged'`. It
    never deletes. **2025 `pg_cutoffs` rows are never edited.**
  - Renames keep the old name as a `former` alias.
  - `clean_names` is **medical-first**: medical own names → medical aliases → DNB own names → DNB aliases. Before
    2026-11-30, DNB hospital names were shadowing medical colleges.
  - **DNB hospital names stay exactly as printed.** No DNB matching for now.
  - Confirming an empty course for a DNB spelling blanks those rows' course. DNB/NBEMS course spellings sit in
    review **on purpose**.
  - After every results load: **MD/MS rows with blank institute must be 0** before you call the load done.
- **History:**
  - 2026-09-18 unified master (997 medical + 1,310 DNB).
  - 2026-09-23 dupes tool.
  - 2026-11-02 single-source decision.
  - 2026-11-27 merge tool + 212 clean names.
  - 2026-11-29/30 clean-name display + search + name history.

## 2. 2025 cut-offs & the rank bridge ("both ranks")

**What & why.** `pg_cutoffs` holds 2025 closing ranks per college × course × quota × category, round by round, plus
stipend/bond/penalty and the 2025 fee. It powers the predictor, cut-off explorer, stipend/fees pages and the
2025-vs-2026 analysis.

- **Upload:** `/admin/pg/predictor` (.xlsx, `predictor_admin.py`). A re-upload **deletes that year only**, then
  inserts. College ids stay stable, and nothing references cut-off row ids.
- **Live file:** "GooCampus NEET PG 2025 — MASTER Corrected v3": **37,220 rows**, DNB removed, fee fixes. The
  read-only fingerprint check is `/admin/pg/college-master/cutoff-audit`.
- **Clinical / non-clinical:** `pg_admin/data/specialty_groups.py` + `specialty_sheet.json` (the founder's sheet).
  The order of authority is admin override > sheet > file > name rules. Admin: `/admin/pg/specialty-groups`.
- **Rank bridge** (`pg_admin/data/rank_bridge.py`): **founder rule (2026-11-01) — All-India rank first, state rank
  underneath; a state rank alone is labelled "(state rank)".** Comparisons always use the All-India rank.
  - Tamil Nadu's 2025 cut-offs are state merit ranks. They were converted to AIR through TN merit lists + the
    NBEMS master result. The new columns are `r1_ai…stray_ai`, `closing_ai` and `rank_basis`; the originals
    are untouched.
  - Fill / re-fill: `POST /api/pg/rank-bridge/fill` (X-News-Key). **Re-run after any cut-off re-upload.**
  - Helpers: `present()`, `ai_sql()`, `present_seat_rows()`.
- **NBEMS master result:** `pg_neet_result` (2025 + 2026; roll, AIR, score, no names). Loaded with
  `POST /api/pg/neet-result/ingest`; check with `GET /api/pg/neet-result/status`.
- **State merit lists:** `pg_state_merit` (+ `_source`) give roll → AIR + state rank. Loaded with
  `POST /api/pg/state-merit/ingest`. Every printed AIR is checked against NBEMS. Readers: `tools/merit_lists/`.
- **Rule:** lists without ranks are cross-matched in memory (name + roll/application no.) against the lists we
  hold. Only ranks/roll/category/quota are stored, and ambiguous rows are skipped.

## 3. College Predictor, Cut-off Explorer, Stipend & Fees pages

| Website feature | API | Notes |
|---|---|---|
| College Predictor | `/api/pg/predictor`, `/filters`, `/courses` (`?all=1` full list) | needs NEET rank; `branch=clinical\|non_clinical\|para_clinical\|pre_clinical` optional — absent = old query byte-for-byte |
| Cut-off Explorer | `/api/pg/cutoff-explorer`, `/facets`, `/summary` (`api_choice.py`) | shows PG-Diploma/MCh/MPH too |
| Stipend · Bond · Penalty | `/api/pg/stipend`, `/stipend/<id>` | split by degree family |
| College Fees | `/api/pg/fees`, `/fees/facets`, `/fees/<id>` | one "Annual fees" column + year tag |
| College search everywhere | `smart_name_clause()` in `api.py` | spacing/punctuation-insensitive, word-AND |

- **`HIDE_DNB = True`** (`api.py`): DNB is hidden from the predictor, explorer, choice lists, fees and stipend.
- **Predictor ordering fix (2026-09-24):** reachable seats are sorted first, so the 2,000-row cap never truncates
  them.
- **Performance:** fee queries use `SET LOCAL enable_nestloop = off`, plus a per-worker 15-min cache warmed after
  start (`api_college.warm_fee_cache`). Every public GET has `statement_timeout = 25 s`.
- **Admin diagnostics:** `/admin/pg/diag/predictor`, `/admin/pg/diag/branch-check`, `/admin/pg/diag/speed`,
  `/admin/pg/college-stipend`, `/admin/pg/college-fees`.

## 4. 2026 seat matrices (MCC + states)

**What & why.** Each authority's official seat matrix is stored **exactly as published**, one "body" per
authority/list. Rows are also "bridged" to last year's cut-off for choice tools.

```mermaid
flowchart LR
    R1["Round 1 matrix<br/>superseded=0<br/>&quot;&lt;State&gt; — State Counselling&quot;"] --> C1[Seat Matrix page, Desk, rankings, fees]
    R2["Round 2 / 3 vacancy list<br/>superseded=2, round_no N,<br/>list_type vacancy | additional"] --> C2["Seats left after round N-1<br/>+ round summary"]
    OLD["Replaced / wrong body<br/>superseded=1 (hidden, kept)"]
```

- **Code:** `pg_admin/data/seat_matrix_tables.py`, `routes/seat_matrix_ingest.py`, `routes/api_seat_matrix.py`
  (`_round_summaries`), `routes/seat_matrix_admin.py`; readers in `tools/seat_matrix/` (`common.py`: `grids()`,
  `build()` bridge).
- **Loader APIs (X-News-Key):**
  - `POST /api/pg/seat-matrix/ingest`: replaces that body. It takes `public_note`.
  - `POST /api/pg/seat-matrix/source`: label, sort order, superseded, `previous{}` backfill.
  - `POST /api/pg/seat-matrix/file-to-authority`.
- **Website APIs:** `/api/pg/seat-matrix`, `/facets` (rounds, summary, change), `/pdf` (locked, see file lock).
- **Admin:** `/admin/pg/seat-matrix` (upload/browse).
- **Tables:** `pg_seat_matrix`, `pg_seat_matrix_source` (with `prev_*` "what changed" columns).
- **Rules:**
  - **Display = the file exactly.** Bridge fields (`cutoff_*`, `cr_r1…`, `has_cutoff`, `new_reason`) are for
    choice tools only.
  - **Body names are keys** used by rankings, Desk, fees and lists. **Never rename a body.** Use the `label`.
  - Load only **clear vacancy** lists. **Never load MCC "virtual vacancy"** (founder 2026-12-01).
  - "All India MCC" (63,177) is NMC's national matrix, so it is hidden. MCC = AIQ + CIQ + Deemed (+ DNB body).
  - DNB bodies are information only. They never feed the predictor, lists, rankings or analysis.
  - Big ingests can exceed 300 s. Check the source before retrying.
  - Per-line "seats left" is unreliable for states. Results "seats left after Round N" = the authority's
    **official Round N+1 vacancy list** (`results_api._next_list_rows`). It is skipped for added-seats-only
    lists (`NEXT_LIST_NOT_LEFTOVER = ('acpmec','ntruhs')`).

## 5. 2026-27 fees + the fee cross-check rule

- **Store:** `pg_fees` (`pg_admin/data/fees.py`: `attach`, `present` → `fee_label` / `fee_info`, `source_sql`).
  - Fees are attached to the predictor, explorer, choice lists/PDF, Desk, seat matrix, results and College Fees.
  - Statuses include `upto` ("up to ₹X", `fee_is_max`).
  - Where no 2026-27 fee exists, the **2025 fee shows, labelled "2025"**.
- **Load/check (X-News-Key):** `POST /api/pg/fees/import` (replaces that authority) and `GET /api/pg/fees/store`.
- **Coverage (2026-12-10):** 18,143 lines, 20 authorities.
- **The cross-check rule (founder, 2026-11-11/12/16)**:
  1. Cross-match every fee across **all** stored docs for that authority: fee structure/GOs, seat matrix, every
     allotment list.
  2. **An amount printed in an allotment list is final.** It beats the GO and the fee list because it comes later.
  3. A figure printed in an official fee document is shown **as printed**, even if it looks low or odd. Hold a fee
     back only when two official documents contradict each other. Then flag it for the founder.
  4. Fee = tuition per year, in ₹. US$ is converted at the stated rate (₹93.93 used in 2026), with $ in the note.
     DNB = ₹75,000 tuition. A with-bond fee is the main figure. Rajasthan shows the full first-year academic fee.
     A scholarship = the printed fee + a note.
  5. Each authority goes cross-check sheet → founder reviews conflicts → `fees/import` → brief the website.
     **Re-run after each new round.**
  6. **Fee amounts never appear in public news, headings or calendar labels.** Fees are login-only.

## 6. Name matching for results & seat matrices

- Order: name memory → exact (also on comma prefixes) → workbook alias → weighted-word fuzzy (auto only ≥ 0.86 and
  ≥ 0.12 ahead) → review queue.
- Decisions on `/admin/pg/name-memory` are permanent and back-fill `pg_results`.
- The seed endpoint `POST /api/pg/name-memory/seed` re-matches and back-fills.

## 7. Results per round & My Allotments

**What & why.** Every published allotment list, per authority per round, drives:
- the website results pages (`/neet-pg-result-2026/<state>/<round>`, dashboard results);
- "2025 vs 2026 Result Analysis" (closing ranks, trends, New in 2026);
- seats left;
- My Allotments, plus the admin and Desk allotment views.

```mermaid
flowchart TD
    P[Allotment PDF] --> R["Reader tools/results/&lt;state&gt;[_r2].py<br/>(drops names/roll, maps quota/category<br/>to 2025 spellings)"]
    R --> I["POST /api/pg/results/ingest<br/>start → append (3–4k rows) → finish"]
    I --> T[(pg_results + pg_results_source)]
    T --> A1["/api/pg/results, /rounds, /facets, /rank"]
    T --> A2["/results/cutoffs, /trends, /colleges, /leftover"]
    T --> MA["allotments.for_users → /api/pg/my/allotments<br/>+ Registered Doctors capsules + Desk"]
```

- **Code:** `pg_admin/data/results_tables.py`, `pg_admin/routes/results_api.py`, `pg_admin/allotments.py`,
  `pg_admin/routes/allotments_api.py`; readers in `tools/results/` (`mcc.py`, `mcc_r2.py`, one per state);
  closing-rank Excel in `tools/results/cutoff_excel.py`.
- **Loader APIs (X-News-Key):**
  - `/api/pg/results/ingest`. Pass `revised: true` for a re-published corrected list.
  - `/api/pg/results/notice`: a round's notice line, e.g. a court hold.
  - `/api/pg/results/reclassify` (dry_run), `/api/pg/results/status`, `/api/pg/announce`.
- **Admin:** `/admin/pg/result-rounds` (notice lines), `/admin/pg/name-memory`.
- **Rounds:**
  - Ingest replaces by authority + year + round, so a final list replaces its own provisional only.
  - Side lists such as "Round 1 (PwD)", "(In-service)", "(Management Quota)" and "(All India seats)" are their
    own rounds and sort after the main list.
  - Round 2+ rows carry `round_status` fresh | upgraded | retained + `prev_*`. **Retained rows never count in
    closing ranks or seats taken** (`NOT_RETAINED`).
- **Ranks:**
  - `rank` = the list's own rank (state merit for states).
  - `rank_ai` = All-India rank (NULL for MCC, where rank is AIR).
  - Comparisons use `COALESCE(rank_ai, rank)`. Every comparison is **same authority** (MCC↔MCC, state↔same state).
- **"New in 2026"** = colleges in **no** authority's 2025 cut-offs. A new course or quota at an old college stays
  in the main table.
- **DNB / NBEMS post-MBBS diplomas** are `section dnb`, hidden from MD/MS analysis and shown in the DNB tab.
- **My Allotments** (`pg_admin/allotments.py`):
  - Matched on the doctor's **All-India rank only** (`pg_users.neet_pg_rank`) against MCC rank / state `rank_ai`.
    This has been the founder rule since 2026-11-09.
  - Marks go in `pg_allotment_marks` (confirmed | not_me).
  - The doctor confirms rank + score + home-state rank once, then gets **one** self-correction. After that only
    the team can change them (`/api/pg/my/rank-confirm`, `/my/rank-prompt`, `/my/allotment-not-me`; Desk
    `/api/pg/desk/doctors/<id>/allotments` + `/allotment-mark`; admin `/admin/pg/users/<id>/allotment-mark`).
- **Paid gating:** "Open at my rank" + "Seats left" are paid. Results, closing ranks and trends are free with login.
- **Gotchas:**
  - Ingest of very big lists must be chunked. One 28k-row call 502'd.
  - **Never put DDL on a request path.** The 2026-11-17 outage came from `ALTER TABLE pg_results` running on
    every results request. Ensures now run once per process with `lock_timeout`.

## 8. DNB closing ranks (information only)

- Closing ranks: `/api/pg/results/cutoffs?program=dnb`, per hospital (as printed) × course × quota × category, no
  2025 comparison.
- Seats left: `/api/pg/results/leftover?program=dnb`, the DNB lines of the official next-round vacancy list.
- Website: `/dashboard/dnb-closing-ranks` (live 2026-12-02).
- **Never** used in the predictor, lists, rankings or analysis.

## 9. College Rankings 2026 (data-driven tiers)

- **What:** per authority (MCC + every state with a 2026 matrix), separate lists for Government, Private,
  Management and NRI. **Management and NRI are always separate.** Tiers are Top 30% / Good 35% / Average 35%.
- **Engine (live 2026-11-28/29):** `pg_admin/data/rank_engine.py` + `routes/rankings_v2.py`, wired into
  `rankings.py` (MCC) and `state_rankings.py`.
  - Demand = government seats, general merit. Closing rank = highest rank seated by end of Round 2.
  - 2025 + 2026 are weighted equally. Course-against-course comparison, with clinical counted ×2.
  - Colleges with 1–2 courses go to a separate `specialist` group. A college with no seat in the chosen category
    is `not_ranked` and listed last.
- **Team overrides win:** Desk tiers in `pg_college_tiers` (`list_key` e.g. `st:<authority>:<list>`).
  Admin page: `/admin/pg/college-tiers`.
- **APIs:** `/api/pg/rankings?authority=&list=&category=`, `/rankings/pdf`, `/rankings/xlsx`; Desk
  `/api/pg/desk/tiers`, `/api/pg/desk/rankings/email`.
- **Do not confuse** with "GooCampus Recommended Colleges" (Desk-only judgement lists, see
  [desk-events-mentors](desk-events-mentors.md)).

## Data-quality checks

- **System Health** `/admin/health` → "GooCampus.in — Data quality": course names vs the approved list, stored
  seat-matrix totals vs rows, blank/0-seat lines, unlinked seat lines, duplicate catalogue lines.
- **Staging-only audit:** `GET /api/pg/news-inbox/seatmatrix-dump?audit=sm|results&auth=|rankings&auth=|misc`
  (X-News-Key). **Never promote this route to main.** Each part must finish under ~30 s.
- **Mac:** `snapshot.py`, `audit_results.py`, `verify_all.py` ([mac-routines](mac-routines.md)).

## Dated history (this area)

- 2026-08-12 college DB + predictor.
- 2026-09-18/23 master + dupes + fees explorer.
- 2026-10-07/08 clinical filter, HIDE_DNB, re-upload of corrected cut-offs.
- 2026-10-15/21 MCC final matrix + rankings.
- 2026-10-23 → 11-03 state matrices.
- 2026-10-24 results + name memory.
- 2026-10-30 rank bridge.
- 2026-11-01 TN conversion.
- 2026-11-09 AIR-only matching.
- 2026-11-12 → 12-10 fee store.
- 2026-11-17 Round 2 support (+ DDL outage).
- 2026-11-26/30 seats-left rules.
- 2026-11-27/30 merges + clean names.
- 2026-11-28 new rankings engine.
- 2026-12-02 DNB closing ranks.
- 2026-12-10 J&K spelling fix + `no_2025_data` states.
