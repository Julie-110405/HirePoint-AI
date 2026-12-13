"""Weighted Scoring Algorithm.

total = skills_score*w_skills + education_score*w_education + experience_score*w_experience
(weights are per-job percentages that add up to 100)
"""
import re
from datetime import date
from ml_service import predict, similarity
from qualifications import degree_level, degree_matches, evidence_for, review_checks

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
    if degree_level(t):
        return degree_level(t)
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


def skill_evidence(raw, applicant_skills, resume_text, confirmed=False):
    normalized = norm_skill(raw)
    aliases = [alias for alias, value in ALIASES.items() if value == normalized]
    terms = [raw, normalized, *aliases]
    positive, uncertain = evidence_for(terms, resume_text)
    if confirmed:
        matched = any(_skill_equal(normalized, norm_skill(skill)) for skill in applicant_skills or [])
        return matched, (positive or "Confirmed by recruiter") if matched else "", ""
    if any(_skill_equal(normalized, norm_skill(skill)) for skill in applicant_skills or []):
        if not uncertain or positive:
            return True, positive or "Extracted skill", ""
    if positive:
        return True, positive, ""
    return False, "", uncertain


def score_skills(required, applicant_skills, resume_text=""):
    required = [r for r in (required or []) if str(r).strip()]
    if not required:
        return 100.0, [], []
    matched, missing = [], []
    for raw in required:
        match, _, _ = skill_evidence(raw, applicant_skills, resume_text)
        (matched if match else missing).append(raw)
    return round(len(matched) / len(required) * 100, 2), matched, missing


# -------------------------------------------------------------- education
def score_education(min_education, education_entries):
    if min_education == "Any":
        return 100.0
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
INTERVIEW_SCORE = 80


def recommendation_for(total):
    if total >= 80:
        return "Strong Match"
    if total >= 65:
        return "Good Match"
    if total >= 50:
        return "Possible Match"
    return "Weak Match"


def score_applicant(job, applicant, *, include_model=True):
    """Evaluate evidence; pending manual checks remain separate from the score."""
    from skill_typos import resume_suggestions

    review = applicant.get("review") or {}
    required = job.get("required_skills") or []
    skills = applicant.get("skills") or []
    text = applicant.get("resume_text") or ""
    skill_checks = []
    for skill in required:
        matched, proof, uncertain = skill_evidence(skill, skills, text, "skills" in review)
        skill_checks.append({"label": skill, "state": "Matched" if matched else "Needs review",
                             "evidence": proof or uncertain or "No clear evidence found."})
    matched = [row["label"] for row in skill_checks if row["state"] == "Matched"]
    missing = [row["label"] for row in skill_checks if row["state"] != "Matched"]
    s = round(len(matched) / len(required) * 100, 2) if required else 100.0

    education = applicant.get("education") or []
    accepted = job.get("accepted_fields") or []
    qualifying_education = [entry for entry in education if any(
        degree_matches(field, entry.get("field")) or degree_matches(field, entry.get("degree"))
        for field in accepted)]
    field_entry = max(qualifying_education, key=lambda entry: max(level_of(entry.get("degree")),
                      level_of(entry.get("level"))), default=None)
    e = score_education(job.get("min_education"), education)
    field_score = score_education(job.get("min_education"), qualifying_education) if field_entry else 0.0
    if not accepted:
        field_score = e
    if accepted and job.get("field_required", True):
        e = field_score

    terms = job.get("relevant_terms") or []
    relevant_entries = [entry for entry in (applicant.get("experience") or [])
                        if evidence_for(terms, entry.get("title") or "")[0]]
    years = applicant.get("total_experience_years")
    relevant_years = review.get("relevant_years") if review.get("relevant_terms") == terms else None
    confirmed_years = relevant_years is not None
    if relevant_years is None and terms:
        relevant_years = compute_experience_years(relevant_entries)
    relevant_evidence = (f"{relevant_years:g} years confirmed by recruiter." if confirmed_years else
                         "; ".join(f"{entry.get('title')} ({entry.get('start') or '?'} to {entry.get('end') or '?'})"
                                   for entry in relevant_entries[:3]))
    if terms and job.get("experience_required", True):
        years = relevant_years

    x = score_experience(job.get("min_experience_years"), years)
    relevant_score = score_experience(job.get("min_experience_years"), relevant_years) if terms else x
    ws, we, wx = job["weight_skills"], job["weight_education"], job["weight_experience"]
    baseline = round((s * ws + e * we + x * wx) / 100, 2)
    sim = similarity([norm_skill(k) for k in required], [norm_skill(k) for k in skills])
    model_weight = float(job.get("model_weight", 50)) / 100 if include_model else 0
    ml = predict(s, e, x, sim, field_score, relevant_score) if model_weight else None
    total = round(baseline * (1 - model_weight) + (ml or 0) * model_weight, 2)

    field_match = field_entry is not None and field_score == 100
    field_evidence = ((field_entry.get("field") or field_entry.get("degree") or "") +
                      (" (minimum level unclear or below requirement)" if not field_match else "")) if field_entry else ""
    checks = review_checks(job, applicant, field_match, field_evidence, relevant_years, relevant_evidence)
    if required and not matched and "skills" not in review:
        checks.insert(0, {"label": "Required skills", "required": True, "state": "Needs review",
                          "evidence": "No required skills could be confirmed from the available text."})
    suggestions = [] if "skills" in review else resume_suggestions(missing, text)
    pending = [check["label"] for check in checks if check["required"] and check["state"] == "Needs review"]
    reasons = []
    if applicant.get("resume_partial"):
        reasons.append("The PDF was only partially read.")
    if pending:
        reasons.append("Required checks pending: " + ", ".join(pending) + ".")
    if suggestions:
        reasons.append("Review possible spelling differences in required skills.")
    if job.get("min_education") not in {None, "Any"} and not education:
        reasons.append("The required education could not be confirmed from the PDF.")
    if float(job.get("min_experience_years") or 0) > 0 and not years and review.get("total_years") is None:
        reasons.append("The experience required for this job needs confirmation.")
    if reasons:
        interview = {"label": "Needs review", "reason": " ".join(reasons)}
    elif total >= INTERVIEW_SCORE and not missing and e >= 100 and x >= 100:
        method = "Hybrid" if model_weight else "Recruiter-weighted"
        interview = {"label": "Consider for interview",
                     "reason": f"{method} score {total:g}/100 meets the {INTERVIEW_SCORE} threshold and all configured requirements are evidenced."}
    else:
        unmet = (["skills: " + ", ".join(missing)] if missing else [])
        if e < 100:
            unmet.append("education")
        if x < 100:
            unmet.append("experience")
        reason = "Requirements below target: " + "; ".join(unmet) + "." if unmet else f"Score {total:g}/100 is below the {INTERVIEW_SCORE} interview threshold."
        interview = {"label": "Low match", "reason": reason}
    return {
        "features": [s, e, x, sim, field_score, relevant_score],
        "interview_guidance": {**interview, "typo_suggestions": suggestions},
        "skills_score": s, "education_score": e, "experience_score": x, "experience_years": years,
        "total_score": total, "ml_score": ml, "baseline_score": baseline, "matched_skills": matched,
        "missing_skills": missing, "recommendation": recommendation_for(total),
        "evidence": skill_checks, "qualification_checks": checks,
        "review_pending": bool(reasons),
    }
