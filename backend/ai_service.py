"""Local deterministic resume extraction and explanations."""
import re
import csv
from pathlib import Path
from scoring import level_of, EDU_LABELS, ALIASES
from ml_service import MODEL
COMMON_SKILLS = [
    "python", "java", "javascript", "typescript", "c++", "c#", "php", "ruby", "go", "kotlin", "swift",
    "html", "css", "react", "angular", "vue", "node.js", "express", "django", "flask", "laravel",
    "spring", "sql", "mysql", "postgresql", "mongodb", "firebase", "git", "github", "docker",
    "kubernetes", "aws", "azure", "linux", "rest api", "figma", "excel", "word", "powerpoint",
    "communication", "teamwork", "leadership", "problem solving", "project management",
    "customer service", "data analysis", "machine learning", "accounting", "bookkeeping",
    "sales", "marketing", "seo", "photoshop", "networking", "technical support", "testing",
]


with (Path(__file__).parent / "datasets" / "occupations.csv").open(encoding="utf-8") as f:
    COMMON_SKILLS = sorted(set(COMMON_SKILLS) | {s for row in csv.DictReader(f) for s in row["skills"].split("|")})
def _heuristic_parse(text):
    email = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", text)
    phone = re.search(r"(\+?\d[\d\s().-]{7,}\d)", text)
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    name = lines[0] if lines and len(lines[0]) < 60 and "@" not in lines[0] else None
    low = text.lower()
    skills = [s for s in COMMON_SKILLS
              if re.search(r"(?<![a-z0-9])" + re.escape(s) + r"(?![a-z0-9])", low)]
    skills = sorted(set(skills) | {v for k,v in ALIASES.items() if re.search(r"(?<![a-z0-9])" + re.escape(k) + r"(?![a-z0-9])", low)})
    edu = []
    for line in lines:
        if re.search(r"bachelor|master|doctor|ph\.?d|diploma|associate|\bbs[a-z]{0,4}\b|high school|senior high", line, re.I):
            y = re.search(r"\b(19|20)\d{2}\b", line)
            edu.append({"degree": line[:120], "level": EDU_LABELS.get(level_of(line), "Other"), "field": None, "school": None,
                        "year": int(y.group(0)) if y else None})
    yrs = [float(n) for n in re.findall(r"(\d{1,2}(?:\.\d+)?)\+?\s*(?:years|yrs)\s+(?:of\s+)?(?:relevant\s+|work\s+)?experience", low)]
    experience = []
    in_work = False
    for i, line in enumerate(lines):
        if re.fullmatch(r"(?:work |professional |employment )?experience|employment history", line, re.I):
            in_work = True
            continue
        if re.fullmatch(r"education|skills|certifications|references|projects", line, re.I):
            in_work = False
        if in_work:
            m = re.search(r"(20\d{2}(?:-\d{2})?)\s*(?:to|[-–—])\s*(20\d{2}(?:-\d{2})?|present|current)", line, re.I)
            if m:
                experience.append({"title": line[:m.start()].strip(" ,-") or (lines[i-1] if i else "Unspecified"), "company": None, "start": m[1], "end": m[2]})
    return {
        "full_name": name, "email": email.group(0) if email else None,
        "phone": phone.group(1).strip() if phone else None, "location": None,
        "skills": skills, "education": edu[:4], "experience": experience,
        "total_experience_years": max(yrs) if yrs else 0,
        "summary": "Local extraction; verify qualifications against the original resume.",
    }



def analyze_resume(text):
    return _heuristic_parse(text), True

def template_evaluation(job, applicant, scores):
    strengths, concerns = [], []
    if scores["matched_skills"]:
        strengths.append(f"Matches {len(scores['matched_skills'])} of {len(job.get('required_skills') or [])} required skills: "
                         + ", ".join(scores["matched_skills"][:6]))
    if scores["education_score"] >= 100:
        strengths.append("Meets the minimum education requirement.")
    if scores["experience_score"] >= 100 and float(job.get("min_experience_years") or 0) > 0:
        strengths.append(f"Meets the {job['min_experience_years']:g}-year experience requirement.")
    if scores["missing_skills"]:
        concerns.append("Skills not evidenced: " + ", ".join(scores["missing_skills"][:6]))
    if scores["education_score"] < 100:
        concerns.append("Required education not confirmed; verify manually.")
    if scores["experience_score"] < 100:
        concerns.append(f"Resume evidence indicates {applicant.get('total_experience_years') or 0:g} years of experience; "
                        f"{job.get('min_experience_years') or 0:g} required.")
    summary = (f"{scores['recommendation']} with an overall score of {scores['total_score']:.0f}/100. "
               "This is an automated estimate; the final hiring decision remains with the recruiter.")
    return {"strengths": strengths, "concerns": concerns, "summary": summary}



def evaluate_applicant(job, applicant, scores, use_ai=True):
    result = template_evaluation(job, applicant, scores)
    if use_ai:
        result["summary"] += f" Prototype model score: {scores['ml_score']:.1f}/100; recruiter-weighted baseline: {scores['baseline_score']:.1f}/100."
    return result
