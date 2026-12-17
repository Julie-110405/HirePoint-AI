"""Weighted Scoring Algorithm.

total = skills_score*w_skills + education_score*w_education + experience_score*w_experience
(weights are per-job percentages that add up to 100)
"""
import re
from datetime import date
from ml_service import predict, similarity
from qualifications import degree_level, degree_matches, evidence_for, review_checks
from recommendations import interview_guidance, recommendation_for
from work_evidence import entry_evidence, experience_sections, inferred_skills, role_family, SENIOR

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
def recent_date(entry):
    start = parse_date(entry.get("start"))
    end = parse_date(entry.get("end"), end=True)
    today = date.today()
    if not start or not end or start > today or end < start:
        return None
    return min(end, today)


def evaluate_skill(skill, skills, text, reviewed, work, projects, recency):
    matched, proof, uncertain = skill_evidence(skill, skills, text, reviewed)
    normalized = norm_skill(skill)
    terms = [skill, normalized, *(alias for alias, value in ALIASES.items() if value == normalized)]
    matches = []
    if not reviewed or matched:
        for kind, entries, points in (("Work duty", work, 100), ("Project", projects, 90)):
            for entry in entries:
                example, source = entry_evidence(entry, normalized, terms)
                if example and (not reviewed or not source):
                    matches.append((points, recent_date(entry), kind, example, source))
    if matched:
        matches.append((100 if reviewed else 85, None, "Reviewed skill" if reviewed else "Named skill", proof, ""))
    if not matches:
        return {"label": skill, "state": "Needs review", "points": 0,
                "evidence": uncertain or "No clear evidence found.", "last_used": None}
    now = date.today()
    def recency_met(when):
        return when is not None and (now.year - when.year) * 12 + now.month - when.month <= recency * 12

    last_used = max((when for _, when, _, _, _ in matches if when), default=None)
    def points_for(match):
        points, when, *_ = match
        return points if not recency or recency_met(when) else round(points * .85, 2)

    best = max(matches, key=lambda match: (points_for(match), match[1] or date.min))
    _, _, kind, example, source = best
    return {"label": skill, "state": "Matched", "evidence": example, "points": points_for(best),
            "basis": "Inferred " + kind.lower() if source else kind, "source": source,
            "last_used": last_used.isoformat() if last_used else None,
            "recent": recency_met(last_used) if recency else None}


def same_occupation(vacancy, title):
    desired, actual = role_family(vacancy), role_family(title)
    if not desired or not actual or desired["family"] != actual["family"]:
        return False
    def specialty(name):
        match = re.search(r"\b(front|back)[ -]?end\b", name, re.I)
        return match[1].lower() if match else ""
    requested, demonstrated = specialty(vacancy), specialty(title)
    return not (requested and demonstrated and requested != demonstrated)


def score_applicant(job, applicant, *, include_model=True):
    """Evaluate evidence; pending manual checks remain separate from the score."""
    from skill_typos import resume_suggestions

    review = applicant.get("review") or {}
    required = job.get("required_skills") or []
    skills = applicant.get("skills") or []
    text = applicant.get("resume_text") or ""
    extracted_work, projects = experience_sections(text)
    work = extracted_work or applicant.get("experience") or []
    recency = job.get("skill_recency_years") or 0
    skill_checks = [evaluate_skill(skill, skills, text, "skills" in review, work, projects, recency)
                    for skill in required]
    matched = [row["label"] for row in skill_checks if row["state"] == "Matched"]
    missing = [row["label"] for row in skill_checks if row["state"] != "Matched"]
    s = round(sum(row["points"] for row in skill_checks) / len(required), 2) if required else 100.0
    coverage = round(len(matched) / len(required) * 100, 2) if required else 100.0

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
    vacancy = job.get("title") or ""
    role = role_family(vacancy)
    relevant_entries = []
    for entry in work:
        if not recent_date(entry):
            continue
        title = entry.get("title") or ""
        excerpt = "\n".join([title, *entry.get("duties", [])])
        title_match = (same_occupation(vacancy, title)
                       or bool(evidence_for(terms or [vacancy], excerpt)[0]))
        context = role["skills"] if role else required if not terms else []
        duty_match = any(entry_evidence(entry, norm_skill(skill), [skill, *(alias for alias, value in ALIASES.items() if value == norm_skill(skill))])[0] for skill in context)
        if title_match or duty_match:
            relevant_entries.append(entry)
    relevant_years = review.get("relevant_years") if review.get("relevant_terms") == terms else None
    confirmed_years = relevant_years is not None
    if not confirmed_years:
        relevant_years = compute_experience_years(relevant_entries)
    relevant_evidence = (f"{relevant_years:g} years confirmed by recruiter." if confirmed_years else
                         "; ".join(f"{entry.get('title')} ({entry.get('start') or '?'} to {entry.get('end') or '?'})"
                                   for entry in relevant_entries[:3]))
    use_relevant_years = job.get("experience_required", True) if terms else any(entry.get("duties") or role_family(entry.get("title")) for entry in work)
    years = relevant_years if use_relevant_years else applicant.get("total_experience_years")
    experience_base = score_experience(job.get("min_experience_years"), years)
    senior_role = bool(SENIOR.search(vacancy))
    senior_match = any(SENIOR.search(entry.get("title") or "") for entry in relevant_entries)
    x = round(experience_base * (.85 if senior_role and not senior_match else 1), 2)
    relevant_score = score_experience(job.get("min_experience_years"), relevant_years)
    ws, we, wx = job["weight_skills"], job["weight_education"], job["weight_experience"]
    baseline = round((s * ws + e * we + x * wx) / 100, 2)
    sim = similarity([norm_skill(k) for k in required], [norm_skill(k) for k in sorted(set(skills) | set(matched))])
    model_weight = float(job.get("model_weight", 50)) / 100 if include_model else 0
    ml = predict(coverage, e, experience_base, sim, field_score, relevant_score) if model_weight else None
    total = round(baseline * (1 - model_weight) + (ml or 0) * model_weight, 2)
    calculation = {
        "version": 7, "weights": [ws, we, wx], "model_weight": round(model_weight * 100),
        "skill_points": [row["points"] for row in skill_checks], "skill_coverage": coverage,
        "minimum_years": float(job.get("min_experience_years") or 0),
        "experience_years": float(years or 0), "relevant_years": relevant_years,
        "uses_relevant_years": use_relevant_years, "experience_base": experience_base,
        "senior_role": senior_role, "senior_match": senior_match, "recency_years": recency,
        "field_score": field_score, "relevant_score": relevant_score, "similarity": round(sim, 2),
    }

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
    interview = interview_guidance({
        "total_score": total, "education_score": e, "experience_score": x,
        "qualification_checks": checks, "interview_guidance": {"typo_suggestions": suggestions, "calculation": calculation},
    }, applicant)
    calculation["inferred_skills"] = inferred_skills(work, projects) if "skills" not in review else []
    return {
        "features": [coverage, e, experience_base, sim, field_score, relevant_score],
        "interview_guidance": {**interview, "calculation": calculation},
        "skills_score": s, "education_score": e, "experience_score": x, "experience_years": years,
        "total_score": total, "ml_score": ml, "baseline_score": baseline, "matched_skills": matched,
        "missing_skills": missing, "recommendation": recommendation_for(total),
        "evidence": skill_checks, "qualification_checks": checks,
        "review_pending": bool(reasons),
    }
