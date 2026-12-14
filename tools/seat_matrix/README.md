# State seat-matrix importers (Mac-side)

Each official state seat matrix is a differently laid-out PDF, so each state has its own parser here.
A parser turns the PDF into standardised rows (college + course names from the 2025 cut-offs /
approved speciality list, quota, seats), bridges each seat to last year's cut-off (closing ranks, fee)
or flags it "new in 2026", and checks every column total against the PDF's printed totals — it stops
on any unknown college / course / hospital instead of guessing.

Rows are posted with POST /api/pg/seat-matrix/ingest (X-News-Key) as their own counselling body.
`common.py` holds the shared parts: `grids()` (table cells read from word positions — catches numbers printed
on coloured fills that PyMuPDF's extract() drops), stable college codes `<XX>-<STANDARD-NAME>` (40-char cut),
and `build()` — the bridge to the 2025 cut-off (same college + course, quota family in order of preference,
same category first, else the open/general rank with `cutoff_category` saying which). `cutoff_course` is set
whenever the course name exists anywhere in the cut-offs (health check "courses linked").

**Rounds (founder 2026-10-23):** the Round 1 matrix IS the state's full seat matrix. Later rounds (Round 2,
mop-up, stray) publish *vacancies* — store those as a separate body (e.g. "Rajasthan — Round 2 Vacancies"),
never as a replacement of the Round 1 body.

## Rajasthan (`rajasthan.py`)
    /usr/bin/python3 tools/seat_matrix/rajasthan.py <matrix.pdf> <cutoffs2025.json> <out.json>
Body "Rajasthan — State Counselling", authority `ruhs`, section `state`. College codes are
`RJ-<STANDARD-NAME>` (stable across rounds, so a Round 2 matrix reports colleges added/removed).
Quotas: Government Quota, Management Quota (RUHS / Society), All India Quota / State Quota /
Management Quota (private), Diploma Quota (In-service), DNB Quota (In-service).
After a re-import that is NOT a new round, clear the change record with POST /api/pg/seat-matrix/source
{body, year, previous:{rows:null,...}}.

## Goa (`goa.py`)
    /usr/bin/python3 tools/seat_matrix/goa.py <dte_goa.pdf> <cutoffs2025.json> <out.json>
Body "Goa — State Counselling", authority `dte_goa`. Goa Medical College only; one line per course ×
category (SC/ST/OBC/EWS/GEN, "-PwD" for PwD seats). Quota: Government Quota. Checks every row and the
category totals. 2026-27: 72 seats.

## Chhattisgarh (`chhattisgarh.py`)
    /usr/bin/python3 tools/seat_matrix/chhattisgarh.py <dme_cg.pdf> <cutoffs2025.json> <out.json>
Body "Chhattisgarh — State Counselling", authority `dme_cg`. The PDF is a 200-point roster, one line per
seat (merged to course × category). Quotas: State Quota (govt; the 50% All India part is MCC's),
State Quota (Institutional / Open) and NRI Quota (Institutional / Open) for private colleges.
Categories UR/ST/SC/OBC/EWS, ST-Special (2% special ST), -PwD. Checks each college's header box
(State / NRI) and the "Institutional / Open Quota: N Seats" lines. 2026: 452 seats.

## Madhya Pradesh (`madhya_pradesh.py`)
    /usr/bin/python3 tools/seat_matrix/madhya_pradesh.py <govt.pdf> <private.pdf> <district.pdf> <cutoffs2025.json> <out.json>
Body "Madhya Pradesh — State Counselling", authority `dme_mp` (the three PDFs are merged into one stored file).
Govt: State Quota (Open + PWD), In-service Quota (30%, Open + PWD). Private: NRI Quota, In-service Quota
(Institutional), State Quota (Institutional), State Quota (Non-Institutional), each Open + PWD. District
hospitals: Diploma Quota (Post-MBBS Diploma), DNB Quota (hidden with DNB). Checks: every college row adds up
to its total, every column to the printed Total row (a few are printed blank), every course's colleges to its
Grand Total, and the private pages to the private overview page. 2026-27 First Round: 2,169 seats.

## Gujarat (`gujarat.py`)
    /usr/bin/python3 tools/seat_matrix/gujarat.py <matrix.pdf> <dnb.pdf> [<pwd.pdf>] <cutoffs2025.json> <out.json>
Body "Gujarat — State Counselling", authority `acpmec` (ACPPGMEC). The matrix ("Tentative Vacant Seat for Round - 01") is two columns
of course blocks per page, one line per college code × quota (AMED-GQ …; codes mapped to the 2025 names in `COLLEGES`),
read from word positions (zeros sit on grey fills). Quotas are the PDF's key: GQ State Quota, UQ Institutional Quota,
IQ In-service Quota, MQ Management Quota, NQ NRI Quota; categories OP / SC / ST / SE / EWS as printed (MQ / NQ seats
are all OP). State Quota bridges to 2025 'Government Quota' exactly (`'Government Quota$'`, so it never picks
'Government Quota-Inservice'). Checks: every line adds to its TOT, every block to its total line (S.No. sequence too),
the 1-MD/MS / 2-Diploma / Total lines, and the course × quota and MD / MS / Diploma × quota summary pages.
The DNB file ("In Service Reservation (10%) for NBEMS courses") is a SCANNED image: it is transcribed in the script and
pinned to its SHA-256 (a re-issued file stops the script). Post-MBBS DNB → `DNB - <course> (Post-MBBS)`, section dnb,
DNB Quota (In-service); post-MBBS diploma DNB → `Diploma in …`, section diploma, Diploma Quota (In-service) (as Rajasthan);
categories UR / SC / ST / OBC / EWS as printed. The optional PwD vacancy list repeats matrix lines that hold a PwD seat
(PwD is inside the line's TOT, category not given): it is checked line by line as a subset and adds no seats.
2026-27 Round 1: 2,675 matrix seats + 13 in-service DNB / diploma = 2,688.

## MCC DNB (`mcc_dnb.py`)
    /usr/bin/python3 tools/seat_matrix/mcc_dnb.py <dnb_matrix.pdf> <cutoffs2025.json> <out.json>
Body "All India MCC — DNB", authority `mcc`, section `dnb` (MCC's "FINAL SEATS MATRIX DNB PG COUNSELLING 2026",
503 pages). One PDF line per institute × program with 10 category columns (Open, Open PwD, General-EWS, -PwD, OBC,
-PwD, SC, -PwD, ST, -PwD) + Total; quota is always "DNB Quota". Rows are split per category (zeros dropped).
MCC conventions as the AIQ / CIQ / Deemed bodies: college_code = MCC's 6-digit code, college_name = the PDF's own
institute text (address included, code stripped), institute_type / quota = the PDF's text, category = 2025 cut-off
wording (OPEN / EWS / OBC / SC / ST [+ " PwD"]), category_code = the PDF column. Course = `DNB - <Title>` /
`DNB Diploma - <Title>` (same as tools/results/mcc.py). State = last address line ("State-PIN(code)"), aliases
Orissa / Pondicherry / Uttaranchal, else `STATE_BY_CODE` (cells that print only a city). Bridge only to 2025
MCC (All India) DNB cut-off rows of the same institute (MCC code or exact name), course, DNB quota, category →
else new. Checks: every line adds to its total; the "TOTAL SEATS" row (last page only, never data) per column and
grand total; output rows re-add to it. 2026: 4,487 lines / 1,472 institutes / 9,201 seats.
NOTE: before posting, `recommended._bodies(conn)` (no section) must exclude section `dnb`, or the New-2026 seat
picker and the Rankings "new colleges" list pick up every DNB seat/hospital.

## Uttar Pradesh (`uttar_pradesh.py`)
    /usr/bin/python3 tools/seat_matrix/uttar_pradesh.py <mdms.pdf> <dnb.pdf> <cutoffs2025.json> <out.json>
Body "Uttar Pradesh — State Counselling", authority DGME UP (upneet.gov.in "Seat Matrix For" prints, Round 1).
Two PDFs, one layout: MD/MS (35 Govt + 36 Private college blocks, incl. a few medical-college diplomas DCH/DGO/
D ORTH/DA/DLO/DMRD/DVD) and DNB (51 Govt hospitals: POST MBBS DNB → section `dnb`, "DNB - … (Post-MBBS)";
POST MBBS DIPLOMA → section `diploma`). A diagonal red watermark is dropped before the cells are read.
Quotas: State Quota (all Govt seats), Private Quota, Private Quota (Muslim Minority) / (Jain Minority) for the
minority blocks (bridged to 2025 "Private Quota-Minority"). One line per course × category: UR/OBC/SC/ST/EWS plus
UP's own BS/SS/SG/TS/WE codes, "-PwD" for PH seats; BS/SS/… bridge to 2025 "Government Quota-Inservice" (the only
place those codes occur), every other Govt seat to "Government Quota" only. Quota families match whole 2025 quota
names (UP's nest: "Government Quota" / "Government Quota-Inservice"). Checks: each course row (groups = seat total,
OP + PH = each group), each college block to its Total row, and Total (Govt) / Total (Private) / Grand Total per
column in both files. 2026 Round 1: 3,961 MD/MS-PDF seats + 164 DNB-PDF seats = 4,125.

## Odisha (`odisha.py`)
    /usr/bin/python3 tools/seat_matrix/odisha.py <mdms.pdf> <diploma.pdf> <dnb.pdf> <cutoffs2025.json> <out.json>
Body "Odisha — State Counselling", authority Odisha (PG (Medical) Counselling Committee, MKCG Brahmapur). Round 1
matrices REVISED 30.10.2026 "after redressal of grievances": notices No. 58 MD/MS, No. 59 Post-MBBS Diploma,
No. 60 Post-MBBS DNB (they replace No. 46/47/48 of 26.10.2026); the MD/MS was revised again on 31.10.2026 (No. 65,
"typographical error" corrected — it replaces No. 58; diploma No. 59 and DNB No. 60 stay). The tables are transcribed in the script cell by
cell and pinned to the PDFs' SHA-256 (a re-issued file stops the script — re-transcribe it). The MD/MS and diploma
PDFs now have a text layer: every transcribed cell is re-read from it and must match (the MD/MS layer draws some
labels twice at the same spot — repeated glyphs are dropped first). The DNB PDF is still SCANNED (transcribed from
the image). MD/MS: In-service State Quota (left half) and Direct State Quota (right half), 11 colleges each (count +
category list "1-SEBC 1-SC 3-UR"), then the Hi-Tech BBSR / Hi-Tech Rourkela / DRIEMS management columns (counts
only). Quotas: State Quota, In-service Quota, Management Quota, Management Quota (In-service) → 2025 Government Quota /
Government Quota-Inservice / Management Quota / Management Quota-Inservice, matched exactly ('$'). Diploma → section
diploma, Diploma Quota (2025 Odisha diplomas: Government Quota, then -Inservice); DNB → `DNB - <course> (Post-MBBS)`,
section dnb, DNB Quota. Categories UR / SC / ST / SEBC / EWS with "-GC" (green card → 2025 GCH/GC), "-ES"
(ex-serviceman → ES), "-PwD" (→ PH). Checks: each cell's count = its category list, every row = its Total, every
column = the TOTAL / Grand Total row (MD/MS, MGT, diploma, DNB), and the text layer. The two 26.10 MKCG in-service
misprints (Community Medicine, General Medicine) are fixed in the revision, so `MISPRINTS` is empty. 2026-27
(revised): 463 MD/MS (In-service 193 + 38 MGT, Direct 193 + 39 MGT) + 43 diploma + 18 DNB = 524 seats — same
totals as 26.10; the revision only moves seats between in-service and direct (SCB / MKCG / VIMSAR) and relabels
categories. Diploma and DNB are unchanged. No. 65 (31.10) keeps every total (still 524) and only re-labels SCB /
MKCG seats: General Medicine — in-service SCB 8 → 7 / MKCG 3 → 4 (one SC seat moves SCB → MKCG), direct SCB 7 → 8 /
MKCG 4 → 3 (one UR seat moves MKCG → SCB); in-service General Surgery — SCB one UR → SC, MKCG one SC → UR.

## Jammu & Kashmir (`jammu_kashmir.py`)
    /usr/bin/python3 tools/seat_matrix/jammu_kashmir.py <bopee.pdf> <cutoffs2025.json> <out.json>
Body "Jammu and Kashmir — State Counselling", authority BOPEE ("OPERATIVE V 1.01 · REVISED", 31.10.2026; replaces
V 1.0 of 28.10.2026 — same two pages, MD/MS + PG Diploma). p1 MD/MS, p2 PG
Diploma (section diploma) + the category table. Government colleges print TOTAL / OM / "CAT. & UT LADAKH" per
course — reserved categories are NOT split per college, so those seats are category "Reserved (CAT & UT Ladakh)"
and bridge to the 2025 OM rank. ASCOMS Jammu: OM (G) → Government Quota (OM), OM (M) → Management Quota (OM),
HM → Hindu Minority Quota, NRI → NRI Quota (bridged to 2025 HM / NRI). Checks: every row (TOTAL = OM + CAT;
ASCOMS Total = G + M + HM + NRI), every column to the Total row, and the category table (its 360 total, OM 138 =
government OM seats, the rest = government CAT seats, PG Diploma column, and V 1.01's "342 … JK ONLY" = total − STK/STL); the one
reserved PG Diploma seat takes the diploma column's only reserved category (RBA). 2026 Round 1 (revised): 405 MD/MS +
2 PG Diploma = 407 seats (V 1.0: 409 + 2 = 411; category table 360 → 356, OM 138 → 137). The revision only drops 4 GMC
Kathua seats (Anaesthesiology, General Medicine, Pathology 2 → 1 each — one reserved seat; General Surgery 2 → 1 — one
OM seat); PG Diploma unchanged.

## Jharkhand (`jharkhand.py`)
    /usr/bin/python3 tools/seat_matrix/jharkhand.py <jh.pdf> <cutoffs2025.json> <out.json>
Body "Jharkhand — State Counselling", authority Jharkhand (state-quota seat matrix per Health Dept. letters
615 (9) / 616 (9), 15–16.10.2026). One table: institute × course, "50% State Quota Seats" and "In Service"; no
categories (bridge = 2025 UR rank). Quotas: State Quota → 2025 'Government Quota$', In-service Quota →
'Government Quota-Inservice'. D.G.O. / D.C.H. / D.M.R.D. → section diploma; "Post M.B.B.S DNB (Obs. & Gynae.)"
→ `DNB - Obstetrics and Gynaecology (Post-MBBS)`, section dnb. New: Sadar Hospital Ranchi, RINPAS Kanke
("Phychiatry" read as MD - Psychiatry). Checks: each institute's Total line and the notice's 122 State Quota + 7
In-service. 2026: 129 seats.

## West Bengal (`west_bengal.py`)
    /usr/bin/python3 tools/seat_matrix/west_bengal.py <matrix.pdf> <cutoffs2025.json> <out.json>
Body "West Bengal — State Counselling", authority `wbmcc` (WBMCC "West Bengal PG Medical Counselling 2026 · Round No: 1 ·
Seat Matrix", printed 30/10/2026, 121 pages; re-issued as the REVISED print of 31/10/2026 — same 878 lines and seats,
only Institute of Child Health and RKMSP VIMS re-typed Private → State Government, which does not change the output
because 2025 colleges take their type from the 2025 cut-offs). Pages are stored rotated 90°: words are turned to the visible page and read
by column position. One line per institute × program × quota (SNo, Institute Name / Type, Program Name, Stream, Quota,
UR, UR PwD, EWS, EWS PwD, OBC, OBC PwD, SC, SC PwD, ST, ST PwD, Total Seats); cell text wraps mid-word, so names are
matched with white space removed. College codes `WB-<STANDARD-NAME>`; 29 colleges map to their 2025 cut-off names
(`COLLEGES`, e.g. MEDICAL COLLEGE KOLKATA → 'Government Medical College, Kolkata'), 37 new colleges / district hospitals
get a standard name (`NEW_COLLEGES`). Quotas: Open Seat → State Quota (2025 'State Quota$'), In Service → In-service
Quota ('State Quota-Inservice$'), Private Management → Management Quota, NRI → NRI Quota, In Service DNB Quota →
DNB Quota (In-service) for "(NBEMS)" programs (section dnb, `DNB - <course> (Post-MBBS)`; the two direct 6-year
programs use MCC DNB's `DNB - … (Direct 6 Years Course)`) or Diploma Quota (In-service) for "(NBEMS- DIPLOMA)"
programs (section diploma, `Diploma in …`). WB 2025 has no DNB cut-offs, so those are all new. Categories as printed,
PwD as "-PwD" (bridged to 2025 "-PH", then the base category); OBC (one column in 2026) bridges to 2025 OBC, then
OBC-A, then OBC-B; Management → MQ; NRI → UR, then NRI. The PDF prints NO totals (no page / institute / grand
total), so the checks are: headings + page header + "Page No." on every page, SNo 1…878 continuous, every line's
categories = its Total Seats, every cell one whole number, and the output re-adds to the Total Seats column.
2026 Round 1: 878 lines / 66 colleges / 1,459 seats (1,272 MD/MS/MPH + 127 diploma + 60 DNB).

## Karnataka (`karnataka.py`)
    /usr/bin/python3 tools/seat_matrix/karnataka.py <medical.pdf> <stjohns.pdf> <dnb_regular.pdf> <dnb_diploma.pdf> <cutoffs2025.json> <out.json>
Body "Karnataka — State Counselling", authority `kea`, section `state` (KEA "PROVISIONAL SEAT MATRIX - 2026 (30/10/2026)",
four PDFs, all with a text layer, read with `grids()`). Medical: 65 colleges (M01 …, printed name must match `COLLEGES`
exactly → 2025 name), one KK (Kalyana Karnataka) + one RK (Rest of Karnataka) line per course, columns NON-INSERVICE /
INSERVICE / PWD × (CAT1 2A 2B 3A 3B ST SCA SCB SCC SCC(20%) GM) + HK-RK total, and on the RK line the private columns
GMP GMPH OPN NRI OTH(Q) MMH MEH MC MM MK MU MA ME + Total Seats. St John's (M48) RC1 / RC2 / RC3 are a separate PDF.
DNB Regular (Q…) and DNB Diploma (V…) are in-service seats at government hospitals, same KK / RK layout.
Quotas (2025 KEA names, matched exactly with '$'): non-inservice → Government Quota (govt + private colleges' govt seats),
category as printed + " (KK)" on the KK line, PwD → "-PwD"; in-service → In-service Quota (no 2025 KEA in-service rows,
so never bridged); GMP / GMPH → Private Quota - GMP; OPN → Private Quota - Open; NRI → NRI Quota; OTH(Q) → Management
Quota (2025 MNG); MMH … ME and St John's RC1-3 → Private Quota - Minority. Government seats bridge to KEA's 2025 codes:
2A → 2AG, 2A (KK) → 2AH, CAT1 → 1G, SC-A → SC-AG, PwD → P-prefix (PGM, P2AG), then GM / GMH (KK seats then RK);
SC-C (20%) bridges as SC-C. DNB Regular → `DNB - <course> (Post-MBBS)`, section dnb, DNB Quota (In-service); DNB Diploma →
`DNB Diploma - <course>`, section dnb (hidden), Diploma Quota (In-service) — all 30 seats (founder 2026-10-30: the file
lists General Medicine / Surgery, which have no diploma, so it is treated as DNB until KEA clarifies). The two ESIC colleges get hand-made
codes (`CODE_FIX`, the 40-char cut collides). Checks: column headings on every page, every KK / RK line = its HK-RK,
every course's Total Seats = KK + RK + private, college Sr No 1…n, every column = the GRAND TOTAL lines (all four files),
and the files' grand totals. 2026 Round 1: 4,724 medical (4,718 MD/MS + 6 diploma) + 94 St John's + 44 DNB + 30 DNB
diploma = 4,892 seats; 85 institutes (64 in 2025 + Chikkamagaluru IMS + 20 hospitals).

## Kerala (`kerala.py`)
    /usr/bin/python3 tools/seat_matrix/kerala.py <go.pdf> <cutoffs2025.json> <out.json>
Body "Kerala — State Counselling", authority `cee_kerala` (CEE Kerala), section `state`. Source: the Government Order
G.O.(Ms)No.360/2026/H&FWD (30-10-2026) approving the 2026-27 PG Medical seat matrix (24 pages, text layer, read with
`grids()`). p1-2 are the order; the annexure "PG MEDICAL - 2026" has one table per institute ("<CODE>:<name>", one line
per course with Total + category columns, a Total line) and a Summary line per group: Government medical colleges +
RCC Thiruvananthapuram + Malabar Cancer Centre (State Quota seats EXCLUDING in-service; UR SC ST EZ BH MU LA BX KU EW,
<cat>-PD, UR-XS, UR-DK), Self Financing (Non Minority) (excluding NRI; UR … KU EW) and Self Financing (Non Minority &
Minority) (excluding Minority/NRI; UR … KU). So only state-merit seats are in the GO — no AIQ, in-service, NRI or
minority-community seats (none stored; nothing to keep out of the rankings). Institute code + printed name must match
`COLLEGES` (→ 2025 CEE name, codes `KL-<STANDARD-NAME>`); bracket code + course name must match `COURSES`.
Quotas: government → 'Government Quota' (2025 'Government Quota$'), self-financing → 'Private Quota' (2025
'Private Quota$', not '- Minority' / NRI). Categories as printed; bridge UR → SM (CEE's state-merit code), X-PD → PD,
X, SM, UR-XS / UR-DK → SM, others same code then SM. "Diploma in Clinical Pathology" → 'Diploma in Pathology', section
diploma. No DNB. Checks: group headings + page ranges, column headings, every course line = its Total, every institute =
its Total line, every group = its Summary line, every number on p3-24 inside a parsed table, output = sum of the three
Summary totals. 2026-27: 911 seats (Government 442 + SF Non Minority 183 + SF Non Minority & Minority 286; 908 MD/MS +
3 diploma), 29 institutes, all in 2025 (Travancore Medical College, Kollam is in 2025 but not in the GO).

## Tamil Nadu (`tamil_nadu.py`)
    /usr/bin/python3 tools/seat_matrix/tamil_nadu.py <vacancy.pdf> <cutoffs2025.json> <out.json>
Body "Tamil Nadu — State Counselling", authority `dmer_tn`, section `state` (Selection Committee / DMER "TENTATIVE VACANCY
FOR PG DEGREE/DIPLOMA COURSE 2026-2027 … AS ON 31-10-2026", 64 pages, text layer; per the Rounds rule this Round 1 vacancy
list is the full matrix). Three tables, one block per speciality (runs on across pages, ends with a TOTAL line):
GOVERNMENT MEDICAL COLLEGES pp 1-33 (state share only — the 50% AIQ is MCC's; 26 colleges), SELF FINANCING pp 34-58 (21
private colleges / hospitals incl. CMC Vellore and ESI-PGIMSR K.K. Nagar), PRIVATE pp 59-62 (Sri Venkateswaraa, private
university); pp 63-64 split CMC Vellore's 50% management seats per branch into MNW / IP / S / GM. Not covered: deemed
universities, AIQ, DNB. Pages are stored rotated 90°: words and ruling lines are turned and cells read by the drawn rules.
On government pages the management / OVER ALL TOTAL columns are hidden under white boxes but still in the text layer —
checked empty (OVER ALL TOTAL = TOTAL). College codes `TN-<STANDARD-NAME>` = the 2025 DMER names (`COLLEGES`; all 48
colleges are in the 2025 cut-offs), so the 2025-based rankings' Desk tiers carry over.
Quotas (2025 TN names, matched exactly with '$'): OPEN → Government Quota; SERVICE → Government Quota-Service (in-service,
left out of rankings); CMC 20% → CMC 20% Quota (category blank — not split in 2026; bridges OC, then BC / MBC&DNC);
MQ → Management Quota (category OPEN); CMC 50% → CMC 50% Quota, categories CMC-Minority Network / -Institutional
Preference / -Service / -General Merit from pp 63-64; TM / MM / CM → Management Quota-Minority (Telugu / Malayalam /
Christian Minority); NRI → NRI Quota (NRI). Categories OC BC BCM MBC&DNC SC SCA ST as printed; with no same-category
2025 rank a government / service seat uses the 2025 OC rank. Sections: MD / MS / M.Ch 6-year Neuro Surgery → mdms;
D.A. / D.C.H. / D.C.P. / D.D.V.L. / D.G.O / D.O. / D.ORTHO / Dip. in Diabetology → diploma.
Checks: page count, titles, column / group headings and positions in every block, the footer key, SNO 1…n per block,
every line (OPEN + SERVICE + CMC 20% = TOTAL, MQ … NRI = management TOTAL, both = OVER ALL TOTAL), every column = the
block's TOTAL line, CMC 50% cells = pp 63-64 per branch (MNW + IP + S + GM = CMC 50%, Total line 127), output = sum of
the printed OVER ALL TOTALs. 2026-27 Round 1 (31.10.2026): 2,336 seats (govt 1,231 + self-financing 1,056 + private
49; 2,317 MD/MS/MCh + 19 diploma). The earlier 62-page issue of the same date has identical pages 1-62 — only the
CMC 50% breakdown (pp 63-64) was added.

## Maharashtra (`maharashtra.py`)
    /usr/bin/python3 tools/seat_matrix/maharashtra.py <govt.pdf> <private.pdf> <diploma.pdf> <cutoffs2025.json> <out.json>
Body "Maharashtra — State Counselling", authority `cetcell_mh` (State CET Cell), section `state`. Three provisional
matrices dated 02.11.2026, merged: Govt/Corporation/Central-Govt/Aided MD/MS (summary page + one page per college, each
category split GEN / INS / GEN PWD / INS PWD), Private/Minority MD/MS (Total, Inst., Avail., categories, MGT, NRI) and the
PG Diploma page (LTMC Mumbai). Quotas: State Quota, In-service Quota (INS), Institutional Quota (MGT), NRI Quota,
Minority Quota (JIIU Jalna), All India Quota (Vikhe Patil + NKP Salve print AIQ in place of MGT — no 2025 Maharashtra
cut-off → new). Orphan seats ("1 ORP AB", "1 + 1 ORP C") are stored as "<category>-Orphan" and must equal the summary's
ORPHAN A-B / C columns. 2025 spellings bridged by cat_match (NT1/NT2/NT3, "IS-" in-service, "-PH", IQ, NRI, Minority).
Checks: every subject line adds to its State / Avail. seats, every page's columns to its Total line, private Inst. = MGT
+ NRI and Total = Inst. + Avail., both summary pages = the sum of the college pages (the private summary leaves out JIIU
and the two AIQ colleges); printed category-total cells that skipped ORP-annotated cells are listed (soft) in
printed_total_cells_off. 2026 R1 provisional: 2,759 seats, 54 colleges (govt 1,581 + private 1,164 + diploma 14;
State 1,832, In-service 323, Institutional 315, NRI 163, AIQ 104, Minority 22); 2,472 seats bridged to a 2025 cut-off.

## Tripura (`tripura.py`)
    /usr/bin/python3 tools/seat_matrix/tripura.py <matrix.pdf> <cutoffs2025.json> <out.json>
Body "Tripura — State Counselling", authority `dme_tripura`. Five institution tables, columns UR / EWS / ST / SC /
OBC-NCL / Total (category cells by header position, Total = the row's last filled cell). Quotas as in the 2025
cut-offs: AGMC + LGBRIMH Tezpur + the NBEMS hospitals `State Quota`, TMC `Open Quota`. IGM Hospital NBEMS diplomas →
section `diploma`; Modern Psychiatric Hospital DNB Psychiatry (Post-MBBS) → `dnb`. AGMC Community Medicine's UR cell is
printed '01- WESM' (kept as 1 UR seat). Checks every row, every table's TOTAL SEATS line and the 77-seat total.
2026-27 Round 1 (04.11.2026): 77 seats (MD/MS 67, diploma 8, DNB 2); 62 linked to a 2025 cut-off.

## Puducherry (`puducherry.py`)
    /usr/bin/python3 tools/seat_matrix/puducherry.py <matrix.pdf> <cutoffs2025.json> <out.json>
Body "Puducherry — State Counselling", authority `centac`. Source: Health Secretariat letter dt 06.11.2026 to CENTAC
(5 pages, SCANNED — the OCR layer is junk, so every number is hard-coded from the page images; the PDF is only checked
to be that letter). p2 overview (PIMS / SMVMC / SVMC: Total, Govt, Management — SVMC's is Linguistic Minority; IGMCRI:
Total, Govt, All India Quota), p4-5 Government-quota category matrix (GEN OBC MBC SC BCM EBC ST BT vertical; FF PH EXM
MSP horizontal, which sit inside the vertical seats and add none), p3 SVMC detail sheet. Quotas as in the 2025 CENTAC
cut-offs: Government Quota (per category, bridged to UGE/UOB/UMB/USC/UBM/UEB/UST/UBT, then UGE), Management Quota
(PIMS, SMVMC; category OPEN → AGE), Management Quota-Telugu Minority (SVMC; falls back to 2025 Management Quota).
IGMCRI's 37 AIQ seats are MCC's (checked, not stored). Checks: every row Total = Govt + other, the Overall-Govt column,
TOTAL A / B / GRAND per column, the footer (395 / 197 / 161 / 37), every p4-5 college line = its (n) = p2's Govt cell,
every course = its (N), both TOTAL lines (all 12 columns) and the horizontal box (FF 8, PH 10, EXM 2, MSP 2).
Known PDF inconsistency: the p3 SVMC sheet swaps the Govt/minority split for 12 courses vs p2 + p4-5 (same totals);
p2 + p4-5 agree cell for cell and are used, the differences are printed. 2026-27: 395 printed, 358 stored
(Govt 197, Management 95, Telugu Minority 66); 351 linked to a 2025 cut-off.

## Jharkhand Round 2 vacancies (`jharkhand_round2.py`)
    /usr/bin/python3 tools/seat_matrix/jharkhand_round2.py <vacancy.pdf> <round1_rows.json> <cutoffs2025.json> <out.json>
Body "Jharkhand — Round 2 — State Counselling" (round_no 2, list_type vacancy → superseded=2; the Round 1 body is never
touched), authority `jceceb`. Source: "Provisional Vacant Seat Matrix for Second Round of NEET (PG)-2026" (first seen
13.11.2026). Same table as Round 1 + "Vacancy For 2nd Round" (→ State Quota rows) and "In Service" (→ In-service Quota
rows); COLLEGES / COURSES are read from jharkhand.py. new_in_round = Round-2 "50% State Quota Seats" − Round 1 seats of
the same college + course (round1_rows.json = the stored Round 1 body, MD/MS + DNB, from seatmatrix-dump rowsof=).
Checks: headings, Sl. No., every institute's Total line (3 columns), vacancy ≤ seats, new seats ≤ vacancy.
2026: 66 State Quota + 2 In-service (Sadar Hospital DNB Pathology) = 68 vacancies; the matrix column is 155 vs 129 in
Round 1 (26 new seats: RIMS Ranchi 17, SNMMCH Dhanbad 9).
REVISED 23.11.2026 (inbox 1938, title "Revised Provisional Vacant Seat Matrix …", accepted by the reader): 70 vacancies
(RIMS MS General Surgery 2 → 3, MS Obstetrics & Gynaecology 0 → 1); re-posted to the same body.

## Telangana (`telangana.py`)
    /usr/bin/python3 tools/seat_matrix/telangana.py <min_ns.pdf> <min_s.pdf> <ns_clin.pdf> <s_clin.pdf> <s_nonclin.pdf> <ns_nonclin.pdf> <cutoffs2025.json> <out.json>
Body "Telangana — State Counselling", authority `knruhs`, section `state`, codes `TS-<STANDARD-NAME>`. KNRUHS Phase 1
Competent Authority quota matrix (13.11.2026), six PDFs merged into one stored file. Non-minority files: one page per
course, college × 37 columns (OC / BC A-E / BC POOL / SC 1-3 / ST × _G / _F / _PH_G / _PH_F) + a NET GROUP summary
page; minority sheet (Deccan, Shadan, Dr. VRK Women's, Ayaan × GEN / FEM / GEN_PH / FEM_PH, no totals). Quotas: State
Quota / In-service Quota, minority → "(Muslim Minority)"; bridged to 2025 'Govt Quota - Non Service-Local' / 'Govt
Quota - Service-Local' (exact). Categories in 2025 KNRUHS wording (OPEN-GEN, BCA-FEM, SC2-GEN-PHO, BC-POOL,
MIN-GEN-MSM …), category_code = PDF column. Checks: titles, headings, S.No, every printed number read, summary page =
course pages (every course × column). 2026 Phase 1: 1,910 seats (State 1,427 + In-service 383 + minority 76 + 24),
47 colleges (13 new district GMCs); 1,902 MD/MS + 8 diploma.

## Odisha Round 2 (`odisha_round2.py`)
    /usr/bin/python3 tools/seat_matrix/odisha_round2.py <vacant.pdf> <added.pdf> <cutoffs2025.json> <out.json> [--r1 <round1_dump.json>]
Body "Odisha — Round 2 — State Counselling" (authority `ojee`, round_no 2, list_type vacancy) = (A) the "Vacant Seats
(MD/MS/DNB) after Round-1 admission" list (18.11.2026, text layer, one line per college × subject × category: seats |
admitted | vacant; lines printed 0 = virtual vacancy, not stored) + (B) No. 97 "Provisional seat matrix Round-2 — newly
added seats only" (scanned, transcribed; stored as `new_in_round`). (A) covers exactly the Round 1 seats (232 direct +
231 in-service + 18 DNB), so (B) is not inside it. Checks: seats = admitted + vacant per line, section ALL TOTALs, every
vacant line vs the loaded Round 1 body (`--r1`, staging seatmatrix-dump), added cells vs category lists, rows vs Total,
columns vs TOTAL. 2026-27: 266 vacant (Direct 156, In-service 103, DNB 7) + 159 added (80 + 79) = 425 seats. New 2026
MD/MS colleges in (B): Talcher (PMP), Phulbani (SLS), Sundargarh (GMCH), Keonjhar (DD) — names to confirm with the College DB.

## Punjab added seats Round 2 (`punjab_added_r2.py`)
    /usr/bin/python3 tools/seat_matrix/punjab_added_r2.py <bfuhs_notice.pdf> <out.json>
BFUHS Public Notice 03/607 (18.11.2026): 42 newly approved seats (GGS Faridkot 16, Dr. B.R. Ambedkar SIMS Mohali 16 —
AIQ / State Quota with IP / SC / BC; Adesh Bathinda 10 — General Merit / Open Merit). A checked RECORD only: Punjab has
no seat-matrix body loaded yet; use it as new_in_round when the Punjab matrix is loaded. 17 seats are AIQ (MCC), 25 state.

## Karnataka Round 2 vacant seats (`karnataka_round2.py`)
    /usr/bin/python3 tools/seat_matrix/karnataka_round2.py <round2.pdf> <cutoffs2025.json> <out.json>
KEA "PROVISIONAL SECOND ROUND SEAT MATRIX" (18.11.2026): one table per college × course(seat type) line in KEA allotment
codes (1G … STH, 67 columns + Total). Separate body "Karnataka — Round 2 — State Counselling" (round_no 2, list_type
vacancy) — the Round 1 body is untouched. Codes map to Round 1's quota / category labels (S1-S4 = SC-A / SC-B / SC-C /
SC-C (20%) per the PDF footer, …H = KK, P… = PwD, MNG = OTH(Q)); COLLEGES / COURSES are read from karnataka.py.
Checks: line = Total, each college's lines = its Total line (column by column), every column = Grand Total. 2026: 2,583
seats, 65 colleges; no line above its Round 1 seats.

## Karnataka Round 2 additional seats (`karnataka_round2_added.py`)
    /usr/bin/python3 tools/seat_matrix/karnataka_round2_added.py <additional.pdf> <stjohns_additional.pdf> <round2.json> <cutoffs2025.json> <out.json>
KEA "PG MEDICAL ADDITINAL PROVISIONAL SEAT MATRIX - 2026 (19/11/2026)" (inbox 1849, 860 seats, Round 1 medical layout:
KK / RK lines, NON-INSERVICE / INSERVICE / PWD + private columns) + St John's additional RC seats (inbox 1850, 7 seats),
both pinned by SHA-256. Parsing functions, COLLEGES / COURSES and the cut-off bridge are executed from karnataka.py, so
labels equal Round 1 and the 18-Nov body. `round2.json` = karnataka_round2.py's output (2,583 vacancy rows, kept as is).
Combined body "Karnataka — Round 2 — State Counselling": added seats on an existing college × course × quota × category
line are added to it (seats and new_in_round += n), else a new line with new_in_round = seats. Every unknown college
code / printed name / course / course type is listed up front and the run stops. New in this file (maps added to
karnataka.py, founder-approved 2026-11-19, College Database master names, no 2025 cut-off): M76 BGS Medical College &
Hospital, Nagaruru (Deemed), M77 PES University Institute of Medical Sciences and Research, Bangalore (Deemed), M79 S R
Patil Medical College, Bagalkot (Private); courses H2 / H3 / H4 → MD - Palliative / Laboratory / Nuclear Medicine.
2026: 2,583 vacancy + 860 + 7 added = 3,450 seats, 68 colleges, new_in_round 867 (209 added lines merge into 18-Nov
lines = 235 seats; 609 new lines = 632 seats).

## Telangana Management Quota (`telangana_mq.py`)
    /usr/bin/python3 tools/seat_matrix/telangana_mq.py <mq_phase1.pdf> <cutoffs2025.json> <out.json>
KNRUHS "ADMISSIONS UNDER MANAGEMENT QUOTA … SEAT MATRIX FOR FIRST PHASE" (18.11.2026). Own body "Telangana — Management
Quota" (the Competent Authority body has no MQ seats). 4 colleges per page × MQ1 L / MQ1 UR / MQ2 / MQ3 → Management
Quota-(Cat-B) MQ1-Local / MQ1-UR, NRI Quota-(Cat-C) MQ2-UR, Institutional Quota-(Cat-C) MQ3-UR (-MSM at the 4 Muslim
minority colleges), 2025 KNRUHS wording. No totals printed: every printed number must be a parsed cell. 2026: 977 seats,
23 colleges.

## Punjab Round 2 (`punjab_round2.py`)
    /usr/bin/python3 tools/seat_matrix/punjab_round2.py <tentative_vacancy.pdf> <punjab_added_r2.json> <cutoffs2025.json> <out.json>
Body "Punjab — Round 2 — State Counselling", authority `bfuhs`, round_no 2, list_type `vacancy`. BFUHS's "Tentative
vacancy position for 2nd round" (13.11.2026, 30 pages, one table — college | course | branch | category | quota | vacant,
no printed totals) + the 25 state-counselling seats of Public Notice 03/607 (18.11.2026, newly approved seats; 17 AIQ
seats go to MCC) as new_in_round — the vacancy list predates them, so no double counting. 0-vacancy lines and the
ultrasonography training seats are counted, not stored. Quotas / categories / courses use the same maps as
tools/results/punjab.py (2025 college-family quotas). There is NO Punjab Round 1 seat-matrix body: BFUHS never
published one as a file. 2026: 401 vacant + 25 added = 426 seats, 29 colleges (Round 2 on hold, MCC Notice 10).
Note: the vacancy link on the BFUHS page has no ".pdf" ending in the href — the fetcher missed it; it is archived
(inbox 1815).

## Andhra Pradesh CQ Round 1 (`andhra_pradesh_cq.py`)
Dr NTRUHS PG (Medical) Competent Authority Quota seat matrix 2026-27, from
https://drntr.uhsap.in/index/pgmedicalseatmatrix2026 (18 PDFs, archived as inbox 1797-1814). The page has one seat
matrix plus one NET GROUP file for each of AU / SVU / SWI, in Non-Service and Service. Minority has a matrix only.
**Always use the REVISED AU files** (memo dated 11-11-2026, MD Radio-Diagnosis). The matrix has 42 category columns,
and a blank cell counts as 0. Quota is `Govt Quota - <Non Service|Service>-<AU|SVU|SWI>-<Local|APUR>`, keyed by seat
area. SWI seats are all APUR. Minority seats are MIN-G-MSM inside the AU/SVU quotas. SC_POOL/BC_POOL seats become
SC-POOL/BC-POOL; they have no cut-off link and are filled by any SC/BC sub-group on merit.
**NET GROUP** gives course × category totals for each file. It equals the printed `<course> Total` rows, so it is a
cross-check, not extra seats. The reader asserts both checks; an all-zero NET GROUP line equals an absent course.
`--allot cells.json` checks Round 1 allotments against the matrix. In Phase-I the fit is exact at
college × course × area × S/NS. It is not exact per category, because the lists print the candidate's category on
OC/pool seats. 2026-27: 1,947 seats / 1,827 rows / 36 colleges. Body `Andhra Pradesh — State Counselling` (MQ is
its own body).

## West Bengal Round 2 (`west_bengal_round2.py`)
    /usr/bin/python3 tools/seat_matrix/west_bengal_round2.py <round2.pdf> <round1_rows.json> <cutoffs2025.json> <out.json> [--accept-proposed]
Body "West Bengal — Round 2 — State Counselling", authority `wbmcc`, round_no 2, list_type `vacancy` (Round 1 body
untouched). WBMCC "Round No: 2 · Seat Matrix" (printed 21/11/2026 18:39, 107 pages, inbox 1909, sha256 pinned; 1908 =
participating institute list, reference only). Same layout as Round 1: page_lines() and every map (COLLEGES /
NEW_COLLEGES / PROGRAMS / QUOTAS / TYPES / column starts) are taken (ast) from west_bengal.py; only the heading says
Round No: 2. It is Round 1 vacancies + added seats (1,026 vs 1,459 seats; of 496 college × course lines 214 equal Round 1,
202 lower, 80 higher; 53 Round 1 lines gone), so `vacancy`; new_in_round = max(0, Round 2 − Round 1) per college +
course (135, lower bound), placed on the lines that went up. Names not in Round 1 sit in PROPOSED_COLLEGES /
PROPOSED_PROGRAMS (Jhargram GMC, Sarat Chandra Chattopadhyay GMC Uluberia, Deben Mahato GMC Purulia → Round 1's
'Deben Mahato Sadar Hospital, Purulia' code, MD - Nuclear Medicine at SRIMS): a plain run stops until they are approved
and moved into west_bengal.py; --accept-proposed for a dry run. Checks: as Round 1 (headings, page header, Page No.,
SNo 1…756, line = Total Seats, whole-number cells, re-add) + sha256. 2026: 756 lines / 879 rows / 68 institutes —
State 442, In-service 283, Management 123, NRI 64, Diploma (In-service) 81, DNB (In-service) 33.

## Tripura Round 2 (`tripura_round2.py`)
    /usr/bin/python3 tools/seat_matrix/tripura_round2.py <round2.pdf> <round1_rows.json> <cutoffs2025.json> <out.json> [--accept-proposed]
Body "Tripura — Round 2 — State Counselling", authority `dme_tripura`, round_no 2, list_type `vacancy`. "Seat Matrix of
Round-2" dated 21-11-2026 (3 pages, inbox 1917, sha256 pinned): AGMC, TMC, IGM Hospital (NBEMS diplomas), Modern
Psychiatric Hospital (DNB); LGBRIMH Tezpur not printed. COLLEGES / COURSES / CATS from tripura.py (ast); headings matched
without spaces ("DR.BRAM"). Lines printed 0 are counted, not stored. New subjects in PROPOSED_COURSES ("Darmatoloty (MD)"
→ MD - Dermatology, Physical Medicine & Rehabilitation (MD)); plain run stops until approved. AGMC Dermatology SC
"1- WESM" = 1 SC seat. new_in_round as West Bengal (28). Checks: sha256, title, headings, Sl No, row = Total, every
table column = its Total line, grand total 78 (news post). 2026: 78 seats (State 61, Open/TMC 17), 66 rows.

## Andhra Pradesh CQ Phase-II added seats (`andhra_pradesh_cq_phase2.py`)
    /usr/bin/python3 tools/seat_matrix/andhra_pradesh_cq_phase2.py <folder 1910-1916.pdf> <cutoffs2025.json> <round1_dump.json> <out.json> [--accept-proposed]
Dr NTRUHS "Phase-II Seat Matrix for Enhanced/Newly Sanctioned seats" (21-11-2026, inbox 1910 notification + 1912 AU NS,
1913 AU S, 1914 SVU NS, 1916 SVU S, 1915 Minority NS; all pinned by SHA-256). No SWI, Minority Service or NET GROUP
files in Phase-II. Per the notification, the matrix lists ONLY the added seats. Phase-I not-reported and resignation
vacancies are also allotted in Phase-II, but they are not published. Separate body `Andhra Pradesh — Phase 2 — State
Counselling` (round_no 2, list_type vacancy, new_in_round = seats). The Round 1 body is untouched. Parsing, COLLEGES /
COURSES, quota and category labels come from andhra_pradesh_cq.py. The minority sheet has an extra empty TOTAL column.
Checks: titles, one course + one Total row per page, rows = Total row (column by column), every printed digit in the
category columns = 2 x parsed seats, minority college Total, college codes = the Round 1 body's. New codes (proposed,
used only with --accept-proposed): GMCP = Government Medical College, Paderu (new college, no 2025 PG cut-off) and
PAM = MD - Palliative Medicine (1 seat, Homi Bhabha Cancer Hospital). 2026: 179 seats / 179 rows / 22 colleges, all
MD/MS. 125 seats are on college x course lines already in Round 1 (enhanced intake), 48 open a course a college had
no Round 1 seats in, and 6 are at Paderu.

## Maharashtra Round 2 (`maharashtra_round2.py`)
    /usr/bin/python3 tools/seat_matrix/maharashtra_round2.py <matrix_1904.pdf> <virtual_1903.pdf> <round1_dump.json> <cutoffs2025.json> <out.json>
Body "Maharashtra — Round 2 — State Counselling", authority `cetcell_mh`, round_no 2, list_type `vacancy` (the Round 1 body
is untouched). Source: State CET Cell "Provisional Seat Matrix for CAP Round 2" (21.11.2026, inbox 1904, 23 pages,
fixed-width text: per college one line per course code + quota letter S / I (IQ) / N (NRI) / A (AIQ — Vikhe Patil and
NKP Salve, whose IQ column is headed "AIQ"), G + P (PwD) lines, 27 '|' fields, Total per college, Grand Total 1,880).
It lists the seats open for Round 2, not the full matrix: every college is below its Round 1 seats. Labels are the Round 1
labels (COLLEGES / SUBJECTS read from maharashtra.py; Round-2 printed names in CET_NAMES, subject code → course). ORP / ORC
cells carry the seat's category ("1VJ", "1NC") → "<category>-Orphan". Checks: headings, date, page numbers, Sr. No, Tot
Res per line, every course's cells = Tot., quota letter vs column, every college = its Total line (27 columns), columns =
Grand Total, orphan A/B 8 + C 7. 2026: 1,880 seats / 1,622 rows / 54 colleges (State 1,086, In-service 273, Institutional
269, NRI 162, AIQ 83, Minority 7; diploma 8). Above Round 1: Grant MD Paediatrics 7 vs 5, GMC Jalgaon MD Paediatrics 2 vs
1 → new_in_round 3. The "Virtual Vacancy for round 2" list (inbox 1903, 825 seats, 53 colleges: seats held by candidates
who did not fill the status-retention form) is outside the matrix (R2 + virtual ≤ Round 1 on every college × course);
it is parsed and checked (per-college Total) but not stored.

## Gujarat Round 2 newly added seats (`gujarat_added_r2.py`)
    /usr/bin/python3 tools/seat_matrix/gujarat_added_r2.py <added.pdf> <round1_dump.json> <cutoffs2025.json> <out.json> [--accept-proposed]
ACPPGMEC "Newly Added seats for MD/MS/DIPLOMA - 02" (21.11.2026, inbox 1895, pinned by SHA-256; 1894 = the 2nd-round
choice-filling advertisement, 21-24.11.2026). Round 1 layout exactly; parsing functions and maps are executed from
gujarat.py. Body "Gujarat — Round 2 — State Counselling" (round_no 2, list_type vacancy), every row new_in_round = seats.
Checks: line = TOT, block = its total line, S.No., 1-MD/MS and Total lines, both p5 summaries, no IQ / diploma lines.
2026: 305 seats, 20 colleges, all MD/MS (MD 219 incl. Anatomy + MS 86; State 187, Institutional 51, Management 47,
NRI 20). New code PLMED (48 seats) is only PROPOSED as Banas Medical College and Research Institute, Palanpur —
confirm, then add it to gujarat.py COLLEGES and drop --accept-proposed.

## Tamil Nadu Round 2 vacancy (`tamil_nadu_round2_vacancy.py`)
    /usr/bin/python3 tools/seat_matrix/tamil_nadu_round2_vacancy.py <vacancy.pdf> <round1_dump.json> <tn_added_r2.json> <cutoffs2025.json> <out.json> [--accept-proposed]
Selection Committee "TENTATIVE VACANCY … AS ON 21-11-2026" (inbox 1918, 67 pages, pinned). Same tables as Round 1 but
upright pages (rotation 0, same column rules), a TOTAL line can run on alone to the next page (p58), no CMC 50% split
pages (CMC 50% stored with category ''), new speciality MD Sports Medicine. Maps executed from tamil_nadu.py. Body
"Tamil Nadu — Round 2 — State Counselling" (round_no 2, list_type vacancy) = the whole Round 2 list (Round 1 vacancies +
added seats); new_in_round = college × course × quota seats above Round 1 (put on the categories that grew).
tamil_nadu_added_r2.py's notice-1152 totals are a cross-check only (government colleges: Round 2 − Round 1 ≤ notice per
course, 197 of 214 visible; only MD General Medicine splits 27 open / 24 service vs the notice's 26 / 25). 2026: 1,790 seats, 61 colleges (govt 892 / self-financing 661 / private universities 237),
new_in_round 387. 13 new colleges (11 district GMCs, Kanyakumari Medical Mission Research Center, Takshashila Medical
College) are only PROPOSED names — confirm, add to tamil_nadu.py NEW_COLLEGES, drop --accept-proposed.

## Himachal Pradesh Round 2 (`himachal_pradesh_round2.py`)
    /usr/bin/python3 tools/seat_matrix/himachal_pradesh_round2.py <vacancy.pdf> <round1_dump.json> <cutoffs2025.json> <out.json> [<increased.pdf>]
Body "Himachal Pradesh — Round 2 — State Counselling" (authority `amru_hp`, round_no 2, list_type vacancy) = (A) AMRU
"Provisional Seat Vacancy for MD/MS/DNB 2nd Round Counselling 2026" (23.11.2026, inbox 1945, pp 1-19: one block per
college × course with nested Category/Seats tables per quota, read by x position) + (B) the increased-seat notice of the
same date (pp 20-25 = inbox 1933, checked text-for-text): increased 50% State Quota MD/MS seats + post-MBBS DNB seats
for in-service candidates, which AMRU says are ADDED to the vacancies. Labels as the Round 1 body; post-MBBS DNB →
`DNB - <course> (Post-MBBS)`, section dnb, In-service Quota (GDO). new_in_round = all of (B) + any vacancy above the
Round 1 seats (none). 2026: 134 vacancies (Direct 34, GDO 41, Management 45, NRI 14) + 92 MD/MS + 22 DNB = 248.


## Telangana Round 2 / Phase 2 vacancies (`telangana_round2.py`) — 2026-11-24
KNRUHS CQ "Vacancies for second phase of counselling" (23.11.2026, inbox 1947): code-based layout (COLL/CRS/FEE S|NS/
SPCAT PHO + 24 category columns). Body "Telangana — Round 2 — State Counselling" (vacancy), 741 seats / 44 colleges,
bridge built like Round 1 (571/571 shared lines identical). College code AIMD (20 seats) is unknown (not in the Phase-1
allotment, Round 1 matrix or 2025 cut-offs) → HELD OUT until its name is confirmed; add it to HOLD→COLLEGES then re-run.

## Uttar Pradesh Round 2 (`uttar_pradesh.py --round 2`) — 2026-12-02
Same reader with `--round 2`: the Round 2 prints ("… Round-2", approved 20 Nov 2026) → body "Uttar Pradesh — Round 2 — State
Counselling" (round_no 2, list_type vacancy). 3,089 MD/MS/Diploma (Govt 727 + Private 2,362) + 117 DNB/Post-MBBS diploma =
3,206 seats, 1,373 lines, 107 colleges; every printed total checked. 9 colleges first seen in Round 2 (`_NEW_COLLEGES_R2`,
named as the UP Round 2 results rows; 6 still wait in Name Matching); MD Palliative Medicine added; a page whose table finder
adds empty spacer columns (p46) is read by the column-heading row. new_in_round = college+course+quota not in Round 1 (271).

## Bihar (`bihar.py`, `bihar_round2.py`) — 2026-12-02
`bihar.py <REV_PGMAC26_SM_R1.pdf> <cutoffs2025.json> <out.json>` → body "Bihar — State Counselling" (authority `bceceb`):
BCECEB revised Round 1 matrix, 5 statements — govt degree 386 (category + F_ female columns → '<CAT>-OPEN|FEMALE'), govt
diploma 10 (open + remote lists merged), in-service Post-MBBS DNB 41 + NBEMS Post-MBBS diploma 63 (DNB Quota, hospital as
printed), private 648 (UR / Muslim or Sikh minority / NRI). 1,148 seats, 58 colleges; DQ (disabled quota) is inside the totals.
`bihar_round2.py <PGMAC26_SM_R2.pdf> <cutoffs2025.json> <out.json>` → body "Bihar — Round 2 — State Counselling" (vacancy):
"Vacant Seat Position for Round-2 Counselling", 647 seats (incl. 13 DQ), 46 colleges. Names follow tools/results/bihar.py.

## Arunachal Pradesh — 2026-12-02 (no reader; 1 scanned page transcribed)
Body "Arunachal Pradesh — State Counselling": DMETR advertisement 16.10.2026, TRIHMS 13 seats (11 MD/MS State Quota, 200-point
roster so no category split; Post-MBBS DNB Emergency Medicine 1 + Diploma Ophthalmology 1, in-service). The 27 Nov Round 2
notice counts FLOAT seats as vacant (virtual vacancy) → not loaded (founder rule: clear vacancy lists only).

## Madhya Pradesh Round 2 vacancies (`madhya_pradesh_round2.py`)
    /usr/bin/python3 tools/seat_matrix/madhya_pradesh_round2.py <govt.pdf> <private.pdf> <round1_rows.json> <cutoffs2025.json> <out.json>
Body "Madhya Pradesh — Round 2 — State Counselling" (authority `dme_mp`, round_no 2, list_type vacancy; the Round 1 body
is never touched). Source: DME MP "VACANCIES IN GOVT / PRIVATE (MD/MS/DNB/POST MBBS PG DIP. Courses) FOR SECOND ROUND …
(Date- 05-12-2026) - Final" (inbox 2506 + 2507, merged into one stored file; the combined 04-12-2026 list, inbox 2508,
was provisional — same totals — and is not loaded). One database-export line per institute × subject: TOTAL_SEATS,
REMAINING_SEATS + 31 category columns. Stored = REMAINING per category: govt INST → State Quota, IN → In-service Quota
(district hospital POSTDIP / POSTDNB → Diploma Quota / DNB Quota, all in the IN columns, as Round 1); private NON_INST →
State Quota (Non-Institutional), INST → State Quota (Institutional), IN → In-service Quota (Institutional), NRI → NRI
Quota; HC → "-PwD". SUBJECTS / DIPLOMA / HOSPITALS come from madhya_pradesh.py. new_in_round = TOTAL_SEATS − Round 1
seats of the same college + course (round1_rows.json = seatmatrix-dump smraw= of the Round 1 body). Checks: title + 40
headings per page, categories = REMAINING per line, every column = printed Total, line counts, new seats per college =
the "*NN New Seats Added in …" footnotes. 2026: Govt 228 lines, 834 seats, 580 vacant (78 new); Private 223 lines,
1,627 seats, 1,351 vacant (214 new) = 1,931 vacancies (State 393, In-service 167, Diploma 19, DNB 1, Non-Inst 651,
Inst 239, In-service Inst 233, NRI 228), 292 new_in_round. All 2,169 Round 1 seats are on the Round 2 lines.

## Kerala Phase 3 newly added seats (`kerala_added_p3.py`) — 2026-12-08
    /usr/bin/python3 tools/seat_matrix/kerala_added_p3.py <category_2492.pdf> <minority_2493.pdf> <cutoffs2025.json> <out.json>
CEE Kerala REVISED lists (both pinned by SHA-256): inbox 2492 "Category-wise … Newly Added Seats (Available from Third Phase
Onward)" — the GO annexure layout (Government 8 / SF Non Minority 66 / SF Minority 65, each group's Summary checked) — and
inbox 2493 "Minority and NRI Quota Seats in Self Financing Medical Colleges (Newly Added)" (Minority 21, NRI (Minority) 0,
NRI (Open) 26 = GRAND TOTAL 47). Earlier versions 2452 / 2453 (Sree Narayana instead of Sree Gokulam) superseded, never
loaded. COLLEGES / COURSES / FAMILY / cat_match executed from kerala.py (+ "M D Anatomy[AT]" → MD/MS - Anatomy); minority
list's short names in MIN_NAMES. Quotas: Government Quota / Private Quota (categories as printed), Private Quota - Minority
(category = the college's one 2025 minority code: MES MM, Jubilee + MOSC AC), NRI Quota (NR), NRI Quota - Minority.
Body "Kerala — Added seats (Phase 3) — State Counselling" (round_no 3, list_type `additional` — never read as a "seats
left" vacancy list), new_in_round = seats; PDF stored = 2492 + 2493 merged. 2026: 186 seats / 154 rows / 11 colleges
(151 on college × course lines already in Phase 1, 35 open new ones); 146 linked to a 2025 cut-off.

## Rajasthan Round 3 (`rajasthan_round3.py`) — 2026-12-08
    /usr/bin/python3 tools/seat_matrix/rajasthan_round3.py <mdms_r3.pdf> <diploma_dnb_r3.pdf> <round1_smraw.json> <cutoffs2025.json> <out.json>
Body "Rajasthan — Round 3 — State Counselling" (authority `ruhs`, round_no 3, list_type vacancy). RUHS "Round - 3 Provisional
Seat Matrix … 04.12.2026" (inbox 2484, 3 pages, MD/MS) + "Round-3 Provisional Seat Matrix for Post MBBS Diploma …" (inbox 2485,
diploma + DNB, in-service), merged into one stored PDF. Round 2 layout; maps from rajasthan.py + NEW_COLLEGES from
rajasthan_round2.py (ast). Colleges not in the 2025 cut-offs take their type from the page (p2 = Private Institute — Round 2
stored JIET / Vyas State + Mgmt rows as Government). Checks: titles, S.No 1-32, every college group = its Total, every line,
every column = the printed Total Seats row (p1 35 / p2 45 columns), p3 per course + split + totals, diploma rows + every
column of the Total Seat row, DNB row. 2026: 1,591 seats / 568 rows / 45 colleges (Govt+Society+RUHS 101, private 1,432 —
AI 513, State 720, Mgmt 199 — diploma 58, DNB 0); new_in_round 264 (above Round 1, incl. the 4 Round-2 colleges).

## Haryana Round 3 (`haryana_round3.py`) — 2026-12-08
    /usr/bin/python3 tools/seat_matrix/haryana_round3.py <matrix.pdf> <round1_smraw.json> <cutoffs2025.json> <out.json>
Body "Haryana — Round 3 — State Counselling" (authority `dmer_hr`, round_no 3, list_type vacancy). "Tentative seat matrix for
round-3 … as on 04-12-2026 5:30 PM" (inbox 2477, 6 pages). Same table and maps as haryana.py, but the print CLIPS long names:
a name must equal a map key or be the clipped prefix of exactly one key (≥ 20 chars); 1-3 letters spilling into the next
cell ("…Anaesthesiolog" | "y0", "…COLLEGE OF MEDI" | "CMD - …") are moved back. Every table row must be heading or data.
No grand total is printed: checks = every line's categories = its Total, and an independent text-layer re-add (223 lines ×
46 cells, sum 614 = 2 × 307). 2026: 307 seats / 259 rows / 21 colleges (MD/MS 283, Post-MBBS DNB + diploma 24); new_in_round 0.

## Uttarakhand Round 3 (`uttarakhand_round3.py`) — 2026-12-08
    /usr/bin/python3 tools/seat_matrix/uttarakhand_round3.py <aiq.pdf> <state.pdf> <nri.pdf> <round1_smraw.json> <cutoffs2025.json> <out.json>
Body "Uttarakhand — Round 3 — State Counselling" (authority `hnbumu`, round_no 3, list_type vacancy) = the Vacant seats of the
HNBUMU Round-III (Tentative) matrices (inbox 2511 All India-Open 174 = 67 + 94 + 13, 2512 State Quota — ONLY GMC Haldwani,
roster 1-41, 2513 NRI 19 = 16 + 3; made 06.12.2026, no printed date). Checks the Round-III titles, then runs uttarakhand.py
(all its checks) and keeps its vacant output. 2026: 77 vacant seats / 54 rows / 4 colleges (All India-Open 50, State 15,
NRI 12); full Round-III matrix 234 = 174 + 41 + 19, nothing above Round 1 (new_in_round 0).

## Jammu & Kashmir DNB Round 2 (`jammu_kashmir_dnb_round2.py`) — 2026-12-09
    /usr/bin/python3 tools/seat_matrix/jammu_kashmir_dnb_round2.py <bopee_dnb_r2.pdf> <round1_smraw.json> <out.json>   (POST=1 → staging)
Body "Jammu & Kashmir — DNB — Round 2 — State Counselling" (authority `jk_bopee`, round_no 2, list_type vacancy, sort_order 2;
the Round 1 DNB body "Jammu & Kashmir — DNB — State Counselling" is never touched). J&K BOPEE "SEAT MATRIX OF NEET PG DNB
COURSES … SECOND ROUND OF ONLINE COUNSELLING", V 2.0, 09-12-2026 (inbox 2540, archive doc 1302, sha256 pinned). Round 1
layout: INTAKE (p3: "UT") = the Round 1 line, unchanged; OM / CAT+UT OF LADAKH / CAT-POOL now hold the seats available for
Round 2, colour-coded — OM dark-red = Round 1 shortfall (SF-1R-OLC), OM blue = OM left vacant, CAT green = reserved left
vacant, CAT-POOL blue (DNB only) = reserved vacancies on lines whose Round 1 seat was OM. p4: seats | 1R-OLC (allotted) |
VACANT | SF-1R-OLC | SEATS FOR 2R-OLC (= VACANT + SF). Stored = the 2R seats per hospital × course: OM, and reserved as
"Reserved (CAT & UT Ladakh)" (categories only state-wide); category_code = PDF column (OM / CAT / CAT-POOL). Names, quota
(DNB Quota (In-service)), row section dnb and courses exactly as Round 1 (DNB / DIP maps read from jammu_kashmir_dnb.py;
hospital = Round 1 name of the same institution code). Checks: headings, every code / course in Round 1 with the same
INTAKE and every Round 1 line printed, seat-cell colours, columns = TOTAL row, the hidden white legend under each TOTAL
(VACANT / 1R-OLC / SF1 / 2RC) = p4, p4 rows + columns, OM red = OM SF, OM blue = OM VACANT, CAT + POOL = reserved VACANT,
reserved SF = 0. 2026: 51 seats / 49 rows / 12 hospitals — Post-MBBS DNB 30 (OM 3 + reserved 27 = 22 CAT + 5 CAT-POOL) +
Post-MBBS Diploma 21 (OM 6 = 3 SF + 3 vacant, reserved 15); new_in_round 0.

## Telangana in-service mop-up vacancies (`telangana_mopup.py`) — 2026-12-10
    /usr/bin/python3 tools/seat_matrix/telangana_mopup.py <mopup.pdf> <round2_body_dump.json> <cutoffs2025.json> <out.json>
KNRUHS CQ "Vacancies for Mop Up Phase of Counselling" (10.12.2026, inbox 2543, file title "Vacancies_for_P3"), same
code layout as Phase 2. Every line is FEE 'S' (in-service mop-up, news 698) — the reader stops on any NS line. Own body
"Telangana — In-Service Mop-Up — State Counselling" (round_no 3, list_type vacancy, tab label "In-service Mop-Up",
public note "in-service candidates only"); Round 1 / Round 2 bodies untouched. 329 seats (In-service 307 + Muslim
minority 22), 299 lines, 41 colleges (all matched in the College Database, incl. AIMD = Arundathi, now named in
tools/results/telangana.py); 16 seats not on the Phase 2 list (freed after Phase 2, e.g. the not-reported in-service
candidate of the 10.12 free-exit list, inbox 2541 — that 1-row list is not a merit list and is not loaded).
round_label is cut at 80 characters by the ingest — keep it short.

## Tripura Round 3 (`tripura_round3.py`) — 2026-12-14
    /usr/bin/python3 tools/seat_matrix/tripura_round3.py <round3.pdf> <round1_rows.json> <round2_rows.json> <cutoffs2025.json> <out.json>
Body "Tripura — Round 3 — State Counselling" (authority `dme_tripura`, round_no 3, list_type vacancy). "Seat Matrix of Round-3 …
DATE- 13-12-2026" (inbox 2559, news 710, sha256 pinned): five tables again (AGMC, TMC, IGM Hospital NBEMS diplomas, Modern
Psychiatric Hospital DNB, LGBRIMH Tezpur DNB Psychiatry). Maps from tripura.py + tripura_round2.py PROPOSED_COURSES (ast).
new_in_round vs the larger of Round 1 / Round 2 per college + course (DNB lines 0 — the body dumps leave DNB out).
Checks: sha256, title, headings, Sl No, row = Total, every table column = its Total line, grand total 46.
2026: 46 seats / 39 rows (AGMC 29, TMC 10, IGM diplomas 5, DNB 2); 13 lines printed 0; new_in_round 0.

## Puducherry Round 3 vacancies (`puducherry_round3.py`) — 2026-12-14
    /usr/bin/python3 tools/seat_matrix/puducherry_round3.py <vacancy.pdf> <round1_rows.json> <round2_rows.json> <cutoffs2025.json> <out.json>
Body "Puducherry — Round 3 — State Counselling" (authority `centac`, round_no 3, list_type vacancy, tab label "Round 3 Vacancies").
CENTAC "LIST OF VACANCIES IN PG MEDICAL COURSES AFTER ROUND 2)" dated 12-12-2026 (inbox 2549, text layer, sha256 pinned):
IGMC&RI / PIMS / SMVMC Government Quota (GEN OBC MBC EBC BCM SC ST BT | Total | PWD FF ESM MSP) + PIMS / SMVMC Management Quota
(Total only); SVMC not printed; no grand total → every GQ line's categories = its Total + a text-layer re-add. Labels as the
earlier Puducherry bodies (Management Quota category OPEN); horizontal seats counted, not stored; cutoff_category blanked
(as the Round 2 vacancy body). 2026: 81 seats / 58 rows (GQ 32 = IGMCRI 6 + PIMS 11 + SMVMC 15; MQ 49 = PIMS 15 + SMVMC 34);
horizontal PWD 8 / FF 3 / ESM 1 / MSP 2, of which 3 sit on Total-0 lines (PIMS Pathology MSP, SMVMC Gen Med + Ortho PWD).

## Rajasthan added seats Round 3 — Sudha Medical College (`rajasthan_added_r3.py`) — 2026-12-14
    /usr/bin/python3 tools/seat_matrix/rajasthan_added_r3.py <sudha_r3.pdf> <round3_smraw.json> <cutoffs2025.json> <out.json>
Body "Rajasthan — Added seats (Round 3) — State Counselling" (authority `ruhs`, round_no 3, list_type `additional` like
Kerala's added-seats body, tab label "Round 3 Added Seats"), new_in_round = seats. RUHS "Round - 3 Provisional Seat Matrix …
Seats of Sudha Medical College 12.12.2026" (inbox 2555, news 707). The 04.12 Round 3 vacancy body is untouched; the printed
all-college columns (private total / AI / State / Mgmt and Govt+Society+RUHS+Pvt per course) are checked = Round 3 body +
Sudha (private = AI + State + Mgmt rows not of a Government Institute; smraw dump). College = College Database
"Sudha Medical College and Hospital, Kota" (id 2681; new — no 2025 cut-off). 2026: 44 seats / 29 rows (AI 15, State 22,
Mgmt 7) in 11 courses. Fees (inbox 2556) loaded into pg_fees with replace:false (29 lines, RJ full first-year convention).
