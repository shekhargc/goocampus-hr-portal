"""NEET-PG counselling Seat Matrix — raw authority data (founder 2026-09-30).

Stores an announced authority seat matrix (All India MCC first) EXACTLY as the
authority published it — college/course names verbatim, NOT matched to our 2025
college master (that mapping is a later backend job, keyed on the stable college
code). Kept fully separate from pg_college_master / pg_cutoffs so there is zero
risk to the predictor data.

Two tables:
  pg_seat_matrix         — one row per (college, course) line the authority lists
  pg_seat_matrix_source  — one row per (counselling_body, academic_year): the
                           original PDF (BYTEA) + load stats, so the dashboard can
                           offer "View the official authority PDF".
"""
import logging
from db import get_db


def ensure_pg_seat_matrix():
    conn = get_db()
    try:
        conn.execute('''CREATE TABLE IF NOT EXISTS pg_seat_matrix (
            id SERIAL PRIMARY KEY,
            counselling_body TEXT NOT NULL DEFAULT 'All India MCC',
            academic_year TEXT NOT NULL DEFAULT '2026-27',
            sl_no INTEGER,
            college_code TEXT DEFAULT '',
            state TEXT DEFAULT '',
            college_name TEXT DEFAULT '',
            category TEXT DEFAULT '',
            course_name TEXT DEFAULT '',
            seats INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''')
        conn.execute("CREATE INDEX IF NOT EXISTS idx_seat_matrix_body_year "
                     "ON pg_seat_matrix (counselling_body, academic_year)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_seat_matrix_state ON pg_seat_matrix (state)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_seat_matrix_category ON pg_seat_matrix (category)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_seat_matrix_code ON pg_seat_matrix (college_code)")

        conn.execute('''CREATE TABLE IF NOT EXISTS pg_seat_matrix_source (
            id SERIAL PRIMARY KEY,
            counselling_body TEXT NOT NULL DEFAULT 'All India MCC',
            academic_year TEXT NOT NULL DEFAULT '2026-27',
            source_file_name TEXT DEFAULT '',
            pdf_name TEXT DEFAULT '',
            pdf_data BYTEA,
            pdf_content_type TEXT DEFAULT 'application/pdf',
            row_count INTEGER DEFAULT 0,
            college_count INTEGER DEFAULT 0,
            total_seats INTEGER DEFAULT 0,
            notes TEXT DEFAULT '',
            uploaded_by TEXT DEFAULT '',
            uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''')
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_seat_matrix_source "
                     "ON pg_seat_matrix_source (counselling_body, academic_year)")
        # Explicit authority link (so a matrix ties to a counselling authority by its stable
        # code, not a fuzzy name match). (founder 2026-10-06)
        conn.execute("ALTER TABLE pg_seat_matrix ADD COLUMN IF NOT EXISTS authority_code TEXT DEFAULT ''")
        conn.execute("ALTER TABLE pg_seat_matrix_source ADD COLUMN IF NOT EXISTS authority_code TEXT DEFAULT ''")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_seat_matrix_auth ON pg_seat_matrix (authority_code)")
        # Backfill the existing All-India/MCC data to the 'mcc' authority (idempotent).
        # NB: no literal % in LIKE (psycopg2 would choke with no bound params) — use strpos.
        _mcc_where = ("WHERE COALESCE(authority_code,'')='' AND "
                      "(strpos(upper(COALESCE(counselling_body,'')),'MCC')>0 "
                      "OR strpos(upper(COALESCE(counselling_body,'')),'ALL INDIA')>0)")
        # Final MCC 2026 matrix comes as 3 files (AIQ / CIQ / Deemed) with quota + category per
        # row, and each seat is bridged to last year's cut-off (or flagged "new in 2026").
        # A later upload can supersede an older (provisional) one without deleting it.
        # (founder 2026-10-15)
        for col, typ in (('section', "TEXT DEFAULT ''"), ('institute_type', "TEXT DEFAULT ''"),
                         ('quota', "TEXT DEFAULT ''"), ('category_code', "TEXT DEFAULT ''"),
                         ('course_code', "TEXT DEFAULT ''"), ('cutoff_institute', "TEXT DEFAULT ''"),
                         ('cutoff_course', "TEXT DEFAULT ''"), ('cutoff_quota', "TEXT DEFAULT ''"),
                         ('cutoff_category', "TEXT DEFAULT ''"), ('has_cutoff', 'INTEGER'),
                         ('new_reason', "TEXT DEFAULT ''"), ('cr_r1', 'INTEGER'), ('cr_r2', 'INTEGER'),
                         ('cr_r3', 'INTEGER'), ('cr_closing', 'INTEGER'), ('cutoff_fee', 'NUMERIC(14,2)')):
            conn.execute(f"ALTER TABLE pg_seat_matrix ADD COLUMN IF NOT EXISTS {col} {typ}")
        # display_label (founder 2026-11-19): the tab text the website shows instead of the body-name suffix,
        # e.g. "Competent Authority Quota" — the body name (a key in rankings, Desk, fees…) never changes.
        for col, typ in (('superseded', 'INTEGER DEFAULT 0'), ('section', "TEXT DEFAULT ''"),
                         ('sort_order', 'INTEGER DEFAULT 0'), ('display_label', "TEXT DEFAULT ''"),
                         ('public_note', "TEXT DEFAULT ''")):   # caveat the website shows under the list (2026-11-29)
            conn.execute(f"ALTER TABLE pg_seat_matrix_source ADD COLUMN IF NOT EXISTS {col} {typ}")
        # Later counselling ROUNDS (founder 2026-11-11): Round 1 = the full matrix (round_no 1, as before).
        # A later round's seat list (e.g. MCC Round 2 "clear vacancy") is stored as its OWN body with
        # round_no 2.., list_type ('vacancy' / 'virtual_vacancy') and superseded=2, so every full-matrix
        # feature (rankings, recommended lists, Desk, predictor bridge, health, MCC headline) — which all
        # read superseded=0 — never sees it. Only the seat-matrix screen shows it, behind a Round switch.
        # new_in_round = seats on that line that are NEWLY ADDED in this round (from the authority's
        # "newly added seats" file); pdf_body = serve another body's PDF (one file split into sections).
        for col, typ in (('round_no', 'INTEGER DEFAULT 1'), ('round_label', "TEXT DEFAULT ''"),
                         ('list_type', "TEXT DEFAULT ''"), ('pdf_body', "TEXT DEFAULT ''")):
            conn.execute(f"ALTER TABLE pg_seat_matrix_source ADD COLUMN IF NOT EXISTS {col} {typ}")
        conn.execute("ALTER TABLE pg_seat_matrix ADD COLUMN IF NOT EXISTS new_in_round INTEGER DEFAULT 0")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_seat_matrix_quota ON pg_seat_matrix (quota)")
        conn.execute("UPDATE pg_seat_matrix SET authority_code='mcc' " + _mcc_where)
        conn.execute("UPDATE pg_seat_matrix_source SET authority_code='mcc' " + _mcc_where)
        conn.commit()
        logging.info("pg_seat_matrix tables ensured")
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logging.error(f"ensure_pg_seat_matrix: {e}")
    finally:
        try: conn.close()
        except Exception: pass
