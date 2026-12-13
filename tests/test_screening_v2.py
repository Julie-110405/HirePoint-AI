"""Offline regression checks for role-specific evidence and PDF intake."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from ai_service import analyze_resume
from qualifications import safe_url
from resume_parser import read_resume
from recommendations import decision_status, present_recommendation
from skill_typos import job_suggestions
from scoring import compute_experience_years, score_applicant, score_skills

fixtures = ROOT / "tests" / "fixtures"


def applicant(name):
    text, _, _ = read_resume((fixtures / name).read_bytes())
    result, _ = analyze_resume(text)
    return {**result, "resume_text": text,
            "total_experience_years": compute_experience_years(result["experience"])}


def main():
    job = {"required_skills": ["patient assessment", "clinical documentation", "care planning"],
           "min_education": "Bachelor", "min_experience_years": 2, "accepted_fields": ["Nursing"],
           "relevant_terms": ["registered nurse"], "credential_name": "Demo license",
           "weight_skills": 50, "weight_education": 20, "weight_experience": 30, "model_weight": 50}
    nurse = applicant("nurse_bsn.pdf")
    biology = applicant("nurse_biology.pdf")
    strong = score_applicant(job, nurse)
    weak = score_applicant(job, biology)
    assert strong["qualification_checks"][0]["state"] == "Matched", strong
    assert strong["qualification_checks"][1]["state"] == "Matched", strong
    assert strong["review_pending"]
    assert nurse["experience"][0]["company"] == "Demo Clinic", nurse
    assert weak["qualification_checks"][0]["state"] == "Needs review", weak
    assert weak["experience_score"] == 0 and weak["total_score"] < strong["total_score"], weak
    assert "patient assessment" in weak["missing_skills"]
    assert any("No experience" in item["evidence"] for item in weak["evidence"])
    assert not score_applicant(job, {**nurse, "review": {"verified_credential": "Demo license"}})["review_pending"]
    manual = score_applicant(job, {**nurse, "review": {"skills": True}, "skills": []})
    assert manual["skills_score"] == 0, manual
    expanded = score_applicant({**job, "accepted_fields": ["Bachelor of Science in Nursing"]}, nurse)
    assert expanded["qualification_checks"][0]["state"] == "Matched", expanded
    baseline = score_applicant({**job, "model_weight": 0}, nurse)
    assert baseline["total_score"] == baseline["baseline_score"] and baseline["ml_score"] is None
    assert score_skills(["JS"], [], "Used JavaScript in a project.")[0] == 100
    assert score_skills(["Python"], ["python"], "No experience with Python.")[0] == 0
    _, links, partial = read_resume((fixtures / "video_editor_portfolio.pdf").read_bytes())
    assert links == ["https://example.com/portfolio"] and not partial
    assert read_resume((fixtures / "partial_resume.pdf").read_bytes())[2]
    assert not safe_url("javascript:alert(1)") and not safe_url("https://user:pass@example.com")
    try:
        read_resume((fixtures / "unreadable_resume.pdf").read_bytes())
    except ValueError as exc:
        assert "No readable text" in str(exc)
    else:
        raise AssertionError("Unreadable resume unexpectedly accepted")
    english = {**job, "required_skills": ["Python"], "min_education": "Any",
               "min_experience_years": 0, "accepted_fields": [], "relevant_terms": [],
               "credential_name": None, "model_weight": 0}
    typo = {"skills": [], "resume_text": "Skills: Pyhton"}
    suggestion = score_applicant(english, typo)
    assert suggestion["skills_score"] == 0
    assert suggestion["interview_guidance"]["label"] == "Needs Further Review"
    assert suggestion["interview_guidance"]["typo_suggestions"][0]["typed"] == "Pyhton"
    corrected = score_applicant(english, {**typo, "skills": ["Python"], "review": {"skills": True}})
    assert corrected["skills_score"] == 100
    assert corrected["interview_guidance"]["label"] == "Consider for Interview"
    partial = score_applicant(english, {**typo, "skills": ["Python"], "resume_partial": True})
    assert partial["interview_guidance"]["label"] == "Consider for Interview"
    assert "partially read" in partial["interview_guidance"]["reason"]
    assert job_suggestions(["Pyhton", "C", "C++", "C#", "Java", "JavaScript", "SQL", "MySQL"]) == [
        {"typed": "Pyhton", "suggested": "python"}]
    for group in [("C", "C++", "C#"), ("Java", "JavaScript"), ("SQL", "MySQL")]:
        for required in group:
            for written in group:
                assert score_skills([required], [], f"Skills: {written}.")[0] == (100 if required == written else 0)
    assert score_skills(["Python"], [], "Skills: Python.")[0] == score_skills(
        ["Python"], [], "Skills: Python, Python, Python.")[0]
    for score, missing, label, decision in [
        (80, ["SQL"], "Consider for Interview", "shortlisted"),
        (79.99, ["SQL"], "Needs Further Review", "new"),
        (65, ["SQL"], "Needs Further Review", "new"),
        (50, ["SQL"], "Needs Further Review", "new"),
        (49.99, [], "Not Recommended", "rejected"),
        (0, [], "Not Recommended", "rejected"),
    ]:
        result = {"total_score": score, "education_score": 100, "experience_score": 100,
                  "matched_skills": ["Python"], "missing_skills": missing}
        candidate = {"full_name": "Demo Applicant", "status": "new", "resume_partial": True}
        displayed = present_recommendation(result, {"title": "IT Support Technician"}, candidate)
        assert displayed["label"] == label
        assert decision_status(candidate, displayed) == decision
        assert decision_status({**candidate, "decision_reviewed_at": "set"}, displayed) == "new"
        assert "IT Support Technician" in displayed["reason"] and "Demo Applicant" in displayed["reason"]
    strong_result = {"total_score": 95, "education_score": 100, "experience_score": 100,
                     "qualification_checks": [{"label": "Portfolio", "required": True, "state": "Needs review"}]}
    displayed = present_recommendation(strong_result, {"title": "Video Editor"}, {})
    assert displayed["suggested_status"] == "shortlisted"
    assert "Required evidence still to verify: Portfolio" in displayed["reason"]
    print("Screening regression tests passed.")


if __name__ == "__main__":
    main()
