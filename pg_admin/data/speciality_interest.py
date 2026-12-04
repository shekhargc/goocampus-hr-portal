"""Speciality interest on the doctor profile (founder 2026-12-03).

Three priorities, each a speciality from the standard MD/MS list (the same names the Counselling Desk uses for
speciality preferences) plus the fees per year the doctor is willing to pay for it. Optional everywhere: the doctor
fills it on goocampus.in (Edit Profile) or the team fills it from the doctor's profile in Registered Doctors.

`target_speciality` (the old free-text field, read by the Desk, choice-list PDF, career vault …) is kept in step:
saving the priorities writes "Spec 1, Spec 2, Spec 3" into it, so every existing reader keeps working.
"""
import logging
import re

try:
    from college.data.neetpg_lists import NEETPG_COURSES as _COURSES
    OPTIONS = list(_COURSES)
except Exception:                      # never break the profile over a missing list
    OPTIONS = []

SECTION = 'Speciality interest'
# asked BEFORE the specialities (founder 2026-12-04): which kind of seat the doctor wants
COURSE_KEY = 'target_course_pref'
COURSE_OPTIONS = ['MD/MS', 'DNB', 'Both']
PRIORITIES = (1, 2, 3)
SPEC_KEYS = [f'target_spec_{i}' for i in PRIORITIES]
FEE_KEYS = [f'target_fee_{i}' for i in PRIORITIES]
_READY = {'done': False}


def ensure_cols(conn):
    """pg_users columns — once per process (never DDL on every request)."""
    if _READY['done']:
        return
    try:
        conn.execute("SET LOCAL lock_timeout = '3s'")
        for k in SPEC_KEYS:
            conn.execute(f"ALTER TABLE pg_users ADD COLUMN IF NOT EXISTS {k} TEXT DEFAULT ''")
        for k in FEE_KEYS:
            conn.execute(f"ALTER TABLE pg_users ADD COLUMN IF NOT EXISTS {k} INTEGER")
        # what the doctor typed before the team cleared an unmatchable entry ('Any', 'Yet not decided') — kept, never shown
        conn.execute("ALTER TABLE pg_users ADD COLUMN IF NOT EXISTS target_speciality_typed TEXT DEFAULT ''")
        conn.execute(f"ALTER TABLE pg_users ADD COLUMN IF NOT EXISTS {COURSE_KEY} TEXT DEFAULT ''")
        conn.commit()
        _READY['done'] = True
    except Exception as e:
        logging.warning("speciality_interest.ensure_cols: %s", e)
        conn.rollback()


def blueprint():
    """Profile fields for goocampus.in Edit Profile (PG_PROFILE_BLUEPRINT): a 'select' + a rupee amount per priority,
    grouped under one section. Not required."""
    out = [{'key': COURSE_KEY, 'label': 'Course preference — MD/MS, DNB or both', 'type': 'select',
            'options': COURSE_OPTIONS, 'editable': True, 'section': SECTION}]
    for i in PRIORITIES:
        out.append({'key': f'target_spec_{i}', 'label': f'Target speciality — priority {i}', 'type': 'select',
                    'options': OPTIONS, 'editable': True, 'section': SECTION})
        out.append({'key': f'target_fee_{i}', 'label': f'Fees per year you are willing to pay — priority {i} (₹)',
                    'type': 'number', 'editable': True, 'section': SECTION, 'prefix': '₹'})
    return out


def clean_spec(v):
    """A dropdown value, or '' (anything not on the list is dropped — no free text)."""
    v = (v or '').strip()
    return v if v in OPTIONS else ''


def clean_course(v):
    """'MD/MS' | 'DNB' | 'Both' | '' (accepts a few spellings)."""
    t = (v or '').strip().lower().replace(' ', '')
    if not t:
        return ''
    for o in COURSE_OPTIONS:
        if t == o.lower().replace(' ', ''):
            return o
    return {'md': 'MD/MS', 'ms': 'MD/MS', 'mdms': 'MD/MS', 'md/ms/dnb': 'Both', 'md/msanddnb': 'Both',
            'both(md/ms&dnb)': 'Both'}.get(t, '')


def clean_fee(v):
    """Rupees per year as a whole number, or None. Accepts '15,00,000', '15 lakh', '1.5 cr'."""
    if v is None:
        return None
    s = str(v).strip().lower().replace(',', '').replace('₹', '').replace('rs', '').strip()
    if not s:
        return None
    m = re.match(r'^(\d+(?:\.\d+)?)\s*(lakh|lakhs|lac|lacs|l|crore|crores|cr)?$', s)
    if not m:
        return None
    n = float(m.group(1))
    unit = m.group(2) or ''
    if unit.startswith('l'):
        n *= 100000
    elif unit.startswith('c'):
        n *= 10000000
    n = int(round(n))
    return n if 0 < n < 10 ** 10 else None


def joined(values):
    """'Spec 1, Spec 2, Spec 3' for the old target_speciality field."""
    return ', '.join(v for v in (values.get(k) for k in SPEC_KEYS) if v)


# ---- matching the old free text to the dropdown (one-time, previewed before anything is saved) ----
_KEYWORDS = [   # (regex on the lower-cased text, option)
    (r'radiation\s*onco|radio\s*-?\s*o(?:nco|\s*colon)|\bonco', 'MD - Radiation Oncology'),
    (r'radio\s*-?\s*diag|radiolog|\bradio\b|\brd\b|\bmdrd\b', 'MD - Radio-diagnosis'),
    (r'radio\s*-?\s*therap', 'MD - Radio-therapy'),
    (r'derma|\bdvl\b|skin|venere', 'MD - Dermatology, Venereology & Leprosy'),
    (r'p(a)?ediat|paeds|\bpeds\b|child', 'MD - Paediatrics'),
    (r'ob\s*g|obs|gyn|gynae|gynec', 'MS - Obstetrics and Gynaecology'),
    (r'ortho', 'MS - Orthopaedics'),
    (r'\bent\b|otorhin', 'MS - ENT (Otorhinolaryngology)'),
    (r'op?h?thal|\beye\b', 'MS - Ophthalmology'),
    (r'an(a)?esth', 'MD - Anaesthesiology'),
    (r'psychiat', 'MD - Psychiatry'),
    (r'pulmo|respirat|chest|\btb\b', 'MD - Respiratory Medicine'),
    (r'emergency', 'MD - Emergency Medicine'),
    (r'patholog|\bpatho?\b', 'MD - Pathology'),
    (r'microbio', 'MD - Microbiology'),
    (r'pharmac', 'MD - Pharmacology'),
    (r'physiolog', 'MD - Physiology'),
    (r'biochem', 'MD - Biochemistry'),
    (r'anatom', 'MD - Anatomy'),
    (r'forensic', 'MD - Forensic Medicine'),
    (r'community|\bpsm\b|preventive', 'MD - Community Medicine'),
    (r'family\s*med', 'MD - Family Medicine'),
    (r'geriat', 'MD - Geriatrics'),
    (r'nuclear', 'MD - Nuclear Medicine'),
    (r'palliat', 'MD - Palliative Medicine'),
    (r'\bpmr\b|physical\s*med|rehab', 'MD - Physical Medicine and Rehabilitation'),
    (r'sports', 'MD - Sports Medicine'),
    (r'transfusion|blood\s*bank|ihbt', 'MD - Transfusion Medicine'),
    (r'tropical', 'MD - Tropical Medicine'),
    (r'hospital\s*admin', 'MD - Hospital Administration'),
    (r'neuro\s*surg', 'MS - Neuro Surgery'),
    (r'general\s*surg', 'MS - General Surgery'),
    (r'general\s*med|internal\s*med', 'MD - General Medicine'),
]
_GENERIC = [   # only when nothing more specific is in the same piece ("emergency medicine" ≠ General Medicine)
    (r'\bsurgery\b|\bsurg\b|\bgs\b|\bms\s*gen', 'MS - General Surgery'),
    (r'\bmedicine\b|\bmed\b|\bgm\b|\bmd\s*gen', 'MD - General Medicine'),
]
_KW = [(re.compile(p), o) for p, o in _KEYWORDS if o in OPTIONS or not OPTIONS]
_GEN = [(re.compile(p), o) for p, o in _GENERIC if o in OPTIONS or not OPTIONS]


def guess(text):
    """Old free text ('Radiology, derma') → up to 3 dropdown options in the order typed. Unrecognised → []."""
    t = (text or '').lower()
    if not t.strip():
        return []
    hits = []
    for part in re.split(r'[,/;&]|\bor\b|\band\b|\n', t):
        p = part.strip()
        if not p:
            continue
        exact = next((o for o in OPTIONS if o.lower() == p or o.lower().split(' - ', 1)[-1] == p), None)
        if exact:
            found = [exact]
        else:      # every speciality named in this piece, in the order typed ("ent opthalmology anesthesia")
            pos = sorted((m.start(), o) for rx, o in _KW for m in [rx.search(p)] if m)
            if not pos:
                pos = sorted((m.start(), o) for rx, o in _GEN for m in [rx.search(p)] if m)
            found = [o for _, o in pos]
        for opt in found:
            if opt not in hits:
                hits.append(opt)
    return hits[:3]
