"""Match bands, deterministic recommendations, and effective screening decisions."""

RECOMMENDATIONS = {
    "Strong Match": ("Consider for Interview", "shortlisted",
                     "The available evidence supports considering this applicant for an initial interview."),
    "Good Match": ("Needs Further Review", "new",
                   "The score shows a good match. Review the evidence before deciding whether to advance."),
    "Possible Match": ("Needs Further Review", "new",
                       "The score shows a possible match. Review the evidence against the job requirements."),
    "Weak Match": ("Not Recommended", "rejected",
                   "The score falls below the minimum threshold to recommend an interview."),
}


def recommendation_for(total):
    if total >= 80:
        return "Strong Match"
    if total >= 65:
        return "Good Match"
    if total >= 50:
        return "Possible Match"
    return "Weak Match"


def interview_guidance(result, candidate):
    score = result.get("total_score")
    if score is None:
        return None
    label, status, reason = RECOMMENDATIONS[recommendation_for(score)]
    suggestions = (result.get("interview_guidance") or {}).get("typo_suggestions") or []
    checks = result.get("qualification_checks") or []
    pending = [check["label"] for check in checks if check.get("required") and check.get("state") == "Needs review"]
    notes = [reason]
    if candidate.get("resume_partial"):
        notes.append("The PDF was partially read. Check the original résumé.")
    if suggestions:
        notes.append("Confirm the possible skill spelling differences.")
    if pending:
        notes.append("Required evidence still to verify: " + ", ".join(pending) + ".")
    if result.get("education_score") is not None and result["education_score"] < 100:
        notes.append("The available education evidence falls short of the configured requirement.")
    if result.get("experience_score") is not None and result["experience_score"] < 100:
        notes.append("The available experience evidence falls short of the configured requirement.")
    return {"label": label, "reason": " ".join(notes), "suggested_status": status, "typo_suggestions": suggestions}


def decision_status(candidate, guidance):
    original = candidate.get("status", "new")
    if candidate.get("decision_reviewed_at") or original in {"hired", "interview"} or not guidance:
        return original
    return guidance["suggested_status"]


def present_recommendation(result, job, candidate):
    guidance = interview_guidance(result, candidate)
    if not guidance:
        return None
    name = candidate.get("full_name") or "This applicant"
    job_title = job["title"]
    reason = [f"{name} scored {float(result['total_score']):g}/100 for {job_title}.", guidance["reason"]]
    if result.get("matched_skills"):
        reason.append(f"Matched skills: {', '.join(result['matched_skills'])}.")
    if result.get("missing_skills"):
        reason.append(f"Required skills without confirmed evidence: {', '.join(result['missing_skills'])}.")
    return {**guidance, "reason": " ".join(reason)}
