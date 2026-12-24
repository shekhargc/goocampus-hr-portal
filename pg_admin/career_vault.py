"""International Career dashboard: Phase 2 + 3 (founder 2026-11-19).

Phase 2: the doctor's own career file, shared by every country pathway.
  · "What are you planning?": NEET-PG / international / both / undecided + target countries (pg_career_plan)
  · My Documents: the doctor uploads passport, degree, internship, registration, experience letters…
    (pg_doctor_documents; files in R2 under career-docs/<user_id>/…, never on Render's disk; download = a
    120-second signed link). A doctor removing a document only hides it (deleted_at); the file is kept.
  · Portfolio: structured entries per section (education, experience, licences, exams, publications,
    conferences, courses, skills, languages, awards) in pg_portfolio. The section blueprint (fields + types)
    is served with the data, so the website renders the forms generically (same idea as the profile blueprint).
  · CV: GET /api/pg/my/cv assembles profile + portfolio into one CV object; the website renders/prints it.
Phase 3: Conferences & Events: team-managed list (pg_conferences, admin page /admin/pg/conferences);
  doctors filter by country / speciality and mark interested / attending / attended (pg_conference_saves).
  "Attended" can be copied into the portfolio's Conferences section.

Same doctor login (X-PG-Key + Bearer) and the same International gate as the e-books / planner.
"""
import hashlib
import json
import logging
import re
import uuid
from datetime import date

from flask import request, jsonify

from db import get_db

logger = logging.getLogger(__name__)
_READY = {'done': False}

PLANS = {'neet_pg': 'NEET-PG in India', 'international': 'Work or train abroad',
         'both': 'Both: NEET-PG and abroad', 'india_pg': 'Doing my PG in India', 'undecided': 'Not sure yet'}
# "What are you working on?" — asked once right after the OTP login, before the dashboard (founder 2026-12-24); a doctor
# may tick several. It decides which dashboard opens first; the Portfolio is common to all of them.
GOALS = {'neet_pg': 'NEET PG counselling', 'india_pg': 'Doing my PG in India',
         'international': 'Work or train abroad', 'undecided': 'Not sure yet'}
COUNTRIES = {'uae': 'UAE', 'saudi': 'Saudi Arabia', 'australia': 'Australia', 'uk': 'United Kingdom',
             'qatar': 'Qatar', 'germany': 'Germany', 'canada': 'Canada', 'usmle': 'USA (USMLE)', 'oman': 'Oman', 'other': 'Other'}

CONF_COUNTRIES = {'india': 'India', **COUNTRIES}   # conferences: India events too (founder 2026-12-17)

# What a doctor typically needs for licensing / PSV abroad. 'core' = shown as the checklist.
DOC_TYPES = [
    ('passport', 'Passport (first + last page)', True),
    ('photo', 'Passport-size photo (white background)', True),
    ('mbbs_degree', 'MBBS degree certificate', True),
    ('mbbs_marks', 'MBBS mark sheets / transcript', True),
    ('internship', 'Internship completion certificate', True),
    ('internship_abroad', 'Internship certificate from the country of MBBS (FMG)', False),
    ('fmge', 'FMGE pass certificate (NBEMS, for foreign medical graduates)', False),
    ('registration', 'Medical council registration (NMC / State)', True),
    ('good_standing', 'Good Standing certificate', True),
    ('experience', 'Experience letters (each job)', True),
    ('pg_degree', 'PG degree (MD / MS / DNB)', False),
    ('pg_registration', 'PG registration (additional qualification)', False),
    ('bls', 'BLS / life-support certificate (valid)', False),
    ('english_test', 'English test result (OET / IELTS)', False),
    ('licence_exam', 'Licensing exam result (e.g. DHA / Prometric)', False),
    ('dataflow', 'DataFlow (PSV) verification report', False),
    ('cv', 'CV (signed)', False),
    ('contract', 'Job offer / employment contract', False),
    ('police', 'Police clearance certificate', False),
    ('other', 'Other document', False),
]
_DOC_CODES = {c for c, _l, _k in DOC_TYPES}
# My Career File → Documents (founder 2026-12-22): per pathway, the COMMON documents every pathway needs first, then the
# documents that pathway's planner steps add. One upload counts everywhere (Career File + every planner step).
COMMON_DOCS = ('passport', 'photo', 'mbbs_degree', 'mbbs_marks', 'internship', 'registration', 'good_standing',
               'experience')
FMG_DOCS = ('internship_abroad', 'fmge')          # common too, for doctors whose MBBS was abroad
CONF_PREVIEW = 5                                   # free conference preview when the paid locks are on
_ALLOWED = {'application/pdf': 'pdf', 'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp'}
MAX_DOC_BYTES = 10 * 1024 * 1024

# Portfolio blueprint: field types text | textarea | month (YYYY-MM) | year | number | url | select | tags
PORTFOLIO = [
    {'key': 'education', 'label': 'Education', 'fields': [
        {'key': 'degree', 'label': 'Degree', 'type': 'select', 'options': ['MBBS', 'MD', 'MS', 'DNB', 'DM', 'MCh', 'Diploma', 'Fellowship', 'Other'], 'required': True},
        {'key': 'speciality', 'label': 'Speciality (for PG)', 'type': 'text'},
        {'key': 'institution', 'label': 'College / institution', 'type': 'text', 'required': True},
        {'key': 'university', 'label': 'University', 'type': 'text'},
        {'key': 'from', 'label': 'From', 'type': 'month'}, {'key': 'to', 'label': 'To', 'type': 'month'},
        {'key': 'note', 'label': 'Notes (thesis, distinctions)', 'type': 'textarea'}]},
    {'key': 'experience', 'label': 'Clinical experience', 'fields': [
        {'key': 'role', 'label': 'Role / designation', 'type': 'text', 'required': True},
        {'key': 'department', 'label': 'Department', 'type': 'text'},
        {'key': 'hospital', 'label': 'Hospital', 'type': 'text', 'required': True},
        {'key': 'city', 'label': 'City', 'type': 'text'},
        {'key': 'from', 'label': 'From', 'type': 'month', 'required': True},
        {'key': 'to', 'label': 'To (blank = current)', 'type': 'month'},
        {'key': 'duties', 'label': 'Main duties / procedures', 'type': 'textarea'}]},
    {'key': 'licences', 'label': 'Registrations & licences', 'fields': [
        {'key': 'body', 'label': 'Council / regulator', 'type': 'text', 'required': True},
        {'key': 'number', 'label': 'Registration no.', 'type': 'text'},
        {'key': 'kind', 'label': 'Type', 'type': 'select', 'options': ['Permanent', 'Provisional', 'Eligibility letter', 'Licence', 'Other']},
        {'key': 'issued', 'label': 'Issued', 'type': 'month'}, {'key': 'valid_to', 'label': 'Valid until', 'type': 'month'}]},
    {'key': 'exams', 'label': 'Exams & English tests', 'fields': [
        {'key': 'exam', 'label': 'Exam', 'type': 'text', 'required': True},
        {'key': 'result', 'label': 'Score / result', 'type': 'text'},
        {'key': 'date', 'label': 'Date', 'type': 'month'}, {'key': 'valid_to', 'label': 'Valid until', 'type': 'month'}]},
    {'key': 'publications', 'label': 'Publications & research', 'fields': [
        {'key': 'title', 'label': 'Title', 'type': 'text', 'required': True},
        {'key': 'journal', 'label': 'Journal / venue', 'type': 'text'},
        {'key': 'year', 'label': 'Year', 'type': 'year'}, {'key': 'role', 'label': 'Your role (author no.)', 'type': 'text'},
        {'key': 'link', 'label': 'Link / DOI', 'type': 'url'}]},
    {'key': 'conferences', 'label': 'Conferences & presentations', 'fields': [
        {'key': 'name', 'label': 'Conference', 'type': 'text', 'required': True},
        {'key': 'kind', 'label': 'Participation', 'type': 'select', 'options': ['Attended', 'Poster', 'Oral paper', 'Speaker', 'Organiser']},
        {'key': 'place', 'label': 'City / country', 'type': 'text'}, {'key': 'date', 'label': 'Date', 'type': 'month'},
        {'key': 'cpd', 'label': 'CPD / CME points', 'type': 'number'}]},
    {'key': 'courses', 'label': 'Courses & certifications', 'fields': [
        {'key': 'name', 'label': 'Course (BLS, ACLS, …)', 'type': 'text', 'required': True},
        {'key': 'provider', 'label': 'Provider', 'type': 'text'},
        {'key': 'date', 'label': 'Completed', 'type': 'month'}, {'key': 'valid_to', 'label': 'Valid until', 'type': 'month'}]},
    {'key': 'skills', 'label': 'Clinical skills & procedures', 'fields': [
        {'key': 'skill', 'label': 'Skill / procedure', 'type': 'text', 'required': True},
        {'key': 'level', 'label': 'Level', 'type': 'select', 'options': ['Observed', 'Assisted', 'Performed under supervision', 'Independent']},
        {'key': 'count', 'label': 'Approx. number done', 'type': 'number'}]},
    {'key': 'languages', 'label': 'Languages', 'fields': [
        {'key': 'language', 'label': 'Language', 'type': 'text', 'required': True},
        {'key': 'level', 'label': 'Level', 'type': 'select', 'options': ['Basic', 'Conversational', 'Fluent', 'Native']}]},
    {'key': 'awards', 'label': 'Awards & achievements', 'fields': [
        {'key': 'title', 'label': 'Award', 'type': 'text', 'required': True},
        {'key': 'by', 'label': 'Given by', 'type': 'text'}, {'key': 'year', 'label': 'Year', 'type': 'year'}]},
]
for _s in PORTFOLIO:
    _s.setdefault('group', 'core')
# founder 2026-12-08: one common Portfolio for every doctor (India + International) — a PG resident uses it as their
# personal portfolio manager after counselling; pathway groups add only what that pathway needs.
PORTFOLIO += [
    {'key': 'thesis', 'label': 'PG thesis', 'group': 'pg_residency', 'fields': [
        {'key': 'title', 'label': 'Thesis title', 'type': 'text', 'required': True},
        {'key': 'guide', 'label': 'Guide', 'type': 'text'},
        {'key': 'department', 'label': 'Department', 'type': 'text'},
        {'key': 'status', 'label': 'Status', 'type': 'select', 'options': ['Topic chosen', 'Protocol approved', 'Data collection', 'Writing', 'Submitted', 'Accepted']},
        {'key': 'submitted', 'label': 'Submitted', 'type': 'month'},
        {'key': 'note', 'label': 'Notes', 'type': 'textarea'}]},
    {'key': 'rotations', 'label': 'Postings & rotations', 'group': 'pg_residency', 'fields': [
        {'key': 'department', 'label': 'Department / unit', 'type': 'text', 'required': True},
        {'key': 'hospital', 'label': 'Hospital', 'type': 'text'},
        {'key': 'from', 'label': 'From', 'type': 'month', 'required': True},
        {'key': 'to', 'label': 'To (blank = current)', 'type': 'month'},
        {'key': 'note', 'label': 'What you did / learned', 'type': 'textarea'}]},
    {'key': 'presentations', 'label': 'Academic presentations', 'group': 'pg_residency', 'fields': [
        {'key': 'kind', 'label': 'Type', 'type': 'select', 'options': ['Journal club', 'Seminar', 'Case presentation', 'Grand round', 'Other'], 'required': True},
        {'key': 'title', 'label': 'Topic', 'type': 'text', 'required': True},
        {'key': 'date', 'label': 'Date', 'type': 'month'}]},
    {'key': 'teaching', 'label': 'Teaching', 'group': 'pg_residency', 'fields': [
        {'key': 'topic', 'label': 'Topic', 'type': 'text', 'required': True},
        {'key': 'audience', 'label': 'Taught', 'type': 'select', 'options': ['MBBS students', 'Interns', 'Nurses', 'Junior residents', 'Other']},
        {'key': 'date', 'label': 'Date', 'type': 'month'}]},
    {'key': 'referees', 'label': 'Referees', 'group': 'international', 'pathways': ['uae', 'saudi', 'australia'], 'fields': [
        {'key': 'name', 'label': 'Name', 'type': 'text', 'required': True},
        {'key': 'designation', 'label': 'Designation', 'type': 'text'},
        {'key': 'hospital', 'label': 'Hospital', 'type': 'text'},
        {'key': 'relation', 'label': 'How they know you', 'type': 'select', 'options': ['Head of department', 'Supervisor', 'Consultant', 'Colleague', 'Other']},
        {'key': 'email', 'label': 'Email', 'type': 'text'},
        {'key': 'phone', 'label': 'Phone', 'type': 'text'}]},
    {'key': 'verification', 'label': 'Document verification', 'group': 'international', 'pathways': ['uae', 'saudi', 'australia'], 'fields': [
        {'key': 'body', 'label': 'Verified by', 'type': 'select', 'options': ['DataFlow', 'EPIC (ECFMG)', 'Other'], 'required': True},
        {'key': 'reference', 'label': 'Reference / case no.', 'type': 'text'},
        {'key': 'status', 'label': 'Status', 'type': 'select', 'options': ['Not started', 'Submitted', 'In progress', 'Completed']},
        {'key': 'date', 'label': 'Date', 'type': 'month'},
        {'key': 'note', 'label': 'Notes', 'type': 'textarea'}]},
]
GROUPS = [('core', 'My portfolio'), ('pg_residency', 'PG residency'), ('international', 'International applications')]
# founder 2026-12-24: the Portfolio should explain itself instead of opening as empty forms — an overview (what a
# portfolio is, why a PG candidate keeps one, how the CV builds itself) + per section: what it is, why it matters, an
# example, and whether it is a "start here" section. Served with the blueprint; the website renders it.
OVERVIEW = {
    'title': 'Your medical portfolio',
    'intro': 'One place for everything you do as a doctor: degrees, postings, exams, thesis, presentations, '
             'conferences and courses. Add things as they happen, and your CV builds itself from them.',
    'why': ['Every job, fellowship and licence asks for the same proof of your training.',
            'Record things as they happen, and your CV is ready in minutes, not weeks.',
            'During PG it keeps your thesis, postings, presentations and CME in one place.',
            'Nothing gets lost: dates, certificates and logbook numbers stay with you.'],
    'how': ['Pick a section and add one entry. Start with Education and Clinical experience.',
            'Keep adding as things happen: a new posting, a conference, a course, a presentation.',
            'Open My CV: it is built from your entries, newest first, ready to download.'],
    'groups': {'core': 'For every doctor.',
               'pg_residency': 'For doctors doing PG (MD / MS / DNB): thesis, postings, presentations and teaching.',
               'international': 'For doctors applying abroad: referees and document verification.'},
}
OVERVIEW_ABROAD = 'Going abroad later? Your CV and documents are already here.'
SECTION_GUIDE = {
    'education': ('Your MBBS and any PG degree, diploma or fellowship, with college and years.',
                  'The first thing every employer, regulator and fellowship checks.',
                  'MBBS, Government Medical College, 2016-2021', True),
    'experience': ('Every job and posting after MBBS: role, department, hospital and dates.',
                   'Experience decides which licence or job you qualify for, and gaps need explaining.',
                   'Junior Resident, General Medicine, District Hospital, Jan 2023 - Dec 2023', True),
    'licences': ('Your medical council registrations and any licence from another country.',
                 'Proof that you are allowed to practise; asked for in every application.',
                 'State Medical Council, permanent registration', True),
    'exams': ('NEET PG and any other exam or English test you have taken, with scores.',
              'Licensing bodies and programmes ask for exact scores and dates; English tests expire.',
              'NEET PG 2026, rank 12,345; IELTS Academic 7.5', False),
    'publications': ('Papers, case reports and research you have authored.',
                     'Publications set you apart for PG seats, jobs and fellowships.',
                     'Case report in a national journal, 2025, 2nd author', False),
    'conferences': ('Conferences and CMEs you attended or presented at, with CPD points.',
                    'Shows you keep learning; CPD points count towards renewals in many countries.',
                    'National conference of your speciality, poster presentation', False),
    'courses': ('Certified courses such as BLS, ACLS, PALS or ATLS.',
                'Many jobs need valid BLS / ACLS; note the expiry so you renew in time.',
                'ACLS, American Heart Association, valid until 2027', False),
    'skills': ('Procedures and clinical skills, with roughly how many you have done.',
               'Employers and supervisors look for hands-on numbers, not just titles.',
               'Central line insertion, independent, about 40', False),
    'languages': ('Languages you speak, and how well.',
                  'Patient communication matters, especially for jobs abroad.',
                  'English (fluent), Hindi (fluent), Kannada (conversational)', False),
    'awards': ('Prizes, medals, scholarships and distinctions.',
               'A quick way to stand out on a CV.',
               'Gold medal in Pharmacology, 2018', False),
    'thesis': ('Your PG thesis: title, guide, department and where it stands.',
               'A required part of MD / MS / DNB; tracking it keeps submission on time.',
               'Outcomes of early mobilisation after laparotomy, guide Dr. A, submitted', True),
    'rotations': ('Your PG postings: department or unit, hospital and dates.',
                  'Builds the training record that exit exams, jobs and fellowships ask for.',
                  'Emergency Medicine posting, 3 months', True),
    'presentations': ('Seminars, journal clubs and case presentations during PG.',
                      'Departments track these; they also show academic work on your CV.',
                      'Journal club on sepsis guidelines, March 2026', False),
    'teaching': ('Classes and sessions you taught to students, interns or nurses.',
                 'Teaching experience counts for senior residency and faculty posts.',
                 'Taught ECG basics to final-year MBBS students', False),
    'referees': ('Senior doctors who can give you a reference.',
                 'Almost every job abroad asks for 2-3 referees; ask them early.',
                 'Dr. B, Professor of Medicine, your unit head during PG', True),
    'verification': ('Where your documents have been verified (DataFlow, EPIC, others) and the status.',
                     'Verification takes weeks; keeping the reference numbers saves repeat work.',
                     'DataFlow for DHA, case number, completed', False),
}
for _s in PORTFOLIO:
    _g = SECTION_GUIDE.get(_s['key'])
    if _g:
        _s.update(about=_g[0], why=_g[1], example=_g[2], start_here=_g[3])
_SECTIONS = {s['key']: s for s in PORTFOLIO}
CONF_STATUSES = ('interested', 'attending', 'attended')


def ensure(conn):
    if _READY['done']:
        return
    conn.execute("SET LOCAL lock_timeout = '3s'")
    conn.execute('''CREATE TABLE IF NOT EXISTS pg_career_plan (
        user_id INTEGER PRIMARY KEY, plan TEXT DEFAULT '', countries TEXT DEFAULT '[]', note TEXT DEFAULT '',
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS pg_doctor_documents (
        id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL, doc_type TEXT NOT NULL, title TEXT DEFAULT '',
        r2_key TEXT NOT NULL, file_name TEXT DEFAULT '', content_type TEXT DEFAULT '', size INTEGER DEFAULT 0,
        sha256 TEXT DEFAULT '', issued_on DATE, expires_on DATE, note TEXT DEFAULT '', deleted_at TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pg_doctor_documents_user ON pg_doctor_documents (user_id)")
    conn.execute('''CREATE TABLE IF NOT EXISTS pg_portfolio (
        id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL, section TEXT NOT NULL, data TEXT DEFAULT '{}',
        sort_order INTEGER DEFAULT 0, deleted_at TIMESTAMP, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pg_portfolio_user ON pg_portfolio (user_id)")
    conn.execute('''CREATE TABLE IF NOT EXISTS pg_conferences (
        id SERIAL PRIMARY KEY, title TEXT NOT NULL, country TEXT DEFAULT '', city TEXT DEFAULT '', venue TEXT DEFAULT '',
        start_date DATE, end_date DATE, speciality TEXT DEFAULT '', organiser TEXT DEFAULT '', url TEXT DEFAULT '',
        cpd_points TEXT DEFAULT '', fee TEXT DEFAULT '', mode TEXT DEFAULT 'in_person', abstract_deadline DATE,
        description TEXT DEFAULT '', is_active BOOLEAN DEFAULT TRUE, created_by TEXT DEFAULT '',
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS pg_conference_saves (
        user_id INTEGER NOT NULL, conference_id INTEGER NOT NULL, status TEXT DEFAULT 'interested',
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (user_id, conference_id))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS pg_doctor_goals (
        user_id INTEGER PRIMARY KEY, goals TEXT DEFAULT '[]', countries TEXT DEFAULT '[]', skipped BOOLEAN DEFAULT FALSE,
        answered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS pg_portfolio_groups (
        user_id INTEGER NOT NULL, grp TEXT NOT NULL, is_on BOOLEAN NOT NULL DEFAULT TRUE,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (user_id, grp))''')
    conn.commit()
    _READY['done'] = True


def _gated(conn):
    from pg_admin import ebooks as EB
    u, err = EB._doctor(conn)
    if err:
        return None, err
    if not EB.gate(conn, u)[0]:
        return None, (jsonify({'ok': False, 'error': 'not_found'}), 404)
    return u, None


def _pf_gated(conn):
    """Portfolio + CV: own switch (portfolio_mode) OR the International gate (founder 2026-12-08)."""
    from pg_admin import ebooks as EB
    u, err = EB._doctor(conn)
    if err:
        return None, err
    if not EB.portfolio_gate(conn, u):
        return None, (jsonify({'ok': False, 'error': 'not_found'}), 404)
    return u, None


def _run(fn, gate=None):
    """Open a connection, ensure tables, check the doctor + gate, run fn(conn, u) → response."""
    conn = get_db()
    try:
        ensure(conn)
        u, err = (gate or _gated)(conn)
        if err:
            return err
        return fn(conn, u)
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logger.error("career api %s: %s", request.path, e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


def _d(v):
    s = str(v or '').strip()[:10]
    return s if re.match(r'^\d{4}-\d{2}-\d{2}$', s) else None


def _iso(v):
    return v.isoformat() if hasattr(v, 'isoformat') else (str(v) if v else None)


# ── "What are you planning?" ─────────────────────────────────────────────────
def api_plan():
    """GET/POST /api/pg/career/plan {plan: neet_pg|international|both|undecided, countries:[uae,…], note?}"""
    def go(conn, u):
        if request.method == 'POST':
            d = request.get_json(silent=True) or {}
            plan = str(d.get('plan') or '')
            if plan not in PLANS:
                return jsonify({'ok': False, 'error': 'bad_plan'}), 400
            cs = [c for c in (d.get('countries') or []) if c in COUNTRIES][:9]
            conn.execute("INSERT INTO pg_career_plan (user_id, plan, countries, note) VALUES (?, ?, ?, ?) "
                         "ON CONFLICT (user_id) DO UPDATE SET plan = EXCLUDED.plan, countries = EXCLUDED.countries, "
                         "note = EXCLUDED.note, updated_at = CURRENT_TIMESTAMP",
                         (u['id'], plan, json.dumps(cs), str(d.get('note') or '')[:500]))
            conn.commit()
        r = conn.execute("SELECT * FROM pg_career_plan WHERE user_id = ?", (u['id'],)).fetchone()
        return jsonify({'ok': True, 'options': [{'code': k, 'label': v} for k, v in PLANS.items()],
                        'countries_options': [{'code': k, 'label': v} for k, v in COUNTRIES.items()],
                        'plan': r['plan'] if r else None, 'countries': json.loads(r['countries'] or '[]') if r else [],
                        'note': r['note'] if r else '', 'updated_at': _iso(r['updated_at']) if r else None})
    return _run(go)


# ── "What are you working on?" (after the OTP login) ─────────────────────────
def _plan_from_goals(goals):
    intl = 'international' in goals
    if intl and ('neet_pg' in goals or 'india_pg' in goals):
        return 'both'
    if intl:
        return 'international'
    if 'india_pg' in goals:
        return 'india_pg'
    return 'neet_pg' if 'neet_pg' in goals else 'undecided'


def _home(goals, countries, intl_open, pf_open):
    """Which dashboard opens first: counselling (time-critical) > PG portfolio > the first chosen country."""
    if 'neet_pg' in goals:
        return {'page': 'neet_pg'}
    if 'india_pg' in goals and pf_open:
        return {'page': 'portfolio'}
    if 'international' in goals and intl_open:
        return {'page': 'international', 'country': countries[0] if countries else None}
    return {'page': 'home'}


def _has_seat(conn, u):
    """True when My Allotments matches this doctor to a seat (by rank) — used only for a gentle suggestion."""
    try:
        from pg_admin import allotments as AL
        AL.ensure(conn)
        return bool(AL.for_users(conn, [u], include_not_me=False).get(u['id']))
    except Exception:
        try: conn.rollback()
        except Exception: pass
        return False


def api_goals():
    """GET/POST /api/pg/my/goals (X-PG-Key + doctor token; every doctor, NOT behind the International gate).
    POST {goals:[neet_pg|india_pg|international|undecided], countries:[uae,…], note?} or {skip:true} (a skip counts
    as answered: asked=true, skipped=true — not asked again; editable from Settings).
    → {goals, countries, asked, skipped, home:{page: neet_pg|portfolio|international|home, country?}, has_seat,
       suggest ('india_pg' for a doctor matched to a seat who has not ticked it), portfolio_open, international_open}.
    Also keeps the older pg_career_plan.plan / countries in step, so existing pages read the same answer."""
    from pg_admin import ebooks as EB
    conn = get_db()
    try:
        ensure(conn)
        u, err = EB._doctor(conn)
        if err:
            return err
        if request.method == 'POST':
            d = request.get_json(silent=True) or {}
            if d.get('skip'):
                conn.execute("INSERT INTO pg_doctor_goals (user_id, skipped) VALUES (?, TRUE) ON CONFLICT (user_id) DO "
                             "UPDATE SET skipped = TRUE, updated_at = CURRENT_TIMESTAMP", (u['id'],))
            else:
                goals = [g for g in dict.fromkeys(d.get('goals') or []) if g in GOALS]
                if not goals:
                    return jsonify({'ok': False, 'error': 'pick_one'}), 400
                cs = [c for c in dict.fromkeys(d.get('countries') or []) if c in COUNTRIES][:9]
                conn.execute("INSERT INTO pg_doctor_goals (user_id, goals, countries, skipped) VALUES (?, ?, ?, FALSE) "
                             "ON CONFLICT (user_id) DO UPDATE SET goals = EXCLUDED.goals, countries = EXCLUDED.countries, "
                             "skipped = FALSE, updated_at = CURRENT_TIMESTAMP", (u['id'], json.dumps(goals), json.dumps(cs)))
                conn.execute("INSERT INTO pg_career_plan (user_id, plan, countries) VALUES (?, ?, ?) ON CONFLICT (user_id) "
                             "DO UPDATE SET plan = EXCLUDED.plan, countries = EXCLUDED.countries, updated_at = CURRENT_TIMESTAMP",
                             (u['id'], _plan_from_goals(goals), json.dumps(cs)))
                if str(d.get('note') or '').strip():   # e.g. "entry: international-login; utm_source=…" (website)
                    conn.execute("UPDATE pg_career_plan SET note = ? WHERE user_id = ?",
                                 (str(d['note']).strip()[:500], u['id']))
            conn.commit()
        r = conn.execute("SELECT * FROM pg_doctor_goals WHERE user_id = ?", (u['id'],)).fetchone()
        goals = json.loads(r['goals'] or '[]') if r else []
        cs = json.loads(r['countries'] or '[]') if r else []
        intl_open, pf_open = bool(EB.gate(conn, u)[0]), bool(EB.portfolio_gate(conn, u))
        seat = _has_seat(conn, u)
        return jsonify({'ok': True, 'options': [{'code': k, 'label': v} for k, v in GOALS.items()],
                        'countries_options': [{'code': k, 'label': v} for k, v in COUNTRIES.items()],
                        'goals': goals, 'countries': cs, 'asked': bool(r), 'skipped': bool(r and r['skipped']),
                        'home': _home(goals, cs, intl_open, pf_open), 'has_seat': seat,
                        'suggest': 'india_pg' if seat and 'india_pg' not in goals else None,
                        'portfolio_open': pf_open, 'international_open': intl_open,
                        'updated_at': _iso(r['updated_at']) if r else None})
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        logger.error("my goals: %s", e)
        return jsonify({'ok': False, 'error': 'server_error'}), 500
    finally:
        conn.close()


# ── My Documents ─────────────────────────────────────────────────────────────
def _doc_out(r):
    return {'id': r['id'], 'doc_type': r['doc_type'], 'title': r['title'], 'file_name': r['file_name'],
            'content_type': r['content_type'], 'size': r['size'], 'issued_on': _iso(r['issued_on']),
            'expires_on': _iso(r['expires_on']), 'note': r['note'] or '', 'uploaded_at': _iso(r['created_at']),
            'expired': bool(r['expires_on'] and r['expires_on'] < date.today())}


def api_documents():
    """GET /api/pg/my/documents → {doc_types, documents, checklist}.
    POST (multipart: file, doc_type, title?, issued_on?, expires_on?, note?) → stores one document (≤10 MB, PDF/JPG/PNG/WEBP)."""
    def go(conn, u):
        if request.method == 'POST':
            f = request.files.get('file')
            dt = (request.form.get('doc_type') or '').strip()
            if dt not in _DOC_CODES:
                return jsonify({'ok': False, 'error': 'bad_doc_type'}), 400
            if not f:
                return jsonify({'ok': False, 'error': 'no_file'}), 400
            data = f.read(MAX_DOC_BYTES + 1)
            if len(data) > MAX_DOC_BYTES:
                return jsonify({'ok': False, 'error': 'too_big', 'max_mb': MAX_DOC_BYTES // (1024 * 1024)}), 400
            ctype = _sniff(data)
            if not ctype:
                return jsonify({'ok': False, 'error': 'bad_file_type', 'allowed': ['pdf', 'jpg', 'png', 'webp']}), 400
            from core import storage
            if not storage.is_configured():
                return jsonify({'ok': False, 'error': 'storage_unavailable'}), 503
            key = f"career-docs/{u['id']}/{dt}/{uuid.uuid4().hex}.{_ALLOWED[ctype]}"
            if not storage.upload_bytes(key, data, ctype):
                return jsonify({'ok': False, 'error': 'upload_failed'}), 502
            name = re.sub(r'[^\w.\- ()]+', '_', f.filename or f'{dt}.{_ALLOWED[ctype]}')[:150]
            label = dict((c, l) for c, l, _k in DOC_TYPES)[dt]
            new_id = conn.execute(
                "INSERT INTO pg_doctor_documents (user_id, doc_type, title, r2_key, file_name, content_type, size, sha256, "
                "issued_on, expires_on, note) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?::date, ?::date, ?) RETURNING id",
                (u['id'], dt, (request.form.get('title') or label).strip()[:200], key, name, ctype, len(data),
                 hashlib.sha256(data).hexdigest(), _d(request.form.get('issued_on')), _d(request.form.get('expires_on')),
                 (request.form.get('note') or '').strip()[:500])).fetchone()['id']
            conn.commit()
            r = conn.execute("SELECT * FROM pg_doctor_documents WHERE id = ?", (new_id,)).fetchone()
            return jsonify({'ok': True, 'document': _doc_out(r)})
        docs = [_doc_out(r) for r in conn.execute(
            "SELECT * FROM pg_doctor_documents WHERE user_id = ? AND deleted_at IS NULL ORDER BY doc_type, created_at DESC",
            (u['id'],)).fetchall()]
        have = {}
        for x in docs:
            have[x['doc_type']] = have.get(x['doc_type'], 0) + 1
        types = [{'code': c, 'label': l, 'core': k, 'count': have.get(c, 0)} for c, l, k in DOC_TYPES]
        core = [t for t in types if t['core']]
        out = {'ok': True, 'doc_types': types, 'documents': docs,
               'checklist': {'done': sum(1 for t in core if t['count']), 'total': len(core),
                             'missing': [t['code'] for t in core if not t['count']]},
               'max_mb': MAX_DOC_BYTES // (1024 * 1024)}
        country = (request.args.get('country') or '').strip().lower()
        if not country and request.args.get('context') == 'international':
            # no country on the shared Career File page → the doctor's most recent pathway (website, 2026-12-22)
            r = conn.execute("SELECT country FROM pg_pathway_profile WHERE user_id = ? ORDER BY updated_at DESC NULLS LAST "
                             "LIMIT 1", (u['id'],)).fetchone()
            country = r['country'] if r else ''
        if country or request.args.get('context') == 'international':   # no pathway yet → common documents only
            out['pathway_checklist'] = pathway_checklist(conn, u['id'], country, have)
        return jsonify(out)
    return _run(go)


def pathway_checklist(conn, user_id, country, have=None):
    """{country, common:[…], pathway:[…], done, total} — the document list for one pathway: common documents first,
    then the ones this country's planner steps (for the doctor's route) add, each with its count and the steps."""
    from pg_admin import pathway_planner as PP
    if have is None:
        have = PP._doc_counts(conn, user_id)
    labels = {c: l for c, l, _k in DOC_TYPES}
    prof = conn.execute("SELECT * FROM pg_pathway_profile WHERE user_id = ? AND country = ?", (user_id, country)).fetchone()
    prof = dict(prof) if prof else None
    route = (prof or {}).get('route') or PP.suggested_route(prof, country)
    fmg = PP._academic(conn, user_id).get('mbbs_from') == 'abroad'
    steps = {}
    pos = 0
    for st in conn.execute("SELECT stage_no, title, doc_codes FROM pg_pathway_stages WHERE country = ? AND is_active "
                           "AND route IN ('all', ?) ORDER BY stage_no", (country, route)).fetchall():
        pos += 1
        for c in PP._jl(st['doc_codes']):
            if isinstance(c, str) and c in labels:
                steps.setdefault(c, []).append({'position': pos, 'title': st['title']})
    common_codes = list(COMMON_DOCS) + (list(FMG_DOCS) if fmg else [])
    pathway_codes = [c for c in steps if c not in common_codes and not (c in FMG_DOCS and not fmg)]

    def item(c):
        n = have.get(c, 0)
        return {'code': c, 'label': labels.get(c, c), 'count': n, 'have': n > 0, 'multi': c in PP.MULTI_DOCS,
                'steps': steps.get(c, [])}
    common = [item(c) for c in common_codes]
    pathway = [item(c) for c in pathway_codes]
    allx = common + pathway
    return {'country': country, 'route': route, 'common': common, 'pathway': pathway,
            'done': sum(1 for x in allx if x['have']), 'total': len(allx)}


def _sniff(b):
    if b[:5] == b'%PDF-':
        return 'application/pdf'
    if b[:3] == b'\xff\xd8\xff':
        return 'image/jpeg'
    if b[:8] == b'\x89PNG\r\n\x1a\n':
        return 'image/png'
    if b[:4] == b'RIFF' and b[8:12] == b'WEBP':
        return 'image/webp'
    return None


def api_document(doc_id):
    """POST /api/pg/my/documents/<id> {title?, doc_type?, issued_on?, expires_on?, note?} edit details;
    DELETE → removed from the doctor's list (the stored file is kept)."""
    def go(conn, u):
        r = conn.execute("SELECT * FROM pg_doctor_documents WHERE id = ? AND user_id = ? AND deleted_at IS NULL",
                         (doc_id, u['id'])).fetchone()
        if not r:
            return jsonify({'ok': False, 'error': 'not_found'}), 404
        if request.method == 'DELETE':
            conn.execute("UPDATE pg_doctor_documents SET deleted_at = CURRENT_TIMESTAMP WHERE id = ?", (doc_id,))
            conn.commit()
            return jsonify({'ok': True})
        d = request.get_json(silent=True) or {}
        dt = d.get('doc_type') if d.get('doc_type') in _DOC_CODES else r['doc_type']
        conn.execute("UPDATE pg_doctor_documents SET doc_type = ?, title = ?, issued_on = ?::date, expires_on = ?::date, "
                     "note = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                     (dt, str(d.get('title') if 'title' in d else r['title'])[:200],
                      _d(d['issued_on']) if 'issued_on' in d else _iso(r['issued_on']),
                      _d(d['expires_on']) if 'expires_on' in d else _iso(r['expires_on']),
                      str(d.get('note') if 'note' in d else r['note'] or '')[:500], doc_id))
        conn.commit()
        return jsonify({'ok': True, 'document': _doc_out(conn.execute(
            "SELECT * FROM pg_doctor_documents WHERE id = ?", (doc_id,)).fetchone())})
    return _run(go)


def api_document_file(doc_id):
    """GET /api/pg/my/documents/<id>/file → {url} a 120-second signed link to the doctor's own file."""
    def go(conn, u):
        r = conn.execute("SELECT r2_key, file_name FROM pg_doctor_documents WHERE id = ? AND user_id = ? "
                         "AND deleted_at IS NULL", (doc_id, u['id'])).fetchone()
        if not r:
            return jsonify({'ok': False, 'error': 'not_found'}), 404
        from core import storage
        url = storage.presigned_get_url(r['r2_key'], ttl_seconds=120)
        if not url:
            return jsonify({'ok': False, 'error': 'storage_unavailable'}), 503
        return jsonify({'ok': True, 'url': url, 'file_name': r['file_name'], 'expires_in': 120})
    return _run(go)


# ── Portfolio ────────────────────────────────────────────────────────────────
def _clean(section, data):
    """Keep only blueprint fields, trimmed; returns (clean, missing_required)."""
    out, missing = {}, []
    for f in _SECTIONS[section]['fields']:
        v = data.get(f['key'])
        if f['type'] == 'number':
            try:
                v = float(v) if str(v).strip() != '' else None
                v = int(v) if v is not None and v.is_integer() else v
            except (TypeError, ValueError):
                v = None
        elif f['type'] == 'select':
            v = v if v in f.get('options', []) else None
        else:
            v = str(v or '').strip()[:2000 if f['type'] == 'textarea' else 250] or None
            if v and f['type'] == 'month' and not re.match(r'^\d{4}-\d{2}$', v):
                v = None
            if v and f['type'] == 'year' and not re.match(r'^\d{4}$', v):
                v = None
        if v is not None:
            out[f['key']] = v
        elif f.get('required'):
            missing.append(f['key'])
    return out, missing


def _items(conn, uid):
    items = {s['key']: [] for s in PORTFOLIO}
    for r in conn.execute("SELECT id, section, data, sort_order, updated_at FROM pg_portfolio WHERE user_id = ? "
                          "AND deleted_at IS NULL ORDER BY section, sort_order, id", (uid,)).fetchall():
        if r['section'] in items:
            items[r['section']].append({'id': r['id'], **json.loads(r['data'] or '{}')})
    return items


def _groups(conn, uid, items):
    """[{code, label, on, why}] — core always on; pg_residency / international follow the doctor's own switch, else
    'on' when they already have entries there (international also when they've started an international pathway)."""
    mine = {r['grp']: r['is_on'] for r in conn.execute(
        "SELECT grp, is_on FROM pg_portfolio_groups WHERE user_id = ?", (uid,)).fetchall()}
    has = {g: any(items.get(s['key']) for s in PORTFOLIO if s['group'] == g) for g, _l in GROUPS}
    intl, goals = False, []
    try:
        intl = bool(conn.execute("SELECT 1 FROM pg_pathway_profile WHERE user_id = ? LIMIT 1", (uid,)).fetchone())
    except Exception:
        conn.rollback()
    try:                                  # the after-login answer (2026-12-24) also switches the matching group on
        r = conn.execute("SELECT goals FROM pg_doctor_goals WHERE user_id = ?", (uid,)).fetchone()
        goals = json.loads(r['goals'] or '[]') if r else []
    except Exception:
        conn.rollback()
    out = []
    for g, label in GROUPS:
        if g == 'core':
            out.append({'code': g, 'label': label, 'on': True, 'why': 'always'}); continue
        if g in mine:
            out.append({'code': g, 'label': label, 'on': bool(mine[g]), 'why': 'your choice'}); continue
        said = (g == 'pg_residency' and 'india_pg' in goals) or (g == 'international' and 'international' in goals)
        auto = has[g] or (g == 'international' and intl) or said
        why = ('you have entries here' if has[g] else 'you chose this after login' if said
               else 'you started an international pathway') if auto else \
            ('turn on once you have a PG seat' if g == 'pg_residency' else 'turn on when you plan to work abroad')
        out.append({'code': g, 'label': label, 'on': auto, 'why': why})
    return out


def _progress(items, groups):
    """How full the portfolio is (sections in the groups that are on) + the next section to fill ("start here"
    sections first) + whether the CV has its basics (education and experience or a registration)."""
    on = {g['code'] for g in groups if g['on']}
    secs = [s for s in PORTFOLIO if s['group'] in on]
    filled = [s['key'] for s in secs if items.get(s['key'])]
    empty = [s for s in secs if not items.get(s['key'])]
    nxt = next((s for s in empty if s.get('start_here')), empty[0] if empty else None)
    per = {g: {'sections': sum(1 for s in secs if s['group'] == g),
               'filled': sum(1 for s in secs if s['group'] == g and s['key'] in filled)} for g in on}
    return {'filled_sections': len(filled), 'total_sections': len(secs),
            'percent': round(100 * len(filled) / len(secs)) if secs else 0,
            'entries': sum(len(items.get(s['key']) or []) for s in secs), 'groups': per,
            'next': {'key': nxt['key'], 'label': nxt['label'], 'about': nxt.get('about', '')} if nxt else None,
            'cv_ready': bool(items.get('education')) and bool(items.get('experience') or items.get('licences'))}


def _overview():
    """Overview text. The NEET PG side never mentions going abroad (founder rule during counselling); only
    ?context=international adds the abroad line and the International group's description."""
    o = dict(OVERVIEW, why=list(OVERVIEW['why']), groups=dict(OVERVIEW['groups']))
    if request.args.get('context') == 'international':
        o['why'].append(OVERVIEW_ABROAD)
    else:
        o['groups'].pop('international', None)
    return o


def _portfolio_out(conn, uid, items):
    groups = _groups(conn, uid, items)
    return jsonify({'ok': True, 'sections': PORTFOLIO, 'groups': groups, 'items': items, 'overview': _overview(),
                    'progress': _progress(items, groups)})


def api_portfolio_groups():
    """POST /api/pg/my/portfolio/groups {group: pg_residency|international, on: bool} → the doctor's own switch."""
    def go(conn, u):
        d = request.get_json(silent=True) or {}
        g = d.get('group')
        if g not in {c for c, _l in GROUPS} or g == 'core':
            return jsonify({'ok': False, 'error': 'bad_group'}), 400
        conn.execute("INSERT INTO pg_portfolio_groups (user_id, grp, is_on) VALUES (?, ?, ?) ON CONFLICT (user_id, grp) "
                     "DO UPDATE SET is_on = EXCLUDED.is_on, updated_at = CURRENT_TIMESTAMP", (u['id'], g, bool(d.get('on'))))
        conn.commit()
        items = _items(conn, u['id'])
        return _portfolio_out(conn, u['id'], items)
    return _run(go, _pf_gated)


def api_portfolio():
    """GET /api/pg/my/portfolio → {sections:[blueprint], items:{section:[{id,…}]}}.
    POST {id?, section, data:{…}, sort_order?} → add or edit one entry."""
    def go(conn, u):
        if request.method == 'POST':
            d = request.get_json(silent=True) or {}
            sec = d.get('section')
            if sec not in _SECTIONS:
                return jsonify({'ok': False, 'error': 'bad_section'}), 400
            clean, missing = _clean(sec, d.get('data') or {})
            if missing:
                return jsonify({'ok': False, 'error': 'missing_fields', 'fields': missing}), 400
            so = int(d.get('sort_order') or 0) if str(d.get('sort_order') or '0').lstrip('-').isdigit() else 0
            if d.get('id'):
                n = conn.execute("UPDATE pg_portfolio SET data = ?, sort_order = ?, updated_at = CURRENT_TIMESTAMP "
                                 "WHERE id = ? AND user_id = ? AND section = ? AND deleted_at IS NULL RETURNING id",
                                 (json.dumps(clean), so, int(d['id']), u['id'], sec)).fetchone()
                if not n:
                    return jsonify({'ok': False, 'error': 'not_found'}), 404
            else:
                if conn.execute("SELECT COUNT(*) AS n FROM pg_portfolio WHERE user_id = ? AND deleted_at IS NULL",
                                (u['id'],)).fetchone()['n'] >= 300:
                    return jsonify({'ok': False, 'error': 'too_many'}), 400
                conn.execute("INSERT INTO pg_portfolio (user_id, section, data, sort_order) VALUES (?, ?, ?, ?)",
                             (u['id'], sec, json.dumps(clean), so))
            conn.commit()
        items = _items(conn, u['id'])
        return _portfolio_out(conn, u['id'], items)
    return _run(go, _pf_gated)


def api_portfolio_item(item_id):
    """DELETE /api/pg/my/portfolio/<id> → removes the entry from the doctor's portfolio."""
    def go(conn, u):
        n = conn.execute("UPDATE pg_portfolio SET deleted_at = CURRENT_TIMESTAMP WHERE id = ? AND user_id = ? "
                         "AND deleted_at IS NULL RETURNING id", (item_id, u['id'])).fetchone()
        conn.commit()
        if not n:
            return jsonify({'ok': False, 'error': 'not_found'}), 404
        return jsonify({'ok': True, 'items': _items(conn, u['id'])})
    return _run(go, _pf_gated)


# ── CV ───────────────────────────────────────────────────────────────────────
def _sort_dated(rows):
    """Newest first; an entry with no end month (current job / course) counts as ongoing."""
    return sorted(rows, key=lambda x: (x.get('to') or '9999-99', x.get('from') or ''), reverse=True)


def api_cv():
    """GET /api/pg/my/cv → one CV object (profile + portfolio, newest first) for the website's CV builder."""
    def go(conn, u):
        from core.helpers import format_dr_name
        items = _items(conn, u['id'])
        for k in ('education', 'experience'):
            items[k] = _sort_dated(items[k])
        plan = conn.execute("SELECT plan, countries FROM pg_career_plan WHERE user_id = ?", (u['id'],)).fetchone()
        prof = {
            'name': format_dr_name(u.get('name') or ''), 'email': u.get('email') or '', 'mobile': u.get('mobile') or '',
            'city': u.get('city') or '', 'state': u.get('state') or '', 'photo_url': u.get('photo_url') or '',
            'mbbs_college': u.get('college') or '', 'mbbs_year': u.get('mbbs_year') or '',
            'internship_done': u.get('internship_done'), 'neet_pg_year': u.get('neet_pg_year') or '',
            'target_speciality': u.get('target_speciality') or ''}
        for k in ('rotations',):
            items[k] = _sort_dated(items[k])
        on = {g['code'] for g in _groups(conn, u['id'], items) if g['on']}
        sections = [{'key': s['key'], 'label': s['label'], 'group': s['group'], 'items': items[s['key']],
                     'total_items': len(items[s['key']])}
                    for s in PORTFOLIO if items[s['key']] and s['group'] in on]
        # paid locks (founder 2026-12-22): filling in is free; with nothing bought the CV is a PREVIEW (first entry of
        # each section) and the download stays locked. One purchase unlocks it for every country.
        from pg_admin import ebooks as EB
        # only the International CV is locked (?context=international); the India Portfolio CV stays open
        locked = request.args.get('context') == 'international' and EB.tools_locked(conn, u['id'])
        if locked:
            for sec in sections:
                sec['items'] = sec['items'][:1]
        return jsonify({'ok': True, 'profile': prof, 'sections': sections, 'locked': locked, 'preview': locked,
                        'target_countries': [COUNTRIES.get(c, c) for c in json.loads(plan['countries'] or '[]')] if plan else [],
                        'empty': not sections})
    return _run(go, _pf_gated)


# ── Conferences & Events ─────────────────────────────────────────────────────
def _conf_out(r, mine=None):
    return {'id': r['id'], 'title': r['title'], 'country': r['country'], 'city': r['city'], 'venue': r['venue'],
            'start_date': _iso(r['start_date']), 'end_date': _iso(r['end_date']), 'speciality': r['speciality'],
            'organiser': r['organiser'], 'url': r['url'], 'cpd_points': r['cpd_points'], 'fee': r['fee'],
            'mode': r['mode'], 'abstract_deadline': _iso(r['abstract_deadline']), 'description': r['description'],
            'my_status': mine}


def api_conferences():
    """GET /api/pg/career/conferences?country=&speciality=&past=1 → upcoming (or past) events + the doctor's marks."""
    def go(conn, u):
        where, p = ["is_active"], []
        if request.args.get('past') in ('1', 'true'):
            where.append("COALESCE(end_date, start_date) < CURRENT_DATE")
        else:
            where.append("(COALESCE(end_date, start_date) IS NULL OR COALESCE(end_date, start_date) >= CURRENT_DATE)")
        if request.args.get('country'):
            where.append("country = ?"); p.append(request.args['country'].strip().lower())
        if request.args.get('speciality'):
            where.append("speciality ILIKE ?"); p.append('%' + request.args['speciality'].strip()[:60] + '%')
        mine = {r['conference_id']: r['status'] for r in conn.execute(
            "SELECT conference_id, status FROM pg_conference_saves WHERE user_id = ?", (u['id'],)).fetchall()}
        rows = conn.execute("SELECT * FROM pg_conferences WHERE " + " AND ".join(where) +
                            " ORDER BY start_date NULLS LAST, id LIMIT 300", p).fetchall()
        from pg_admin import ebooks as EB
        locked = EB.tools_locked(conn, u['id'])      # paid locks on → a free preview of the first few
        total = len(rows)
        if locked:
            rows = rows[:CONF_PREVIEW]
        return jsonify({'ok': True, 'conferences': [_conf_out(r, mine.get(r['id'])) for r in rows],
                        'locked': locked, 'total': total, 'preview_count': CONF_PREVIEW if locked else None,
                        'countries': [{'code': k, 'label': v} for k, v in CONF_COUNTRIES.items()]})
    return _run(go)


def api_conference_mark(conf_id):
    """POST /api/pg/career/conferences/<id> {status: interested|attending|attended|'' (clear), add_to_portfolio?}"""
    def go(conn, u):
        c = conn.execute("SELECT * FROM pg_conferences WHERE id = ? AND is_active", (conf_id,)).fetchone()
        if not c:
            return jsonify({'ok': False, 'error': 'not_found'}), 404
        d = request.get_json(silent=True) or {}
        st = str(d.get('status') or '')
        if st and st not in CONF_STATUSES:
            return jsonify({'ok': False, 'error': 'bad_status'}), 400
        if st:
            conn.execute("INSERT INTO pg_conference_saves (user_id, conference_id, status) VALUES (?, ?, ?) "
                         "ON CONFLICT (user_id, conference_id) DO UPDATE SET status = EXCLUDED.status, "
                         "updated_at = CURRENT_TIMESTAMP", (u['id'], conf_id, st))
        else:
            conn.execute("DELETE FROM pg_conference_saves WHERE user_id = ? AND conference_id = ?", (u['id'], conf_id))
        added = False
        if st == 'attended' and d.get('add_to_portfolio'):
            entry = {'name': c['title'], 'kind': 'Attended',
                     'place': ', '.join(x for x in (c['city'], CONF_COUNTRIES.get(c['country'], c['country'])) if x),
                     'date': c['start_date'].strftime('%Y-%m') if c['start_date'] else None}
            try:
                entry['cpd'] = float(c['cpd_points']) if c['cpd_points'] else None
            except ValueError:
                entry['cpd'] = None
            clean, _m = _clean('conferences', entry)
            conn.execute("INSERT INTO pg_portfolio (user_id, section, data) VALUES (?, 'conferences', ?)",
                         (u['id'], json.dumps(clean)))
            added = True
        conn.commit()
        return jsonify({'ok': True, 'status': st or None, 'added_to_portfolio': added})
    return _run(go)


# ── admin: Conferences & Events ──────────────────────────────────────────────
def admin_conferences():
    from flask import render_template, redirect, url_for, flash
    from pg_admin.ebooks import _admin
    a = _admin()
    if not a:
        flash('Admin access required', 'error'); return redirect(url_for('dashboard'))
    conn = get_db()
    try:
        ensure(conn)
        if request.method == 'POST':
            f = request.form
            vals = ((f.get('title') or '').strip()[:250], (f.get('country') or '').strip().lower()[:20],
                    (f.get('city') or '').strip()[:120], (f.get('venue') or '').strip()[:200], _d(f.get('start_date')),
                    _d(f.get('end_date')), (f.get('speciality') or '').strip()[:120], (f.get('organiser') or '').strip()[:200],
                    (f.get('url') or '').strip()[:500], (f.get('cpd_points') or '').strip()[:40],
                    (f.get('fee') or '').strip()[:120], f.get('mode') if f.get('mode') in ('in_person', 'online', 'hybrid') else 'in_person',
                    _d(f.get('abstract_deadline')), (f.get('description') or '').strip()[:2000], f.get('is_active') == '1',
                    a.get('name') or 'admin')
            if not vals[0]:
                flash('Title is required.', 'error')
            elif f.get('id'):
                conn.execute("UPDATE pg_conferences SET title=?, country=?, city=?, venue=?, start_date=?::date, "
                             "end_date=?::date, speciality=?, organiser=?, url=?, cpd_points=?, fee=?, mode=?, "
                             "abstract_deadline=?::date, description=?, is_active=?, created_by=?, "
                             "updated_at=CURRENT_TIMESTAMP WHERE id=?", vals + (int(f['id']),))
                conn.commit(); flash('Event saved.', 'success')
            else:
                conn.execute("INSERT INTO pg_conferences (title, country, city, venue, start_date, end_date, speciality, "
                             "organiser, url, cpd_points, fee, mode, abstract_deadline, description, is_active, created_by) "
                             "VALUES (?,?,?,?,?::date,?::date,?,?,?,?,?,?,?::date,?,?,?)", vals)
                conn.commit(); flash('Event added.', 'success')
            return redirect(url_for('pg_conferences_admin'))
        rows = [dict(r) for r in conn.execute(
            "SELECT c.*, (SELECT COUNT(*) FROM pg_conference_saves s WHERE s.conference_id = c.id) AS saves "
            "FROM pg_conferences c ORDER BY (COALESCE(c.end_date, c.start_date) < CURRENT_DATE), c.start_date NULLS LAST, c.id"
        ).fetchall()]
        return render_template('pg_admin/conferences.html', rows=rows, countries=CONF_COUNTRIES,
                               today=date.today(), active_section='goocampus_in')
    finally:
        conn.close()


def admin_conferences_bulk():
    """POST /admin/pg/conferences/bulk {ids[], action: show|hide} → show/hide many events at once (founder 2026-12-17)."""
    from flask import redirect, url_for, flash
    from pg_admin.ebooks import _admin
    a = _admin()
    if not a:
        flash('Admin access required', 'error'); return redirect(url_for('dashboard'))
    ids = [int(x) for x in request.form.getlist('ids') if str(x).isdigit()]
    act = request.form.get('action')
    if not ids or act not in ('show', 'hide'):
        flash('Tick at least one event, then choose Show or Hide.', 'error')
        return redirect(url_for('pg_conferences_admin'))
    conn = get_db()
    try:
        ensure(conn)
        n = len(conn.execute("UPDATE pg_conferences SET is_active = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ANY(?) "
                             "AND is_active IS DISTINCT FROM ? RETURNING id", (act == 'show', ids, act == 'show')).fetchall())
        conn.commit()
        flash(f"{n} event{'s' if n != 1 else ''} {'now shown to doctors' if act == 'show' else 'hidden'}.", 'success')
    finally:
        conn.close()
    return redirect(url_for('pg_conferences_admin'))


def api_conferences_import():
    """POST /api/pg/career/conferences/import (X-News-Key) {conferences:[{title, country, city, venue, start_date,
    end_date, speciality, organiser, url, mode, description}]} → researched events land HIDDEN (is_active false) so the
    team approves each one in admin by ticking Active. Same title + start date already there → skipped."""
    from pg_admin.routes.api_news_ingest import _ok
    if not _ok():
        return jsonify({'ok': False, 'error': 'unauthorized'}), 401
    items = (request.get_json(silent=True) or {}).get('conferences') or []
    conn = get_db()
    try:
        ensure(conn)
        added = skipped = 0
        for c in items[:500]:
            t = (str(c.get('title') or '')).strip()[:250]
            sd = _d(c.get('start_date'))
            if not t:
                continue
            if conn.execute("SELECT 1 FROM pg_conferences WHERE lower(title) = lower(?) AND start_date IS NOT DISTINCT FROM ?::date",
                            (t, sd)).fetchone():
                skipped += 1
                continue
            g = lambda k, n: (str(c.get(k) or '')).strip()[:n]
            mode = c.get('mode') if c.get('mode') in ('in_person', 'online', 'hybrid') else 'in_person'
            conn.execute("INSERT INTO pg_conferences (title, country, city, venue, start_date, end_date, speciality, organiser, "
                         "url, mode, description, is_active, created_by) VALUES (?,?,?,?,?::date,?::date,?,?,?,?,?,FALSE,?)",
                         (t, g('country', 20).lower(), g('city', 120), g('venue', 200), sd, _d(c.get('end_date')),
                          g('speciality', 120), g('organiser', 200), g('url', 500), mode, g('description', 2000),
                          'research (needs approval)'))
            added += 1
        conn.commit()
        return jsonify({'ok': True, 'added': added, 'skipped': skipped})
    finally:
        conn.close()


def register(app):
    from core.auth import login_required
    app.add_url_rule('/api/pg/career/plan', 'api_pg_career_plan', api_plan, methods=['GET', 'POST'])
    app.add_url_rule('/api/pg/my/goals', 'api_pg_my_goals', api_goals, methods=['GET', 'POST'])
    app.add_url_rule('/api/pg/my/documents', 'api_pg_my_documents', api_documents, methods=['GET', 'POST'])
    app.add_url_rule('/api/pg/my/documents/<int:doc_id>', 'api_pg_my_document', api_document, methods=['POST', 'DELETE'])
    app.add_url_rule('/api/pg/my/documents/<int:doc_id>/file', 'api_pg_my_document_file', api_document_file,
                     methods=['GET'])
    app.add_url_rule('/api/pg/my/portfolio', 'api_pg_my_portfolio', api_portfolio, methods=['GET', 'POST'])
    app.add_url_rule('/api/pg/my/portfolio/groups', 'api_pg_my_portfolio_groups', api_portfolio_groups, methods=['POST'])
    app.add_url_rule('/api/pg/my/portfolio/<int:item_id>', 'api_pg_my_portfolio_item', api_portfolio_item,
                     methods=['DELETE'])
    app.add_url_rule('/api/pg/my/cv', 'api_pg_my_cv', api_cv, methods=['GET'])
    app.add_url_rule('/api/pg/career/conferences', 'api_pg_career_conferences', api_conferences, methods=['GET'])
    app.add_url_rule('/api/pg/career/conferences/import', 'api_pg_career_conferences_import', api_conferences_import,
                     methods=['POST'])
    app.add_url_rule('/api/pg/career/conferences/<int:conf_id>', 'api_pg_career_conference', api_conference_mark,
                     methods=['POST'])
    app.add_url_rule('/admin/pg/conferences', 'pg_conferences_admin', login_required(admin_conferences),
                     methods=['GET', 'POST'])
    app.add_url_rule('/admin/pg/conferences/bulk', 'pg_conferences_bulk', login_required(admin_conferences_bulk),
                     methods=['POST'])
