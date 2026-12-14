# Counselling result importers (Mac-side)

Each authority publishes its seat-allotment result as a PDF (one line per allotted seat). A reader here turns it
into rows and posts them with `POST /api/pg/results/ingest` (X-News-Key) — one call per authority + round:

    {authority_code, year, round, round_order, status: provisional|final, title, published_on,
     source_file_name, pdf_name, pdf_b64, notes, rows:[{sno, rank, quota_raw, quota, institute_raw,
     course_raw, course, section, allotted_category, allotted_category_raw, candidate_category, remarks}]}

- **Rounds are separate.** A final list replaces the provisional list of the SAME round only (the source row keeps
  `prev_status` / `prev_row_count`). Round 2, mop-up, stray are new rounds with a higher `round_order`.
- **College names** are NOT mapped here: the portal resolves `institute_raw` through the name memory
  (`pg_admin/name_memory.py`, table `pg_name_memory`) — seat-matrix matches, college-workbook aliases, exact names,
  then a clear-winner similarity match. Unsure names wait on **/admin/pg/name-memory** until the team picks the
  college; the choice is remembered for every future file from any authority and back-fills imported results.
- **Course names** are mapped by the reader (checked against `pg_admin/data/specialty_sheet.json`) and taught to the
  memory. DNB courses / the DNB quota are kept as published with `section: dnb` (hidden from doctors, HIDE_DNB) and are
  not put through college matching.
- **Quota / category** use the 2025 cut-off spellings (`All India Quota`, `Management/Paid Seats Quota`, `NRI Quota`,
  `OPEN`, `OBC PwD` …) so 2026 closing ranks line up with the 2025 closing rank of the same round.

## MCC (`mcc.py`)
    /usr/bin/python3 tools/results/mcc.py <result.pdf> <out.json> [--cache <raw.json>]
Checks the serial numbers run 1..N with none missing and stops on any quota / category / course it doesn't know.
2026 Round 1 provisional (23.10.2026): 28,723 seats — 19,518 MD/MS, 138 Diploma, 9,067 DNB quota.

## Madhya Pradesh (`madhya_pradesh.py`)
    /usr/bin/python3 tools/results/madhya_pradesh.py <allotment.pdf> <opening_closing.pdf> <out.json>
DME MP publishes one line per **candidate** (allotted or `NOT ALLOTTED`) plus a separate "Opening Closing" PDF.
- **No personal data:** roll numbers and names are dropped as each line is read; the gender letter is cut off the
  eligible category (`IN_OBC/X/F` → `candidate_category: IN_OBC/X`); `remarks` = candidate type (`Open (INST)` …).
- `NOT ALLOTTED` lines are counted and skipped; S.NO must run 1..N and allotted + not allotted = N.
- **Ranks:** `rank` = State Common Merit Rank (My Allotments matches a doctor's `home_state_rank` against it);
  the NEET PG All-India rank goes in `rank_ai` (not stored by the ingest yet). The 2025 MP cut-offs hold
  **All-India** ranks, so a closing-rank comparison needs `rank_ai`, not `rank`.
- **Quota** = institute type + allotted-category prefix, in 2025 MP spellings: Govt `INST/` → Institutional Quota,
  Govt `IN_` → Government Quota-Inservice, Private `INST/` → Institutional Quota, Private `NON_INST/` → Private
  Quota, Private `IN_` → Private Quota-Inservice, `INST/UR/NRI/OP` → NRI Quota. **Category** = the rest
  (`INST/UR/X/OP` → `UR/X/OP`, `IN_SC/X/OP` stays). Anything else stops the run.
- **Courses:** MD/MS → approved names (checked against `specialty_sheet.json`); `POST MBBS PG DIP` → section
  `diploma`, `POST MBBS DNB` → section `dnb`, both with the MP seat-matrix names (`DNB - Paediatrics (Post-MBBS)`).
- **Cross-check:** every institute × course × subject × allotted category × MBBS-from-MP group must equal the
  official ALLOTTED COUNT, opening/closing AI rank and opening/closing state rank, and the counts must add up to
  the allotted lines — else it stops.
2026 Round 1 provisional (29.10.2026): 3,972 lines — 1,110 allotted (1,099 MD/MS, 10 Diploma, 1 DNB), 2,862 not
allotted; 893/893 opening-closing groups match.

### Madhya Pradesh Round 2+ (`madhya_pradesh_r2.py`)
    /usr/bin/python3 tools/results/madhya_pradesh_r2.py <allotment.pdf> <opening_closing.pdf> <out.json> [--prev <Round 1 rows.json>] [--round 2] [--status provisional|final]
26 columns: candidate details + FIRST ROUND seat (6 cols) + SECOND ROUND seat (6 cols) + STATUS + NEED TO REPORT.
`FRESH ALLOTTED` → fresh, `UPGRADED FROM FIRST ROUND` → upgraded (Round 1 seat in `prev_*`), `NOT UPGRADED` → retained
(seat = Round 1 seat, category printed, report NO). Course codes `POSTDIP` / `POSTDNB`; cells wrap mid-word
(`NON INST/`, `OTORHINOLARYNGOLOG Y`) → one spelling per value (Round 1 spellings from `--prev` win). The opening/closing
PDF lists only fresh + upgraded seats; every group must match (count, opening/closing AI + state rank). Outputs the
full ingest body (authority, round, status, title, published_on). `--prev` = staging dump of the loaded Round 1
(`~/goocampus-news/routine/getres.py dme_mp "Round 1" …`; diploma/DNB rows are not in that dump).
2026 Round 2 provisional (10.12.2026): 2,424 lines — 1,103 held (fresh 647 / upgraded 259 / retained 197; 1,093 MD/MS,
9 Diploma, 1 DNB), 1,321 not allotted; 694/694 opening-closing groups match (906 = fresh + upgraded).

## Rajasthan (`rajasthan.py`)
    /usr/bin/python3 tools/results/rajasthan.py <allotment.pdf> <out.json> [--merit <ruhs_state_merit.json>] [--nbems <neet2026.json>]
RUHS / SMS Medical College publishes notice pages + one line per **allotted** candidate (no not-allotted lines).
Round, status (Indicative/Provisional → `provisional`, Final → `final`) and date are read from the notice.
- **No personal data:** Reg ID, NEET roll no, name, gender and domicile are dropped as each line is read (the roll is
  held in memory only for the `--nbems` check).
- **Ranks:** `rank` = State Merit Rank, `rank_ai` = the printed All India Rank (2025 RJ cut-offs are All-India ranks).
  `--merit` checks every (state rank, AI rank) pair against the loaded RUHS state merit list, `--nbems` checks the
  AI rank against NBEMS by roll.
- **Quota** = the seat type in brackets after the college + Service Status, in 2025 RJ spellings: `Government` /
  `State` / `AI` / `Management` × `In-Service` / `Non-Service` → `Government Quota-In Service`, `All India Quota-Non
  Service` …; Post-MBBS Diplomas (printed `Government (In-Service)`) → `Diploma Quota-In Service`; Post-MBBS DNB →
  `DNB Quota-In Service` (new, section `dnb`). **Category** `General`→`GEN`, `OBC NCL`→`OBC-NCL`, `MBC NCL`→`MBC-NCL`,
  SC ST EWS. `candidate_category` = "Additional Category (Filled)" (`STA` / `PwBD`, the candidate's claim).
- A college printed without its "(Seat Type)" stops the run unless it is in `SEAT_MISSING` (hand-checked, keyed by
  S.No + college + course; reported in `checks.seat_type_inferred`).
2026 Round 1 indicative (31.10.2026): 1,366 allotted (1,269 MD/MS, 95 Diploma, 2 DNB), 46 colleges; S.No 1297 seat
type not printed → AI inferred; AI rank matches the merit list and NBEMS for 1,366/1,366.

## Goa (`goa.py`)
    /usr/bin/python3 tools/results/goa.py <allotment.pdf> <out.json> [--seat-matrix <Goa seat rows.json>] [--nbems <neet2026.json>]
DTE Goa publishes the whole merit list (Goa Medical College only) under GROUP headings, with the allotted programme
code or blank / `OCNA` (no seat — counted and skipped). Reg no and name are dropped as each line is read.
- `rank` = MERIT NO., `rank_ai` = printed NEET PG RANK; quota `Government Quota` (page 2 "state quota seats").
- **The seat category is not printed** (the colour key only colours the candidate's own category cell), so
  `allotted_category` = the candidate's CATEGORY 2 (`-` → GEN, PwD → DR-GEN as in 2025; EWS new) and
  `allotted_category_raw` is empty. `--seat-matrix` walks the 2026 seat matrix in merit order and lists where a
  candidate would sit on another category's seat (`checks.seat_matrix_walk`).
- Checks: merit numbers 1..N, NEET rank never drops within a group, allotted per programme = page-2 seats, total = TOTAL.
2026 Round 1 (31.10.2026, PDF date): 161 lines — 72 allotted (all MD/MS), 37 OCNA, 52 blank; seat-matrix walk
agrees on 68/72 (3 GEN candidates on de-reserved EWS seats, 1 knock-on in Psychiatry).

## Tamil Nadu (`tamil_nadu.py`)
    /usr/bin/python3 tools/results/tamil_nadu.py <pwd_allotment.pdf> <out.json> --bridge <dmer_tn_gq.json>
Reads the Government Quota **PwD** provisional allotment list (SNO, GRANK, ARNO, NAME, COMMUNITY, SERVICE, T.MARK,
ALLOTTED TO = "GQ - course" + college). ARNO and NAME are never read. Stored as its own round, `Round 1 (PwD)`, so
the main Round 1 list doesn't replace it.
- `rank` = GRANK; `rank_ai` is not printed — looked up by GRANK in the loaded TN GQ merit list; 'nA' addendum ranks
  share rank n there, so the line with the same COMMUNITY and total marks is taken (none / two → stop).
- Quota `GQ` → `Government Quota`; seat category not printed → `allotted_category: PwD`, `candidate_category` =
  community + ` PwD` (`OC PwD`, `MBC&DNC PwD` …), `remarks` = `Service` for in-service candidates.
- NB: the 2025 TN cut-offs hold **TN merit ranks** (GRANK), not All-India ranks.
2026 Round 1 PwD provisional (31.10.2026): 12 allotted (all MD/MS, 6 colleges); rank_ai 12/12 (all GRANKs unique).

## Tamil Nadu main lists (`tamil_nadu_r1.py`)
    /usr/bin/python3 tools/results/tamil_nadu_r1.py <gq.pdf> <mq.pdf> <out.json> --gq-bridge <dmer_tn_gq.json> --mq-bridge <dmer_tn_mq.json> [--seat-matrix <TN seat-matrix dump.json>]
The Government Quota and Management Quota "Provisional List of Candidates allotted" PDFs go in **one** body, round
`Round 1` (round_order 1): the ingest replaces a whole authority + round, so two posts would wipe each other. The PwD
list stays its own round (`Round 1 (PwD)`, tamil_nadu.py); its candidates are not in these lists. APP. NO and NAME are
never read. `rank` = each list's GRANK (GQ merit rank / MQ merit rank; `nA` → n, text in `remarks`), `rank_ai` from the
GQ / MQ merit list by GRANK (GQ: community + total marks must agree; MQ: total marks, rank-898 tie with the 898A
addendum line settled in `MQ_TIES`; MQ SNO 199 prints GRANK `0` → no rank / rank_ai).
- Quota / category (2025 TN spellings): GQ → `Government Quota` / `Government Quota-Service` (SERVICE column) /
  `CMC 20% Quota` (CATEGORY `CMC 20%`), category = COMMUNITY (seat category not printed; 2025 is filed by community).
  MQ CATEGORY → `Management Quota`/`OPEN`, `NRI Quota`/`NRI`, `Management Quota-Minority`/`Telugu|Malayalam|Christian
  Minority`, CMC only: `CMC 50% Quota`/`CMC-General Merit|CMC-Service|CMC-Minority Network|CMC-Institutional Preference`.
- `institute` = the 2026 TN seat-matrix name (table shared with tools/seat_matrix/tamil_nadu.py). `--seat-matrix` checks
  every college × course × quota (× category for minority / CMC 50%) is within the matrix.
- NB My Allotments matches `home_state_rank` against every dmer_tn `rank`, so MQ/NRI rows (MQ GRANK) can collide with
  GQ ranks — `quota_raw` (`GQ` / `MQ` / `NRI`) tells them apart.
2026 Round 1 provisional (05.11.2026): 1,877 allotted — GQ 1,409 (856 Government, 503 Service, 50 CMC 20%), MQ 468
(176 Management, 127 CMC 50%, 102 NRI, 63 Minority); 1,862 MD/MS + 15 Diploma; 48 colleges, 567 college × course
groups all within the matrix; rank_ai 1,876/1,877.

## Gujarat (`gujarat.py`)
    /usr/bin/python3 tools/results/gujarat.py <meritwise.pdf> <institutewise.pdf> <last_merit.pdf> <out.json> [--bridge <acpmec merit list.json>]
ACPPGMEC publishes three PDFs per round: **Meritwise** allotment list (main source, one line per allotted seat),
**Institute Wise** list (same seats grouped by college — gives the printed college NAME) and **Last Merit** (closing
merit per college × branch × quota block × category). Authority `acpmec`.
- **No personal data:** student name, User ID, the gender flag and (institute-wise) pass college are dropped as each line
  is read. Cells are read as PDF spans by column position (some cells are clipped: `NAMOME` = NAMOMED, `NService-n` =
  `INService-n`; both repaired and recorded in checks).
- **Ranks:** `rank` = MERITNO (state merit; half numbers like `256.5` are PwD candidates inserted later → floor, exact
  number in `remarks`), `rank_ai` = the printed **AIQ Rank** (NEET PG AIR). `--bridge` checks every (merit, AIR) pair
  against the loaded general merit list.
- **Quota** (2025 Gujarat spellings): GQ → `Government Quota`, UQ → `Institutional Quota`, IQ →
  `Government Quota-Inservice`, MQ → `Management Quota`, NQ → `NRI Quota` (`quota_raw` = the code). **Category** =
  ADM Cat: `OP SE EW SC ST` (+ `-PH`, e.g. `SEPH` → `SE-PH`), `MQ`, `NRI`. `remarks` also carries Adm Type Merit
  (`GU-3.0` university merit for UQ, `INService-1.0`, `NRI-…`).
- **Courses:** same branch map as `tools/seat_matrix/gujarat.py`; Diplomas → section `diploma`; `<Branch> (DNB)` →
  `DNB - <Branch>`, section `dnb`. `institute_raw` = the college name printed in the institute-wise list for the code.
- **Cross-checks (stop on failure):** SR 1..N; every meritwise line equals an institute-wise line (college × course ×
  quota × category × merit × AIR × candidate category × Adm Type Merit), so all institute × course × quota × category
  counts agree; every printed Last Merit group equals our highest merit in that group — Government OPEN + Management =
  MERITNO, Government EWS/SC/ST/SE = Cat Merit, Institutional / Inservice / NRI = the Adm Type Merit number; the `PWD`
  lines (Government PwD merit, not printed in the allotment lists) are checked for presence and order; 99999 = seat
  conversion.
2026 Round 1 provisional (31.10.2026): 2,329 seats — 2,319 MD/MS, 9 Diploma, 1 DNB; GQ 1,542 · UQ 489 · MQ 253 ·
NQ 37 · IQ 8; institute-wise 2,329/2,329 lines (1,785 groups) match; Last Merit 1,777/1,777 printed groups match
(8 one-seat groups are not printed there); rank_ai 2,329/2,329 printed, all pairs found in the merit list.

## Chhattisgarh (`chhattisgarh.py`)
    /usr/bin/python3 tools/results/chhattisgarh.py <allotment.pdf> <out.json> [--nbems neet2026.json] [--merit dme_cg merit.json] [--matrix cg seat matrix out.json]
DME CG prints one table line per allotted seat (no names): SN, roll no, candidate category, PH, institute, program,
preference, quota, allotted category, allotted / candidate gender, All India NEET Rank, State Rank, scores, candidature
type. Authority `dme_cg`.
- **No personal data:** the roll number is used in memory only (`--nbems` / `--merit` check the printed AIR and state
  rank against the NBEMS result and the loaded CG merit list by roll) and dropped; candidate gender dropped.
- **Ranks:** `rank` = State Rank, `rank_ai` = All India NEET Rank (both printed).
- **Quota:** the 2025 CG cut-offs are filed by **candidature** (`Government Quota-MBBS Passout / -Domicile /
  -Non-Domicile / -Inservice`), so `quota` comes from the Candidature Type column; the printed seat quota (`State
  Institutional Quota` / `State Open Quota`) is `quota_raw`, the candidature text is `remarks`.
- **Category:** `UR-NC` → `UR`, `UR-Female` → `UR-F` (2025 spelling; allotted gender must agree); PH = Y → `-PwD`.
- **Checks:** SN 1..N, roll numbers in the page text = table lines read, reserved seats only to that category,
  `--matrix`: allotted per college × course ≤ the state seats of the seat matrix. No totals are printed.
2026 Round 1 provisional (PDF dated 31.10.2026): 278 seats, all MD/MS, 10 colleges (223 Institutional, 55 Open);
AIR + state rank 278/278 printed and verified (NBEMS 278/278, merit list 278/278); 110 groups within the matrix.

## Puducherry (`puducherry.py`)
    /usr/bin/python3 tools/results/puducherry.py <allotment.pdf> <out.json> --gq-merit centac_gq_final.json --mq-merit centac_mq_final.json
    /usr/bin/python3 tools/results/puducherry.py <admitted.pdf> <out.json> --admitted --bridge <r1_rows.json>,<r2_rows.json>
CENTAC allotment lists (one section per quota × college; SL NO, APP NO, NAME, ROLL, score, AIR, applied / allotted category,
branch, status — APP NO, NAME, ROLL never output). `rank` = CENTAC final merit rank, `rank_ai` = printed AIR. Authority `centac`.
Loaded: Round 1 provisional 278 (13.11), Round 2 provisional 276 (05.12; FRESH 167 / TRANSFER 53 / RETAINED 38 / UPGRADED 18).
**Admitted list** ("PG MEDICAL ADMITTED LIST - ROUND 2", 12.12.2026, inbox 2550): STATUS = round admitted in (FIRST / SECOND);
every row is bridged by AIR + same seat to the loaded Round 1 / Round 2 allotment (rank, round_status, category must agree).
2026: 245 admitted (FIRST 55 = Round 2 RETAINED 37 + category-only UPGRADED 18; SECOND 190 = FRESH 139 + TRANSFER 51); 31
Round 2 allottees not admitted. NOT loaded (the ingest would replace the loaded Round 2 allotment; the Round 1 admitted list
was kept as a document only) — team Excel ~/Downloads/Puducherry_NEET_PG_2026_Round2_Admitted_Closing_Ranks.xlsx.

## Kerala (`kerala.py`)
    /usr/bin/python3 tools/results/kerala.py <allotment.pdf> <out.json> [--merit cee_kerala_state_merit_final.json]
CEE Kerala → cee.kerala.gov.in/pgm2026 → Allotment List → "Phase 1 - Allotment List Provisional"
(`list/allot_p1_provi.pdf`, "First Phase Allotment List (Provisional)"). Phase n = Round n. Authority `cee_kerala`.
One table line per seat: Sl.No, ApplNo (dropped as read), Rank, `CODE- College`, `CC- Course`, candidate category,
allotted category, option no. No names.
- **Ranks:** the printed Rank is the **NEET PG AIR** (every value is an AIR of the Kerala State Merit List; the list runs
  in AIR order) → `rank_ai`. `rank` = Kerala state merit rank looked up by AIR in the loaded final State Merit List.
- **Quota** (not printed) from college type + category, 2025 CEE spellings: government college (Govt. MCs, RCC, Malabar
  Cancer Centre) → `Government Quota`, self-financing → `Private Quota`, AC / MM → `Private Quota - Minority`,
  NR → `NRI Quota`, NC / NM → `NRI Quota - Minority`.
- **Category** as printed (`SM` = state merit, SC ST EZ BH MU LA BX KU EW …); `#` (subject to screening committee) and
  `*` (NRI provisionally allowed) are cut off into `remarks`. `XS` (ex-serviceman) is new in 2026 — kept as `XS`.
- **Checks:** Sl.No 1..N, application numbers in page text = lines read, AIR strictly increasing, state ranks in list
  order, course code + name both known, minority/NRI codes only at self-financing colleges. No totals are printed.
2026 Phase 1 provisional (31.10.2026): 1,082 seats (1,080 MD/MS, 2 Diploma), 30 colleges; rank_ai 1,082/1,082 printed,
state rank 1,082/1,082 from the merit list.

## Punjab (`punjab.py`)
    /usr/bin/python3 tools/results/punjab.py <selection.pdf> <out.json> --merit bfuhs_r1_main.json [--nri bfuhs_r1_nri.json] [--nbems neet2026.json] [--round 1] [--status provisional]
BFUHS Faridkot "Provisional selection list for admission to PG Courses under NEET PG 2026": one 10-column table (M No,
Regn No., NEET PG Rollno, NAME, Category, University, Allotted College, Branch, Quota, Category); no title/date printed
(published_on = PDF creation date). Regn No, name and university are never read into the output; the roll is used in
memory only. `rank` = M No (checked against the Round 1 merit list by roll), `rank_ai` = AIR by roll (merit list,
then NBEMS). NRI lines print no M No → `rank` empty, NRI list position in `remarks`. Private-college quotas map to the
2025 college-specific spellings (DMC = Dayanand + Gian Sagar, CMC, SGRD, Adesh); CMC quota "A" and SGRD's
ultrasonography "Sikh Minority Management Seats" have no 2025 equivalent → kept as new quotas. Post-MBBS DNB → section
dnb; diplomas, DCH/DA/Sports Medicine and Ultrasonography batches → section diploma.
2026 Round 1 provisional (02.11.2026): 578 lines (505 MD/MS, 45 diploma, 28 DNB), 572 merit numbers match the merit list,
578 AIRs match NBEMS.

## Jharkhand (`jharkhand.py`)
    /usr/bin/python3 tools/results/jharkhand.py <allotment.pdf> <out.json> --seat-matrix <jh seat-matrix out.json> [--nbems neet2026.json] [--round "Round 1"] [--round-order 1] [--status provisional]
JCECEB "Provisional Seat Allotment List" of the State Quota PG Medical counselling: one 20-column table (Sl. No., App.
No., Roll No., Name, Gender, D.O.B., Category, Is EWS, Is PWD, DisabilityType, Incentive %, CML Rank, Category / EWS /
PTG / D.Q. Rank, Allotted Institute, Allotted Course, Seat Opted Category, Roster Point). App no, name, gender and DOB
are never read into the output; the roll is used in memory only. Authority `jceceb`. `rank` = CML Rank (state merit),
`rank_ai` = AIR from NBEMS 2026 by roll. No quota is printed: a seat is 'Government Quota-Inservice' when the 2026
seat matrix has ONLY in-service seats for that institute + course, 'Government Quota' when only state seats; a course
with both stops the run. Category = Seat Opted Category (UR ST SC EWS BC-I BC-II UR-PH); in-service incentive % in
`remarks`. Post-MBBS DNB (Sadar Hospital, RINPAS, SNMMCH DNB) → section dnb.
2026 Round 1 provisional (03.11.2026): 110 allotments, 5 in-service, CML 1–303, AIR 1,907–159,060 (110/110 from NBEMS).

## West Bengal (`west_bengal.py`)
    /usr/bin/python3 tools/results/west_bengal.py <result.pdf> <out.json> [--seat-matrix <WB seat rows.json>] [--nbems <neet2026.json>]
WBMCC prints one line per allotted seat: ROUND, ALL INDIA RANK, CHOICE NO., INSTITUTE, COURSE, ALLOTTED QUOTA,
ALLOTTED CATEGORY, CANDIDATE CATEGORY, STATUS — no names or roll numbers. `rank` = `rank_ai` = AIR.
Quota: Open → State Quota, In-service → State Quota-Inservice, Private Management → Management Quota, In-service DNB
→ DNB Quota-Inservice (NBEMS courses, section dnb). Checks: AIR strictly ascending, allotted ≤ seat-matrix seats per
college × course (all quotas together).
2026 Round 1 provisional (published 04.11.2026; PDF dated 3 Nov): 918 allotted (859 MD/MS, 25 Diploma, 34 DNB), 43
institutes, 352 college × course groups within the 1,459-seat matrix.

## Karnataka (`karnataka.py`)
    /usr/bin/python3 tools/results/karnataka.py <allotment.pdf> <out.json> [--seat-matrix <KA seat-matrix dump.json>]
KEA "PG NEET-2026 MEDICAL (MD/MS) PROVISIONAL ROUND SEAT ALLOTMENT": one 8-column table (SL.NO, All India Rank, Course
Code, College, Course Name, Allotted Category, Course fees, Status) — no names or roll numbers; the fee is checked but
not stored. Authority `kea`. `rank` = `rank_ai` = the printed AIR (strictly ascending).
- **Quota** from the seat-type letter of the course code (`M01GC5` = college M01 · seat G · course C5): G → Government
  Quota, P → Private Quota - GMP (GMP/GMPH) / - Open (OPN) / - Minority (ME MEH MM MMH MU MC MA RC1-3), Q → Management
  Quota (MNG), N → NRI Quota; a category outside its seat type stops the run.
- **Category** in the 2025 KEA code spellings (GM, 2AG, 1G, STG; …H = Kalyana Karnataka; P prefix = PwD). KEA's new
  S1-S4 codes = SC-A, SC-B, SC-C, SC-C (20%) — the only order that fits the seat matrix (others overshoot 61-213
  seats) — stored as SC-AG / SC-BH … and `SC-C (20%)G` / `SC-C (20%)H` (no 2025 equivalent).
- `--seat-matrix`: every allotment within its college × course × quota × category seats of the 2026 KEA matrix (strict).
2026 Round 1 provisional (05.11.2026): 3,272 seats (3,266 MD/MS, 6 Diploma, no DNB / in-service lines), 65 colleges;
Government 1,574 (RK 1,307, KK 267) · GMP 577 · Open 443 · Minority 440 · Management 219 · NRI 19; 863 college × course
(2,481 college × course × quota × category) groups all within the matrix.
2026 Round 1 **final** (list dated 07.11.2026; KEA notice of 06.11 says published 06.11) — same reader, same table;
status is read from the page title ("1st ROUND FINAL SEAT ALLOTMENT" → `final`, must agree with `--status` / `--round`
if given): 3,268 seats (3,262 MD/MS, 6 Diploma); Government 1,574 · GMP 577 · Open 443 · Minority 440 · Management 220 ·
NRI 14; 863 / 2,479 groups within the matrix. vs provisional by AIR: 3,267 same rank, +1 / −5 (NRI/Management), 2 seat
changes (NRI → Management).

## Karnataka in-service (`karnataka.py`, `karnataka_inservice_r2.py`) — 2026-12-08
KEA's "PG NEET -2026 MEDICAL (MD/MS) INSERVICE <n> ROUND PROVISIONAL/FINAL SEAT ALLOTMENT" lists (same 8-column table,
government seats only, no names) are their OWN rounds `Round 1 (In-service)` (round_order 1) and `Round 2 (In-service)`
(round_order 2) — same round_order as the main round, like `Round 2 (PwD)` / NTRUHS `Round 2 (In-service)`, so the
website still shows the main round first and the main `Round 1` / `Round 2` are never replaced. Quota `In-service Quota`
(KEA seat-matrix spelling; the 2025 KEA cut-offs have no in-service quota).
    /usr/bin/python3 tools/results/karnataka.py <r1_inservice.pdf> <out.json> --round "Round 1 (In-service)" --round-order 1 --status final
    /usr/bin/python3 tools/results/karnataka_inservice_r2.py <r2_inservice.pdf> <out.json> --prev <r1_inservice out.json> [--seat-matrix a.json,b.json]
`karnataka_inservice_r2.py` reads COLLEGES / COURSES / GOV_ROOT from karnataka.py (ast). Status column: Reported →
retained (must be the Round 1 in-service seat); Allotted → same Round 1 seat = retained (given the seat again, noted in
remarks), another Round 1 in-service seat = upgraded (prev_*), not in Round 1 = fresh. `SCG` (SC printed without the
S1–S4 sub-group, new in this list) is stored as printed. `--seat-matrix` (informational): seats held after the round vs
the In-service Quota rows of the given seat-matrix dumps (SC sub-groups pooled for SCG).
2026 Round 1 in-service FINAL (inbox 2491, 04.12.2026): 53 seats, identical to the provisional (2462) line for line;
25 colleges; GM 38 · 2AG 5 · GMH 4 · 3BG 2 · 1G / 3AG / SC-BG / SC-CG 1 each.
2026 Round 2 in-service FINAL (inbox 2487, 07.12.2026; identical to provisional 2488): 54 seats — Reported 29 /
Allotted 25 → retained 39 (29 Reported + 10 Allotted again to their Round 1 seat), upgraded 14, fresh 1; every Round 1
in-service candidate is in Round 2; 1 Reported line reprints the category (2AG → GM). Held seats vs the In-service rows
of the KEA Round 1 + Round 2 seat matrices: 41/51 groups within, 10 over (no separate in-service Round 2 matrix loaded).

## Maharashtra (`maharashtra.py`)
    /usr/bin/python3 tools/results/maharashtra.py <selection.pdf> <cetcell_mh_common_provisional.json> <cetcell_mh_inservice_provisional.json> <out.json> [--seat-matrix <MH seat rows.json>]
State CET Cell "PROVISIONAL SELECTION LIST FOR NEET(PG)-CET 2026" (MD/MS/Diploma, Round 1.0): a fixed-width list, one
line per merit-list candidate in SML order — allotted (Code CCSSq : subject, college, city, quota, remark) or "Choice Not
Available" (counted, skipped). Authority `cetcell_mh`. FormNo and Name are cut out of each line as it is read.
- **Ranks:** `rank` = SML (state merit no.), `rank_ai` = AIR from the final provisional common merit list by SML; the
  printed Cat. must equal the merit list's category for that SML (≤ 3 differences tolerated + listed), in-service
  candidates (`I`/`IB`) are checked against the in-service list (soft, listed).
- **Quota/category** (2025 spellings): state categories → `State Quota` (VJA→VJ, NTB/NTC/NTD→NT1/NT2/NT3, `PH X` → `X-PH`,
  earmarked `EMX` → X, ORPHAN → `Orphan`, Orphan-C OBC → `OBC-Orphan`); `IS X` → `State Quota-Inservice` / `IS-X`;
  MINORITY → `State Quota-Minority` / `Minority`; `I.Q.` → `Institutional Quota` / `IQ` (incl. the Vikhe Patil + NKP
  Salve seats, code suffix A, that the 2026 seat matrix files as All India Quota — 2025 had them as Institutional);
  NRI → `NRI Quota` / `NRI`. Diplomas (LTMC only) → section `diploma`.
- **Checks:** SrNo 1..N, SML ascending, form numbers in text = lines, code ↔ printed college/subject, quota ↔ seat type,
  PH/NRI/minority/in-service seats only to such candidates; `--seat-matrix`: every college × course × quota exists and
  allotted ≤ seats (LTMC diplomas compared all quotas together — the list fills the INS diploma cells from the state pool).
2026 Round 1 provisional (05.11.2026): 6,885 lines — 2,112 allotted (2,102 MD/MS, 10 Diploma), 4,773 Choice Not
Available; State 1,676 · Institutional 356 (96 AIQ-coded) · In-service 52 · Minority 22 · NRI 6; 675 college × course
groups all within the 2,759-seat matrix (no category cell over); rank_ai 2,112/2,112; Cat. = merit list 6,884/6,885
(SML 2103 SEBC vs OPEN); in-service 63/64 on the in-service list (SML 5611 not).

## Odisha (`odisha.py`)
    /usr/bin/python3 tools/results/odisha.py <allotment.pdf> <merit_direct.json> <merit_inservice.json> <out.json> [--seat-matrix <OD seat rows.json>]
    /usr/bin/python3 tools/results/odisha.py --upgraded <upgraded.pdf> <round1_body.json> <out.json> [--seat-matrix <OD seat rows.json>] [--merit-direct m.json] [--merit-inservice m.json]
PG Medical Counselling Committee (MKCG Brahmapur), authority `ojee`. Round 1 "COMMON ALLOTMENT" (direct + in-service
MD/MS/DNB): `rank` = CMR-UR, `rank_ai` = AIR from the revised merit list of the same kind; `-MGT` colleges = management
seats; DNB → `DNB Quota`, section dnb. 2026 Round 1 provisional (04.11.2026): 374 seats (197 direct, 177 in-service).
- **`--upgraded`** reads "UPGRADED ALLOTMENT WITH ROUND-1 ALLOTMENT AND ADMISSION STATUS" (UGR-1 seat + R-1 seat + R-1
  admission status per candidate) and writes the Round 1 position **after upgradation** as the same round (replaces the
  Round 1 body). UGR-1 filled = new seat (same / better / fresh); UGR-1 blank = kept the admitted R-1 seat; R-1
  choice-1 candidates absent from the list are dropped (their seats were re-allotted — keeping them overshoots the
  matrix). Every R-1 block must equal the loaded Round 1 row; rank_ai comes from that row, fresh allotments need the
  merit files (else left empty and counted). Names / application numbers never read into the output.
2026 upgraded Round 1 (08.11.2026): 372 seats — direct 195 (49 kept, 131 same seat, 8 upgraded, 7 fresh), in-service
177 (131 kept, 46 same seat); 9 R-1 choice-1 direct candidates gone; 2 seats left (SCB Gen Med UR-GC, VIMSAR Comm Med
UR-PwD); 121 college × course groups / 322 cells within the matrix; rank_ai 364/372 (7 fresh + the A116 line empty).

## Uttar Pradesh (`uttar_pradesh.py`)
    /usr/bin/python3 tools/results/uttar_pradesh.py fetch <cache.json> --merit-mdms <UP merit MD/MS/Diploma R1.pdf> --merit-dnb <UP merit DNB R1.pdf>
    /usr/bin/python3 tools/results/uttar_pradesh.py build <cache.json> <out.json> [--round "Round 1"] [--status final]
DGME UP publishes **no allotment PDF**: upneet.gov.in → Allotted Candidate List → Allotted and Vacant Seat → MDMS /
DNB stream → "Institute Wise Allotted Candidates Round- 1" (one ASP.NET page per institute: branch, serial, round,
allotted category, roll, name, father's name, rank, date, left institute / course). `fetch` walks every institute of
both streams (sequential, 1.5 s apart, ~110 requests) and writes a cache **without** names / father's names / rolls —
the roll is used in memory only to find the candidate on the UP Round 1 state merit lists (same parsing as
tools/merit_lists/read_dmetup.py). `rank` = merit-list SrNo (state merit rank), `rank_ai` = NEET AIR from that line.
Quota: Govt. → Government Quota (BS/SS/SG in-service categories → Government Quota-Inservice), Private → Private
Quota, "(MUSLIM / JAIN MINORITY)" institute codes → Private Quota-Minority, Post-MBBS DNB → DNB Quota (section dnb).
Category UROP→UR, BCOP→BC, SCOP→SC, EWOP→EWS, STOP→ST, xxPH→xx-PH (2025 UP spellings). College / course names from
tools/seat_matrix/uttar_pradesh.py. DNB-stream rows rank on the separate DNB merit list → quota_raw `DNB list …`.
2026 Round 1 (allotment dated 02.11.2026, no provisional/final label printed; loaded as final): 2,904 allotted —
MD/MS stream 2,832 (2,815 MD/MS + 17 diploma; page Rank = state merit rank on all lines), DNB stream 72 (43 DNB +
29 Post-MBBS diploma; page Rank = AIR on all lines); Private 1,767 · Government 971 · Minority 115 · DNB 43 ·
In-service 8; every roll on the merit list (rank_ai 2,904/2,904); reserved seats all to matching categories;
1,093 college × course × quota × category groups all within the 2026 seat matrix (2,861 of 4,062 seats).

## Andhra Pradesh — Management Quota (`andhra_pradesh_mq.py`)
    /usr/bin/python3 tools/results/andhra_pradesh_mq.py <allotment.pdf> <out.json> [--seat-matrix <ap_seat_matrix_dump.json>] [--published YYYY-MM-DD]
Dr NTRUHS "College wise Final Allotment List of PG (Medical) Admissions, Management Quota Phase-I 2026-27" (inbox 1776):
one table per college, 12 columns, one row per allotted candidate. Stored as its own round **'Round 1 (Management Quota)'**
(round_order 1), next to CQ non-service 'Round 1' and CQ in-service 'Round 1 (In-service)'.
- **No personal data:** name, roll and gender are never output or printed.
- `rank` = `rank_ai` = printed NEET AIR (MQ merit is the NEET rank).
- Allotment Details `APLC - GM - S1B --- 8` → college code / course code / seat category (trailing number not stored).
  Quota + category in the 2025 AP spellings, same as `tools/seat_matrix/andhra_pradesh_mq.py`: S-1A / S-1B / S-1 / CA-SF →
  `Management Quota-(Cat-B)`, S-2 / CA-NRI → `NRI Quota-(Cat-C)`, S-3 → `Institutional Quota-(Cat-C)`;
  `candidate_category` = caste category (+ "(Muslim minority)"), `remarks` = local area (AP / Others).
- Checks: 12 columns, every college code matches its heading, branch name matches the course code, S.No 1..n per college,
  NEET ranks in merit order per college, rolls in the PDF text = rows, courses in specialty_sheet.json; `--seat-matrix`
  (staging seatmatrix-dump of "Andhra Pradesh — State Counselling") — no college × course × seat category over its MQ seats.
2026 Phase-I final (17.11.2026): 503 allotted (all MD/MS) in 23 colleges — Cat-B 430 (S-1B 350, S-1A 58, CA-SF 22),
NRI S-2 62, Institutional S-3 11; MQ seat matrix 938 → 53.6% filled; none over the matrix.

## Tamil Nadu Round 2 (`tamil_nadu_r2.py`) — 2026-11-24
TN Selection Committee Round 2 provisional lists (GQ 1,551 + MQ 486 lines, 24.11.2026) → ONE body, round "Round 2".
New ALLOTTED FROM + Status columns: Retained → retained; blank FROM → fresh; FROM ≠ TO → upgraded (prev_* = FROM seat).
Maps are read from `tamil_nadu_r1.py`'s source, plus 13 Round 2 colleges + MD Sports Medicine. Long course names wrap
inside the seat cell — the split is the line break where the course part is a known course. `rank` = GRANK;
`rank_ai` from the stored Round 1 result of the same list by GRANK (`--r1`: rows of /api/pg/results via the staging
seatmatrix-dump `resget` proxy) or from merit-list bridge files (`--gq-bridge` / `--mq-bridge`, as in Round 1).
Candidates with no Round 1 seat in that list need the bridge (TN lists print no AIR). Rebuilt 2026-11-24: NBEMS roll →
AIR from "NEET-PG 2026 Published Result_DS.pdf" (273,096 lines, 265,959 ranked; no names in it) → scratchpad
neet_result/neet2026.json; then `MERIT_OUT=… sm4_tn_build.py` from the stored inbox copies (GQ 1444 + addenda 1470 /
1504 = A / 1517 = B / 1559; MQ 1445 + 1558) → GQ 7,969 / MQ 3,644. LOADED 24 Nov: 2,037 rows (fresh 1,085 / upgraded
261 / retained 691), rank_ai 2,036 (one MQ line prints GRANK 0), every rank_ai = the merit-list AIR for that GRANK.
Team Excel: `cutoff_excel.py … --both-ranks "TN merit rank"` (AIR columns first, then the TN merit rank).
    /usr/bin/python3 tools/results/tamil_nadu_r2.py <gq.pdf> <mq.pdf> <out.json> --r1 <tn_r1_rows.json>
        [--gq-bridge dmer_tn_gq.json --mq-bridge dmer_tn_mq.json] [--seat-matrix <TN R2 matrix dump.json>]

## 2026-12-14 routine (inbox 2553 / 2554 / 2561)
- **J&K DNB Round 2** (`jammu_kashmir.py --list dnb2 <2554.pdf> <out.json> --prev <loaded Round 1 (DNB) rows>`): BOPEE
  Notification 291-BOPEE (11-12-2026) "Provisional Selection List … DNB Courses 2026 after 2nd round" → own round
  `Round 2 (DNB)` (round_order 2, provisional, section dnb, hospitals as printed). Same columns as the Round 1 DNB list +
  U/A seat (read like `--list r2`); hospital codes wrapped after the hyphen ('GMC&AH- ANANTNAG') are re-joined. 11 seats:
  5 upgraded (printed earlier seat = loaded Round 1 (DNB) seat, same UT rank + NEET rank), 6 fresh (2 held a Round 1
  seat they did not join). 7 seats on the DNB Round 2 matrix body, 3 = seats freed by this round's upgrades.
- **J&K DNB Round 2 seat matrix re-post** (inbox 2553): same file as inbox 2540 (09-12-2026) + one trailing byte; text,
  colours and drawings identical on all 4 pages → nothing re-loaded.
- **Telangana in-service mop-up** (`telangana.py <2561.pdf> <merit.json> <out.json> --prev <loaded Round 2 rows> --mopup`):
  KNRUHS CQ "COLLEGE WISE ALLOTMENT LIST IN MOP UP PHASE OF COUNSELLING FOR IN-SERVICE CANDIDATES" (11-12-2026) → own
  round `Round 3 (In-service Mop-Up)` (round_order 3, final like Phases 1-2). Lists every seat held: 1,429 = P1/P2
  retained 1,415 (each = loaded Round 2 seat) + P3 14 (12 upgraded, 2 fresh; all in-service). 91 Round 2 seats are
  not on the list (90 non-service, 1 in-service: not joined / free exit). P3 seats: 10 on the mop-up matrix body, 4 =
  seats freed by mop-up upgrades. Merit JSON rebuilt from inbox 1689 (+1702) + 1729 + 1950 + 1979 = 3,626 rows.
