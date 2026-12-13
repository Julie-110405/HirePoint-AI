"""Deterministic interview recommendations and effective screening decisions."""
from urllib.parse import urlsplit

from qualifications import safe_url

LABELS = {
    "Consider for interview": ("Consider for Interview", "shortlisted"),
    "Needs review": ("Needs Further Review", "new"),
    "Low match": ("Not Recommended", "rejected"),
}


def is_portfolio_link(link):
    url = safe_url(link)
    if not url:
        return False
    parsed = urlsplit(url)
    host = parsed.hostname.removeprefix("www.")
    return host in {"github.com", "behance.net", "dribbble.com", "vimeo.com"} or any(
        segment in {"portfolio", "work-samples", "showreel", "projects"}
        for segment in parsed.path.lower().split("/")
    )


def interview_guidance(result, job, candidate):
    if result.get("total_score") is None:
        return None
    suggestions = (result.get("interview_guidance") or {}).get("typo_suggestions") or []
    checks = result.get("qualification_checks") or []
    matched = result.get("matched_skills") or []
    missing = result.get("missing_skills") or []
    total = float(result["total_score"])
    portfolio_check = next((check for check in checks if check["label"] == "Portfolio"), {})
    portfolio_reviewed = portfolio_check.get("state") == "Reviewed"
    portfolio_found = portfolio_reviewed or safe_url(candidate.get("portfolio_url")) or any(
        is_portfolio_link(link) for link in (candidate.get("resume_links") or [])
    )
    credential = job.get("credential_name")
    credential_pending = credential and job.get("credential_required", True) and not any(
        check["label"] == credential and check["state"] == "Verified" for check in checks
    )
    confirmed = (candidate.get("review") or {}).get("skills")
    if candidate.get("resume_partial"):
        label, reason = "Needs review", "The PDF was partially read. Review the original before relying on the score."
    elif suggestions:
        label, reason = "Needs review", "Possible skill spelling differences need confirmation."
    elif (total < 50 and (matched or any(check.get("evidence") for check in checks) or confirmed)):
        label, reason = "Low match", "The available evidence falls below the minimum screening threshold."
    elif total < 65 and missing and (matched or confirmed):
        label, reason = "Low match", "The available evidence shows significant gaps in required skills."
    elif (total >= 80 and not missing and result["education_score"] >= 100
          and result["experience_score"] >= 100):
        if credential_pending:
            label, reason = "Needs review", f"Recruiter verification of {credential} is pending."
        elif job.get("portfolio_mode") == "required" and not portfolio_found:
            label, reason = "Needs review", "The required portfolio link has not been found. Check the original PDF or request a link."
        else:
            label, reason = "Consider for interview", "The résumé meets the scored requirements for an initial interview."
            if job.get("portfolio_mode") == "required" and not portfolio_reviewed:
                reason += " A portfolio link was detected. Review the work sample before the interview."
    elif (result["education_score"] == 0 and candidate.get("education")) or (
        result["experience_score"] < 100 and candidate.get("experience") and total < 65
    ):
        label, reason = "Low match", "The recorded education or experience does not meet the job requirements."
    else:
        label, reason = "Needs review", "The résumé shows a partial match or leaves a requirement unclear."
    return {"label": label, "reason": reason, "typo_suggestions": suggestions}


def decision_status(candidate, guidance):
    original = candidate.get("status", "new")
    if candidate.get("decision_reviewed_at") or original in {"hired", "interview"} or not guidance:
        return original
    return guidance["suggested_status"]


def present_recommendation(result, job, candidate):
    guidance = interview_guidance(result, job, candidate)
    if not guidance:
        return None
    label, status = LABELS[guidance["label"]]
    name = candidate.get("full_name") or "This applicant"
    job_title = job["title"]
    details = [f"Matched skills: {', '.join(result['matched_skills'])}."] if result.get("matched_skills") else []
    if result.get("missing_skills") and status != "shortlisted":
        details.append(f"Required skills without confirmed evidence: {', '.join(result['missing_skills'])}.")
    reason = " ".join([f"{name} scored {float(result['total_score']):g}/100 for {job_title}.",
                       guidance["reason"], *details])
    return {**guidance, "label": label, "reason": reason, "suggested_status": status}
