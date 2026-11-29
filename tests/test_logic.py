"""Quick self-test of scoring + anomaly logic (no database or API key needed).
Run from the project root:  python tests/test_logic.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

import anomaly
import scoring
from ai_service import _heuristic_parse, template_evaluation

job = {"title": "Web Developer", "required_skills": ["Python", "JavaScript", "PostgreSQL", "Git"],
       "min_education": "Bachelor", "min_experience_years": 2,
       "weight_skills": 50, "weight_education": 20, "weight_experience": 30}

good = {"skills": ["python", "JS", "Postgres", "GitHub", "git"],
        "education": [{"degree": "BSIT", "level": "Bachelor", "year": 2022}],
        "experience": [{"title": "Dev", "company": "A", "start": "2022-06", "end": "2025-06"}],
        "total_experience_years": 3.0, "resume_text": ""}
s = scoring.score_applicant(job, good)
assert s["skills_score"] == 100 and s["total_score"] == 100, s
assert s["recommendation"] == "Strong Match"

weak = {"skills": ["Java"], "education": [{"degree": "High School Diploma", "level": "High School"}],
        "experience": [], "total_experience_years": 0, "resume_text": ""}
w = scoring.score_applicant(job, weak)
assert w["skills_score"] == 0 and w["missing_skills"] == job["required_skills"], w
assert w["recommendation"] == "Weak Match"
assert round(w["education_score"], 2) == 33.33, w

# "java" must NOT satisfy "javascript"
assert scoring.score_skills(["JavaScript"], ["Java"])[0] == 0
# skill found only in raw text still counts
assert scoring.score_skills(["Git"], [], "I use Git daily")[0] == 100

# levels
for t, lvl in [("BSIT", 3), ("Bachelor of Science", 3), ("Master of Arts", 4), ("PhD", 5),
               ("TESDA certificate", 2), ("Senior High School", 1), ("", 0)]:
    assert scoring.level_of(t) == lvl, (t, scoring.level_of(t))

# overlapping jobs counted once
exp = [{"start": "2020-01", "end": "2022-01"}, {"start": "2021-01", "end": "2023-01"}]
assert scoring.compute_experience_years(exp) == 3.0
assert scoring.compute_experience_years([{"title": "x"}]) is None

# anomalies
bad = {"full_name": None, "email": "not-an-email", "phone": "123", "skills": [], "education": [],
       "experience": [{"title": "A", "company": None, "start": "2022-01", "end": "2020-01"}],
       "file_hash": "abc"}
msgs = " | ".join(f["message"] for f in anomaly.detect(bad, job, [], 10))
for needle in ("name could not", "invalid", "incomplete", "No skills", "End date is before"):
    assert needle in msgs, (needle, msgs)

dups = anomaly.check_duplicates(
    {"full_name": "Ana Cruz", "email": "ana@x.com", "phone": "0917 123 4567", "file_hash": "h1"},
    [{"id": 7, "full_name": "ANA  CRUZ", "email": "ANA@x.com", "phone": "+63 917 123 4567", "file_hash": "h1"}])
assert len(dups) == 4, dups

# fallback parser + template evaluation
p = _heuristic_parse("Juan Dela Cruz\njuan@mail.com\n+63 912 345 6789\nSkills: Python, Git, SQL\nBS Information Technology 2023")
assert p["email"] == "juan@mail.com" and "python" in p["skills"] and p["education"]
ev = template_evaluation(job, good, s)
assert ev["summary"] and ev["strengths"]

print("All logic tests passed.")
