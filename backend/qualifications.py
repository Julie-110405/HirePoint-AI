"""Local evidence checks for recruiter-configured requirements."""
import re
from urllib.parse import urlsplit

FIELD_ALIASES = {
    "nursing": ("bsn", "b s n", "nursing"),
    "medicine": ("md", "m d", "doctor of medicine", "medicine"),
    "law": ("jd", "j d", "juris doctor", "law", "llb"),
    "accounting": ("bsa", "b s a", "accountancy", "accounting"),
    "english": ("english", "english education"),
    "filipino": ("filipino", "filipino education"),
    "education": ("bed", "beed", "bsed", "education"),
    "computer science": ("bscs", "computer science"),
    "information technology": ("bsit", "information technology"),
    "biology": ("biology",),
}
DEGREE_LEVELS = {
    "bsn": 3, "bsa": 3, "bsit": 3, "bscs": 3, "bsed": 3, "beed": 3, "bed": 3,
    "md": 5, "jd": 5, "llb": 3,
}
NEGATED = re.compile(
    r"\b(?:no|without|lack(?:s|ing)?|never)\b[^;.!?]{0,60}$"
    r"|\bnot\s+(?:yet\s+)?(?:experienced|trained|proficient|familiar|used|using)\b[^;.!?]{0,50}$"
    r"|\b(?:learning|beginner in|interested in)\b[^;.!?]{0,28}$",
    re.I,
)


def term_pattern(term):
    return re.compile(r"(?<![\w+#])" + re.escape(term.strip()) + r"(?![\w+#])", re.I)


def evidence_for(terms, text):
    """Return positive and uncertain evidence separately, preserving the original wording."""
    positive, uncertain = "", ""
    terms = {term.strip() for term in terms if term and term.strip()}
    if not terms:
        return positive, uncertain
    patterns = [term_pattern(term) for term in sorted(terms)]
    for line in (text or "").splitlines():
        for pattern in patterns:
            for match in pattern.finditer(line):
                snippet = line[max(0, match.start() - 95): max(200, match.end() + 95)].strip()
                if NEGATED.search(line[max(0, match.start() - 105):match.start()]):
                    uncertain = uncertain or snippet[:220]
                else:
                    positive = positive or snippet[:220]
    return positive, uncertain


def degree_level(text):
    text = (text or "").lower()
    for abbreviation, level in DEGREE_LEVELS.items():
        letters = r"\.?\s*".join(abbreviation)
        if re.match(r"^\s*" + letters + r"\b", text):
            return level
    return 0


def field_key(text):
    text = " ".join(re.findall(r"[a-z0-9]+", (text or "").lower()))
    conventional_name = re.sub(r"^(?:bachelor|master|doctor|bs|ba|ms|ma|phd)\b.*?\bin\s+", "", text)
    return next((field for field, aliases in FIELD_ALIASES.items()
                 if text in aliases or conventional_name in aliases), text)


def degree_matches(requirement, candidate):
    field = field_key(requirement)
    # Specific degree names entered by the recruiter are supported in addition to common aliases.
    aliases = FIELD_ALIASES.get(field, (field,))
    normalized = " ".join(re.findall(r"[a-z0-9]+", (candidate or "").lower()))
    return bool(field and any(term_pattern(term).search(normalized) for term in aliases))


def safe_url(value):
    if not isinstance(value, str) or len(value) > 2048:
        return ""
    value = value.strip()
    if re.search(r"[\s\\\x00-\x1f]", value):
        return ""
    try:
        url = urlsplit(value)
        if url.scheme in {"https", "http"} and url.hostname and not url.username and not url.password:
            return value
    except ValueError:
        pass
    return ""


def review_checks(job, applicant, field_match, field_evidence, relevant_years, relevant_evidence):
    review = applicant.get("review") or {}
    checks = []
    if job.get("accepted_fields"):
        checks.append({"label": "Field of study", "required": job.get("field_required", True),
                       "state": "Matched" if field_match else "Needs review",
                       "evidence": field_evidence or "Accepted: " + ", ".join(job["accepted_fields"])})
    if job.get("relevant_terms"):
        checks.append({"label": "Relevant experience", "required": job.get("experience_required", True),
                       "state": "Matched" if relevant_years is not None and relevant_years >= float(job["min_experience_years"]) else "Needs review",
                       "evidence": relevant_evidence or "No dated role matched the configured terms."})
    license_name = job.get("credential_name")
    if license_name:
        verified = review.get("verified_credential") == license_name
        checks.append({"label": license_name, "required": job.get("credential_required", True),
                       "state": "Verified" if verified else "Needs review",
                       "evidence": "Verified by recruiter." if verified else "Recruiter verification pending."})
    if job.get("portfolio_mode") in {"required", "preferred"}:
        url = safe_url(applicant.get("portfolio_url"))
        reviewed = bool(url and review.get("reviewed_portfolio") == url)
        if not url:
            for link in applicant.get("resume_links") or []:
                parsed = urlsplit(safe_url(link))
                if (parsed.hostname in {"github.com", "www.github.com", "behance.net", "www.behance.net",
                                        "dribbble.com", "www.dribbble.com"} and parsed.path.strip("/")
                        or re.search(r"/(?:portfolio|work-samples|showreel)(?:/|$)", parsed.path, re.I)):
                    url = parsed.geturl()
                    break
        checks.append({"label": "Portfolio", "required": job["portfolio_mode"] == "required",
                       "state": "Reviewed" if reviewed else "Needs review",
                       "evidence": "Reviewed by recruiter." if reviewed else
                       "Portfolio link found in the résumé; contents were not checked." if url else "No portfolio link detected."})
    return checks
