"""Evaluate automatic ranking on known-answer fictional résumés and PDF formats."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from ai_service import analyze_resume
from resume_parser import ocr_binary, read_resume
from scoring import compute_experience_years, score_applicant

FIXTURES = ROOT / "tests" / "fixtures" / "v7"


def score(name, title, skills, years=2, recency=0):
    text, links, partial = read_resume((FIXTURES / (name + ".pdf")).read_bytes())
    applicant, _ = analyze_resume(text)
    applicant.update(resume_text=text, resume_links=links, resume_partial=partial,
                     total_experience_years=compute_experience_years(applicant["experience"]))
    result = score_applicant(
        {"title": title, "required_skills": skills, "min_education": "Any", "min_experience_years": years,
         "skill_recency_years": recency, "model_weight": 50,
         "weight_skills": 50, "weight_education": 20, "weight_experience": 30},
        applicant)
    return result, applicant


def main():
    assert ocr_binary(), "Install Tesseract OCR with English language data to run the image-PDF regression."
    cases = [
        ("sql_work", "sql_project", "Reporting Analyst", ["SQL"], 2, 0),
        ("sql_project", "sql_listed", "Reporting Analyst", ["SQL"], 2, 0),
        ("sql_listed", "sql_negated", "Reporting Analyst", ["SQL"], 2, 0),
        ("web_senior", "web_junior", "Senior Full-Stack Developer", ["Backend Development", "Frontend Development", "React"], 2, 0),
        ("payroll", "billing", "Payroll Specialist", ["Payroll", "Bank Reconciliation"], 2, 0),
        ("react_new", "react_old", "Frontend Developer", ["React"], 0, 2),
    ]
    for first, second, *criteria in cases:
        a, _ = score(first, *criteria)
        b, _ = score(second, *criteria)
        assert a["total_score"] > b["total_score"], (first, a, second, b)
        print(f"{first}: {a['total_score']:.2f} > {second}: {b['total_score']:.2f}")

    senior, _ = score("web_senior", "Senior Full-Stack Developer", ["Backend Development", "Frontend Development", "React"])
    assert senior["matched_skills"] == ["Backend Development", "Frontend Development"]
    assert senior["missing_skills"] == ["React"] and senior["interview_guidance"]["calculation"]["relevant_years"] == 3
    assert all(row.get("source", "").startswith("https://www.onetonline.org/") for row in senior["evidence"][:2])
    payroll, profile = score("payroll", "Payroll Specialist", ["Payroll", "Bank Reconciliation"])
    assert payroll["experience_years"] == 3 and payroll["skills_score"] == 100 and profile["experience"][0]["title"] == "Finance Assistant"

    for fixture in ("scanned", "two_columns"):
        result, parsed = score(fixture, "Payroll Specialist", ["Excel", "Payroll"])
        assert not parsed["resume_partial"] and parsed["experience"][0]["title"] == "Finance Assistant"
        assert result["matched_skills"] == ["Excel", "Payroll"] and result["experience_years"] == 3
    held, parsed = score("blurry", "Payroll Specialist", ["Excel", "Payroll"])
    assert parsed["resume_partial"] and held["interview_guidance"]["suggested_status"] == "new"

    # Named SQL or verified project/work exposure earns a place in this synthetic top five.
    names = ["sql_negated", "sql_project", "sql_work", "sql_absent", "sql_listed", "two_columns", "scanned"]
    results = {name: score(name, "Reporting Analyst", ["SQL"])[0]["total_score"] for name in names}
    top_five = sorted(names, key=results.get, reverse=True)[:5]
    expected = {"sql_work", "sql_project", "sql_listed", "two_columns"}
    assert set(top_five[:4]) == expected and top_five[0] == "sql_work", (top_five, results)
    print(f"Top five: {', '.join(top_five)} | expected SQL evidence in {len(set(top_five) & expected)}/5 slots.")
    print("Work-evidence, recency, OCR, and layout tests passed.")


if __name__ == "__main__":
    main()
