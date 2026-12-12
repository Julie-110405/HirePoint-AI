"""Weighted Scoring Algorithm.

total = skills_score*w_skills + education_score*w_education + experience_score*w_experience
(weights are per-job percentages that add up to 100)
"""
import re
from datetime import date
from ml_service import predict, similarity

ALIASES = {
    "js": "javascript", "es6": "javascript", "ecmascript": "javascript",
    "ts": "typescript", "py": "python", "python3": "python",
    "node": "node.js", "nodejs": "node.js", "node js": "node.js",
    "reactjs": "react", "react.js": "react", "vuejs": "vue", "vue.js": "vue",
    "angularjs": "angular", "postgres": "postgresql", "psql": "postgresql",
    "mongo": "mongodb", "ms excel": "excel", "microsoft excel": "excel",
    "ms word": "word", "microsoft word": "word", "ms office": "microsoft office",
    "ml": "machine learning", "ai": "artificial intelligence",
    "front-end": "frontend", "front end": "frontend",
    "back-end": "backend", "back end": "backend",
    "k8s": "kubernetes", "gh": "github", "c sharp": "c#", "golang": "go",
    "html5": "html", "css3": "css", "restful api": "rest api", "restful apis": "rest api",
    "rest apis": "rest api", "restful": "rest api",
}

EDU_LEVELS = {"high school": 1, "associate": 2, "bachelor": 3, "master": 4, "doctorate": 5}
EDU_LABELS = {1: "High School", 2: "Associate/Vocational", 3: "Bachelor", 4: "Master", 5: "Doctorate"}

_LEVEL_PATTERNS = [
    (5, r"\bph\.?\s?d\b|doctor"),
    (4, r"\bmaster|\bmsc?\b|\bm\.s\b|\bmba\b|\bmit\b|\bma\b"),
    (3, r"bachelor|\bbs[a-z]{0,4}\b|\bb\.s\b|\bbsc\b|\bba\b|\bb\.a\b|undergraduate|college graduate"),
    (2, r"associate|diploma|vocational|technical|certificate|two-year|2-year|tesda"),
    (1, r"high school|secondary|senior high|k-12|\bshs\b"),
]


def level_of(text):
    """Convert a degree/level text (e.g. 'BSIT', 'Master') to a number 0-5."""
    if not text:
        return 0
    t = str(text).lower().strip()
    for key, val in EDU_LEVELS.items():
        if t == key or t.startswith(key):
            return val
    for lvl, pat in _LEVEL_PATTERNS:
        if re.search(pat, t):
            return lvl
    return 0


# ----------------------------------------------------------------- skills
def norm_skill(s):
    s = re.sub(r"\(.*?\)", " ", str(s).lower())
    s = s.replace("&", " and ")
    s = re.sub(r"[^a-z0-9+#.\s/-]", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" .-/")
    return ALIASES.get(s, s)


def _tokens(s):
    return {t for t in re.split(r"[\s/,-]+", s) if t}


def _skill_equal(req, have):
    if req == have:
        return True
    rt, ht = _tokens(req), _tokens(have)
    return bool(rt) and rt <= ht


def _in_text(raw_skill, text):
    if not text or not raw_skill:
        return False
    pat = r"(?<![a-z0-9])" + re.escape(raw_skill.lower().strip()) + r"(?![a-z0-9])"
    return re.search(pat, text.lower()) is not None


def score_skills(required, applicant_skills, resume_text=""):
    required = [r for r in (required or []) if str(r).strip()]
    if not required:
        return 100.0, [], []
    have = [norm_skill(s) for s in (applicant_skills or [])]
    matched, missing = [], []
    for raw in required:
        req = norm_skill(raw)
        if any(_skill_equal(req, h) for h in have) or _in_text(raw, resume_text):
            matched.append(raw)
        else:
            missing.append(raw)
    return round(len(matched) / len(required) * 100, 2), matched, missing


# -------------------------------------------------------------- education
def score_education(min_education, education_entries):
    required = level_of(min_education) or 1
    best = 0
    for e in education_entries or []:
        best = max(best, level_of(e.get("level")), level_of(e.get("degree")))
    if best == 0:
        return 0.0
    if best >= required:
        return 100.0
    return round(best / required * 100, 2)


# ------------------------------------------------------------- experience
_MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}


def parse_date(value, end=False):
    """Accepts 'YYYY-MM', 'YYYY', 'Mon YYYY', 'MM/YYYY', 'Present'. Returns date or None."""
    if value is None:
        return None
    s = str(value).strip().lower()
    if not s:
        return None
    if s in ("present", "current", "now", "ongoing", "to date", "today"):
        return date.today().replace(day=1)
    m = re.search(r"(\d{4})[-/](\d{1,2})", s)
    if m and 1 <= int(m.group(2)) <= 12:
        return date(int(m.group(1)), int(m.group(2)), 1)
    m = re.search(r"(\d{1,2})[-/](\d{4})", s)
    if m and 1 <= int(m.group(1)) <= 12:
        return date(int(m.group(2)), int(m.group(1)), 1)
    m = re.search(r"([a-z]{3})[a-z]*\.?\s+(\d{4})", s)
    if m and m.group(1) in _MONTHS:
        return date(int(m.group(2)), _MONTHS[m.group(1)], 1)
    m = re.search(r"\b(19|20)\d{2}\b", s)
    if m:
        return date(int(m.group(0)), 12 if end else 1, 1)
    return None


def experience_intervals(experience):
    out = []
    for e in experience or []:
        s = parse_date(e.get("start"))
        en = parse_date(e.get("end"), end=True)
        if s and en:
            out.append((s, en))
    return out


def _months(a, b):
    return (b.year - a.year) * 12 + (b.month - a.month)


def compute_experience_years(experience):
    """Total years across all jobs (overlapping periods are counted once).
    Returns None when no dates could be read."""
    iv = sorted(i for i in experience_intervals(experience) if i[1] >= i[0])
    if not iv:
        return None
    merged = [list(iv[0])]
    for s, e in iv[1:]:
        if s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    months = sum(_months(s, e) for s, e in merged)
    return round(months / 12, 1)


def score_experience(min_years, years):
    min_years = float(min_years or 0)
    years = float(years or 0)
    if min_years <= 0:
        return 100.0
    return round(min(1.0, years / min_years) * 100, 2)


# ------------------------------------------------------------------ total
def recommendation_for(total):
    if total >= 80:
        return "Strong Match"
    if total >= 65:
        return "Good Match"
    if total >= 50:
        return "Possible Match"
    return "Weak Match"


def score_applicant(job, applicant):
    """job / applicant are dicts. Returns dict of scores + matched/missing skills."""
    s, matched, missing = score_skills(job.get("required_skills"), applicant.get("skills"),
                                       applicant.get("resume_text", ""))
    e = score_education(job.get("min_education"), applicant.get("education"))
    x = score_experience(job.get("min_experience_years"), applicant.get("total_experience_years"))
    ws, we, wx = job["weight_skills"], job["weight_education"], job["weight_experience"]
    baseline = round((s * ws + e * we + x * wx) / 100, 2)
    sim = similarity([norm_skill(k) for k in job.get("required_skills", [])], [norm_skill(k) for k in applicant.get("skills", [])])
    ml = predict(s, e, x, sim)
    total = round(0.5 * baseline + 0.5 * ml, 2)
    return {
        "skills_score": s, "education_score": e, "experience_score": x,
        "total_score": total, "ml_score": ml, "baseline_score": baseline, "matched_skills": matched, "missing_skills": missing,
        "recommendation": recommendation_for(total),
    }
