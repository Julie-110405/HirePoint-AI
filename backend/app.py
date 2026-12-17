"""HirePoint AI - Flask backend.

Run locally:   python app.py        (opens on http://localhost:5000)
Production:    gunicorn app:app    (see Procfile)
"""
import csv
import hashlib
import io
import logging
import os
import re
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from functools import wraps
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

import jwt
from flask import Flask, Response, g, jsonify, request, send_file, send_from_directory
from flask.json.provider import DefaultJSONProvider
from flask_cors import CORS
from psycopg2.extras import Json
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

import ai_service
import anomaly
import db
import plans
import scoring
from skill_typos import job_suggestions
from resume_parser import OCR_BUDGET, ocr_binary, read_resume
from qualifications import safe_url
from recommendations import decision_status, present_recommendation, recommendation_for
from interviewer_email import build_handoff, PDF_LIMIT

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("hirepoint")

SECRET_KEY = os.getenv("SECRET_KEY") or os.urandom(32).hex()
if not os.getenv("SECRET_KEY"):
    log.warning("SECRET_KEY not set - using a temporary one. Logins reset on every restart.")

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
EDUCATION_OPTIONS = ["Any", "High School", "Associate", "Bachelor", "Master", "Doctorate"]
APPLICANT_STATUSES = {"new": "Pending Review", "shortlisted": "Shortlisted for Interview", "rejected": "Not Advanced"}
LEGACY_STATUS_LABELS = {"interview": "Legacy: Interview", "hired": "Legacy: Hired"}


class JSONProvider(DefaultJSONProvider):
    @staticmethod
    def _default(o):
        if isinstance(o, Decimal):
            return float(o)
        if isinstance(o, (datetime, date)):
            return o.isoformat()
        return DefaultJSONProvider.default(o)

    default = _default


app = Flask(__name__)
app.json = JSONProvider(app)
app.config["MAX_CONTENT_LENGTH"] = 60 * 1024 * 1024
origins = os.getenv("CORS_ORIGINS", "*")
CORS(app, resources={r"/api/*": {"origins": [o.strip() for o in origins.split(",")]}})


# ================================================================== helpers
@app.errorhandler(HTTPException)
def handle_http(e):
    return jsonify(error=e.description or e.name), e.code


@app.errorhandler(Exception)
def handle_any(e):
    log.exception("Unhandled error")
    return jsonify(error="Something went wrong on the server. Check the backend terminal for details."), 500


def err(message, code=400):
    return jsonify(error=message), code


def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            return err("Authentication required.", 401)
        try:
            payload = jwt.decode(header[7:], SECRET_KEY, algorithms=["HS256"])
            g.user_id = int(payload["sub"])
        except (jwt.PyJWTError, KeyError, ValueError):
            return err("Session expired. Please sign in again.", 401)
        return f(*args, **kwargs)
    return wrapper


def make_token(user_id):
    payload = {"sub": str(user_id), "exp": datetime.now(timezone.utc) + timedelta(hours=12)}
    return jwt.encode(payload, SECRET_KEY, algorithm="HS256")


def own_job(job_id, lock=False):
    sql = "SELECT * FROM jobs WHERE id=%s AND user_id=%s"
    return db.query(sql + (" FOR UPDATE" if lock else ""), (job_id, g.user_id), one=True)


def lock_recruiter():
    db.query("SELECT id FROM users WHERE id=%s FOR UPDATE", (g.user_id,), one=True)


def own_applicant(applicant_id):
    return db.query(
        """SELECT a.* FROM applicants a JOIN jobs j ON j.id=a.job_id
           WHERE a.id=%s AND j.user_id=%s""", (applicant_id, g.user_id), one=True)


# ============================================================ subscription
def upgrade_err(message):
    """402 = a plan limit was reached. The frontend shows an 'Upgrade' link when it sees upgrade=True."""
    return jsonify(error=message, upgrade=True), 402


def current_plan(user_id=None):
    row = db.query("SELECT plan FROM users WHERE id=%s", (user_id or g.user_id,), one=True)
    return plans.get_plan(row["plan"] if row else None)


def usage_for(user_id):
    month = db.query(
        """SELECT COUNT(*) AS n FROM screening_usage
           WHERE user_id=%s AND screened_at >= date_trunc('month', NOW())""", (user_id,), one=True)
    return {"resumes_this_month": int(month["n"])}


def ensure_subscription_schema():
    """Adds the subscription columns/table if they are missing, so deploying the code
    never breaks because the SQL was not run first. Safe to run many times."""
    try:
        db.query("ALTER TABLE users ADD COLUMN IF NOT EXISTS plan VARCHAR(20) NOT NULL DEFAULT 'free'")
        db.query("ALTER TABLE users ADD COLUMN IF NOT EXISTS plan_started_at TIMESTAMP")
        db.query("""CREATE TABLE IF NOT EXISTS subscriptions (
                      id         SERIAL PRIMARY KEY,
                      user_id    INTEGER     NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                      plan       VARCHAR(20) NOT NULL,
                      amount_php INTEGER     NOT NULL DEFAULT 0,
                      status     VARCHAR(20) NOT NULL DEFAULT 'demo',
                      created_at TIMESTAMP   NOT NULL DEFAULT NOW())""")
    except Exception as e:  # another worker may be doing the same thing at the same moment
        log.warning("Subscription schema check skipped: %s", e)


def clean_str(v, n):
    if v is None:
        return None
    v = re.sub(r"\s+", " ", str(v)).strip()
    return v[:n] or None


def clean_list(v, n=60, item_len=80):
    out, seen = [], set()
    for x in v if isinstance(v, list) else []:
        s = clean_str(x, item_len)
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out[:n]


def sanitize_parsed(p):
    """Make sure data from the AI has the right types and fits the database columns."""
    education = []
    for e in (p.get("education") or [])[:10]:
        if not isinstance(e, dict):
            continue
        y = e.get("year")
        y = int(y) if str(y).isdigit() else None
        education.append({"degree": clean_str(e.get("degree"), 160), "level": clean_str(e.get("level"), 30),
                          "field": clean_str(e.get("field"), 160), "school": clean_str(e.get("school"), 200),
                          "year": y})
    experience = []
    for e in (p.get("experience") or [])[:20]:
        if not isinstance(e, dict):
            continue
        experience.append({"title": clean_str(e.get("title"), 160), "company": clean_str(e.get("company"), 160),
                           "start": clean_str(e.get("start"), 20), "end": clean_str(e.get("end"), 20),
                           "duties": clean_list(e.get("duties"), 30, 320)})
    try:
        stated = max(0.0, min(60.0, float(p.get("total_experience_years") or 0)))
    except (TypeError, ValueError):
        stated = 0.0
    return {
        "full_name": clean_str(p.get("full_name"), 160), "email": clean_str(p.get("email"), 160),
        "phone": clean_str(p.get("phone"), 60), "location": clean_str(p.get("location"), 160),
        "skills": clean_list(p.get("skills")), "education": education, "experience": experience,
        "stated_years": stated, "summary": clean_str(p.get("summary"), 1500),
    }


# ============================================================ screening core
def save_result(job, applicant, use_ai=True):
    scores = scoring.score_applicant(job, applicant)
    ev = ai_service.evaluate_applicant(job, applicant, scores, use_ai=use_ai)
    db.query(
        """INSERT INTO screening_results
             (applicant_id, job_id, skills_score, education_score, experience_score, total_score,
              matched_skills, missing_skills, strengths, concerns, recommendation, ai_summary,
              baseline_score, model_score, evidence, qualification_checks, review_pending, interview_guidance)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (applicant_id) DO UPDATE SET
              job_id=EXCLUDED.job_id, skills_score=EXCLUDED.skills_score,
              education_score=EXCLUDED.education_score, experience_score=EXCLUDED.experience_score,
              total_score=EXCLUDED.total_score, matched_skills=EXCLUDED.matched_skills,
              missing_skills=EXCLUDED.missing_skills, strengths=EXCLUDED.strengths,
              concerns=EXCLUDED.concerns, recommendation=EXCLUDED.recommendation,
              ai_summary=EXCLUDED.ai_summary, baseline_score=EXCLUDED.baseline_score,
               model_score=EXCLUDED.model_score, evidence=EXCLUDED.evidence,
               qualification_checks=EXCLUDED.qualification_checks,
               review_pending=EXCLUDED.review_pending, interview_guidance=EXCLUDED.interview_guidance, created_at=NOW()""",
        (applicant["id"], job["id"], scores["skills_score"], scores["education_score"],
         scores["experience_score"], scores["total_score"], scores["matched_skills"],
         scores["missing_skills"], ev["strengths"], ev["concerns"], scores["recommendation"], ev["summary"],
          scores["baseline_score"], scores["ml_score"], Json(scores["evidence"]), Json(scores["qualification_checks"]),
          scores["review_pending"], Json(scores["interview_guidance"])))
    return scores


def screen_applicant(job, applicant, insights):
    scores = save_result(job, applicant, use_ai=insights)
    others = db.query(
        "SELECT id, full_name, email, phone, file_hash FROM applicants WHERE job_id=%s AND id<>%s",
        (job["id"], applicant["id"]))
    extracted = applicant.get("extracted_evidence") or {}
    flags = (anomaly.check_duplicates(applicant, others) if applicant.get("resume_partial")
             else anomaly.detect({**applicant, "matched_skills": scores["matched_skills"]},
                                 job, others, extracted.get("stated_years")))
    db.query("DELETE FROM anomalies WHERE applicant_id=%s", (applicant["id"],))
    for flag in flags:
        db.query("INSERT INTO anomalies (applicant_id, type, severity, message) VALUES (%s,%s,%s,%s)",
                 (applicant["id"], flag["type"], flag["severity"], flag["message"]))
    return scores, flags


def process_resume(job_id, file_storage, ocr_deadline):
    data = file_storage.read()
    filename = secure_filename(file_storage.filename or "resume.pdf") or "resume.pdf"
    if not data:
        raise ValueError("File is empty.")
    if len(data) > 10 * 1024 * 1024:
        raise ValueError("File is larger than 10 MB.")
    text, links, partial = read_resume(data, ocr_deadline)
    file_hash = hashlib.sha256(data).hexdigest()
    raw, _ = ai_service.analyze_resume(text)
    parsed = sanitize_parsed(raw)
    computed = scoring.compute_experience_years(parsed["experience"])
    years = computed if computed is not None else parsed["stated_years"]
    with db.transaction():
        lock_recruiter()
        job = own_job(job_id, lock=True)
        if not job or job["status"] != "open":
            raise ValueError("This job is unavailable or closed.")
        plan = current_plan()
        limit = plan["resumes_per_month"]
        if limit is not None and usage_for(g.user_id)["resumes_this_month"] >= limit:
            raise ValueError("Monthly screening limit reached.")
        existing = db.query("SELECT id FROM applicants WHERE job_id=%s AND file_hash=%s",
                            (job_id, file_hash), one=True)
        if existing:
            raise ValueError("This exact PDF was already uploaded to this job. Open the existing applicant to review it.")
        row = db.query(
            """INSERT INTO applicants
                 (job_id, full_name, email, phone, location, file_name, file_hash, resume_text, skills,
                  education, experience, total_experience_years, summary, extracted_evidence, resume_links, resume_partial)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
            (job["id"], parsed["full_name"], parsed["email"], parsed["phone"], parsed["location"], filename,
             file_hash, text, parsed["skills"], Json(parsed["education"]), Json(parsed["experience"]), years,
             parsed["summary"], Json({**parsed, "computed_total_years": years}), links, partial), one=True)
        db.query("INSERT INTO applicant_resume_files (applicant_id, pdf) VALUES (%s,%s)", (row["id"], data))
        scores, flags = screen_applicant(job, row, plan["ai_insights"])
        db.query("INSERT INTO screening_usage (applicant_id, user_id) VALUES (%s,%s)", (row["id"], g.user_id))
    return {"id": row["id"], "name": parsed["full_name"], "total_score": None if partial else scores["total_score"],
            "recommendation": None if partial else scores["recommendation"], "flags": len(flags),
            "review_pending": scores["review_pending"], "resume_partial": partial,
            "interview_guidance": present_recommendation(scores, job, row)}


@app.post("/api/auth/register")
def register():
    d = request.get_json(silent=True) or {}
    name, email, pw = clean_str(d.get("full_name"), 120), (d.get("email") or "").strip().lower(), d.get("password") or ""
    if not name or not email or not pw:
        return err("Name, email and password are required.")
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        return err("Please enter a valid email address.")
    if len(pw) < 8:
        return err("Password must be at least 8 characters.")
    if db.query("SELECT 1 FROM users WHERE email=%s", (email,), one=True):
        return err("An account with this email already exists.", 409)
    user = db.query(
        "INSERT INTO users (full_name,email,password_hash,company) VALUES (%s,%s,%s,%s) "
        "RETURNING id, full_name, email, company, plan",
        (name, email, generate_password_hash(pw), clean_str(d.get("company"), 160)), one=True)
    return jsonify(token=make_token(user["id"]), user=user), 201


@app.post("/api/auth/login")
def login():
    d = request.get_json(silent=True) or {}
    email, pw = (d.get("email") or "").strip().lower(), d.get("password") or ""
    user = db.query("SELECT * FROM users WHERE email=%s", (email,), one=True)
    if not user or not check_password_hash(user["password_hash"], pw):
        return err("Incorrect email or password.", 401)
    return jsonify(token=make_token(user["id"]),
                   user={k: user[k] for k in ("id", "full_name", "email", "company", "plan")})


@app.get("/api/auth/me")
@login_required
def me():
    user = db.query("SELECT id, full_name, email, company, plan FROM users WHERE id=%s", (g.user_id,), one=True)
    if not user:
        return err("Account not found.", 401)
    return jsonify(user=user)


# ================================================================= dashboard
@app.get("/api/dashboard")
@login_required
def dashboard():
    uid = g.user_id
    stats = db.query(
        """SELECT
             (SELECT COUNT(*) FROM jobs WHERE user_id=%(u)s AND status='open')        AS open_jobs,
             (SELECT COUNT(*) FROM jobs WHERE user_id=%(u)s)                           AS total_jobs,
             (SELECT COUNT(*) FROM applicants a JOIN jobs j ON j.id=a.job_id WHERE j.user_id=%(u)s) AS total_applicants,
             (SELECT COALESCE(ROUND(AVG(r.total_score),1),0) FROM screening_results r JOIN applicants a ON a.id=r.applicant_id JOIN jobs j ON j.id=r.job_id
                WHERE NOT (a.resume_partial AND r.interview_guidance->'calculation' IS NOT NULL) AND j.user_id=%(u)s AND r.baseline_score IS NOT NULL)                 AS avg_score,
             (SELECT COUNT(DISTINCT x.applicant_id) FROM anomalies x JOIN applicants a ON a.id=x.applicant_id
                JOIN jobs j ON j.id=a.job_id WHERE j.user_id=%(u)s AND x.type<>'system') AS flagged""",
        {"u": uid}, one=True)
    distribution = db.query(
        """SELECT CASE WHEN r.total_score>=80 THEN 'Strong (80-100)'
                       WHEN r.total_score>=50 THEN 'Possible (50–below 80)'
                       ELSE 'Weak (Below 50)' END AS bucket, COUNT(*) AS count
           FROM screening_results r JOIN applicants a ON a.id=r.applicant_id JOIN jobs j ON j.id=r.job_id
           WHERE NOT (a.resume_partial AND r.interview_guidance->'calculation' IS NOT NULL)
             AND j.user_id=%s AND r.baseline_score IS NOT NULL GROUP BY 1""", (uid,))
    decision_rows = db.query(
        """SELECT a.status, a.decision_reviewed_at, a.full_name, a.education, a.experience,
                  a.review, a.resume_partial, a.portfolio_url, a.resume_links,
                  j.title, j.portfolio_mode, j.credential_name, j.credential_required,
                  r.total_score, r.education_score, r.experience_score, r.matched_skills,
                  r.missing_skills, r.interview_guidance, r.qualification_checks
           FROM applicants a JOIN jobs j ON j.id=a.job_id
           LEFT JOIN screening_results r ON r.applicant_id=a.id AND r.baseline_score IS NOT NULL
           WHERE j.user_id=%s""", (uid,))
    counts = {}
    for row in decision_rows:
        guidance = present_recommendation(row, row, row)
        status = decision_status(row, guidance)
        counts[status] = counts.get(status, 0) + 1
    by_status = [{"status": key, "count": count} for key, count in counts.items()]
    stats["shortlisted"] = counts.get("shortlisted", 0)
    jobs = db.query(
        """SELECT j.id, j.title, j.status, COUNT(a.id) AS applicants,
                  COALESCE(ROUND(AVG(r.total_score),1),0) AS avg_score,
                  COALESCE(MAX(r.total_score),0) AS top_score
           FROM jobs j LEFT JOIN applicants a ON a.job_id=j.id
                       LEFT JOIN screening_results r ON r.applicant_id=a.id AND r.baseline_score IS NOT NULL
             AND NOT (a.resume_partial AND r.interview_guidance->'calculation' IS NOT NULL)
           WHERE j.user_id=%s GROUP BY j.id ORDER BY j.created_at DESC LIMIT 8""", (uid,))
    top = db.query(
        """SELECT a.id, a.full_name, j.title AS job_title, r.total_score, r.recommendation
           FROM screening_results r JOIN applicants a ON a.id=r.applicant_id JOIN jobs j ON j.id=r.job_id
           WHERE j.user_id=%s AND r.baseline_score IS NOT NULL
             AND NOT (a.resume_partial AND r.interview_guidance->'calculation' IS NOT NULL) ORDER BY r.total_score DESC LIMIT 5""", (uid,))
    for applicant in top:
        applicant["recommendation"] = recommendation_for(applicant["total_score"])
    recent = db.query(
        """SELECT a.id, a.full_name, a.created_at, j.title AS job_title, r.total_score
           FROM applicants a JOIN jobs j ON j.id=a.job_id LEFT JOIN screening_results r ON r.applicant_id=a.id AND r.baseline_score IS NOT NULL
             AND NOT (a.resume_partial AND r.interview_guidance->'calculation' IS NOT NULL)
           WHERE j.user_id=%s ORDER BY a.created_at DESC LIMIT 6""", (uid,))
    return jsonify(stats=stats, distribution=distribution, by_status=by_status, jobs=jobs,
                   top_applicants=top, recent=recent)


# ======================================================================= jobs
def read_job_payload(d):
    title = clean_str(d.get("title"), 160)
    if not title:
        return None, "Job title is required."
    skills = d.get("required_skills") or []
    if isinstance(skills, str):
        skills = skills.split(",")
    skills = clean_list(skills, 40, 60)
    if not skills:
        return None, "Add at least one required skill."
    edu = d.get("min_education") or "Bachelor"
    if edu not in EDUCATION_OPTIONS:
        return None, "Invalid education level."
    try:
        exp = float(d.get("min_experience_years") or 0)
        recency = int(str(d.get("skill_recency_years") or 0))
        ws, we, wx = int(d.get("weight_skills", 50)), int(d.get("weight_education", 20)), int(d.get("weight_experience", 30))
    except (TypeError, ValueError):
        return None, "Experience and weights must be numbers."
    if not 0 <= recency <= 10:
        return None, "Choose a skill recency window between 0 and 10 years."
    if not 0 <= exp <= 50:
        return None, "Experience must be between 0 and 50 years."
    if min(ws, we, wx) < 0 or ws + we + wx != 100:
        return None, "Scoring weights must add up to exactly 100."
    relevant = clean_list(d.get("relevant_terms"), 20, 80)
    if relevant and not exp:
        return None, "Set minimum experience above zero when using relevant role terms."
    accepted = clean_list(d.get("accepted_fields"), 20, 100)
    portfolio = d.get("portfolio_mode", "off")
    if portfolio not in ("off", "required", "preferred"):
        return None, "Invalid portfolio setting."
    status = d.get("status") if d.get("status") in ("open", "closed") else "open"
    return {"title": title, "department": clean_str(d.get("department"), 120),
            "location": clean_str(d.get("location"), 120),
            "employment_type": clean_str(d.get("employment_type"), 40) or "Full-time",
            "description": clean_str(d.get("description"), 5000) if d.get("description") else None,
            "required_skills": skills, "min_education": edu, "min_experience_years": exp,
            "weight_skills": ws, "weight_education": we, "weight_experience": wx, "status": status,
            "accepted_fields": accepted, "field_required": bool(d.get("field_required", True)),
            "relevant_terms": relevant, "experience_required": bool(d.get("experience_required", True)),
            "credential_name": clean_str(d.get("credential_name"), 120),
            "credential_required": bool(d.get("credential_required", True)),
            "portfolio_mode": portfolio, "model_weight": 50, "skill_recency_years": recency}, None


@app.post("/api/jobs/skill-suggestions")
@login_required
def suggest_job_skills():
    skills = clean_list((request.get_json(silent=True) or {}).get("skills"), 40, 60)
    return jsonify(suggestions=job_suggestions(skills))


@app.get("/api/jobs")
@login_required
def list_jobs():
    rows = db.query(
        """SELECT j.*, COUNT(a.id) AS applicant_count,
                  COALESCE(ROUND(AVG(r.total_score),1),0) AS avg_score
           FROM jobs j LEFT JOIN applicants a ON a.job_id=j.id
                       LEFT JOIN screening_results r ON r.applicant_id=a.id AND r.baseline_score IS NOT NULL
             AND NOT (a.resume_partial AND r.interview_guidance->'calculation' IS NOT NULL)
           WHERE j.user_id=%s GROUP BY j.id ORDER BY j.created_at DESC""", (g.user_id,))
    return jsonify(jobs=rows)


JOB_SETTINGS = ("title", "department", "location", "employment_type", "description", "required_skills",
                "min_education", "min_experience_years", "weight_skills", "weight_education",
                "weight_experience", "status", "accepted_fields", "field_required", "relevant_terms",
                "experience_required", "credential_name", "credential_required", "portfolio_mode", "model_weight", "skill_recency_years")


@app.post("/api/jobs")
@login_required
def create_job():
    settings, message = read_job_payload(request.get_json(silent=True) or {})
    if message:
        return err(message)
    with db.transaction():
        lock_recruiter()
        columns = ", ".join(JOB_SETTINGS)
        values = ", ".join(f"%({column})s" for column in JOB_SETTINGS)
        job = db.query(f"INSERT INTO jobs (user_id,{columns}) VALUES (%(user_id)s,{values}) RETURNING *",
                       {**settings, "user_id": g.user_id}, one=True)
    return jsonify(job=job), 201


@app.get("/api/jobs/<int:job_id>")
@login_required
def get_job(job_id):
    job = own_job(job_id)
    return jsonify(job=job) if job else err("Job not found.", 404)


def retry_incomplete_resume(applicant, deadline):
    if not applicant["resume_partial"] or time.monotonic() >= deadline:
        return applicant
    saved = db.query("SELECT pdf FROM applicant_resume_files WHERE applicant_id=%s", (applicant["id"],), one=True)
    if not saved:
        return applicant
    try:
        text, links, partial = read_resume(bytes(saved["pdf"]), deadline)
    except ValueError:
        return applicant
    if partial:
        return applicant
    raw, _ = ai_service.analyze_resume(text)
    parsed = sanitize_parsed(raw)
    computed = scoring.compute_experience_years(parsed["experience"])
    years = computed if computed is not None else parsed["stated_years"]
    review = applicant.get("review") or {}
    original = applicant.get("extracted_evidence") or {}
    education = (applicant["education"] if applicant["education"] != original.get("education", applicant["education"])
                 else parsed["education"])
    return db.query(
        """UPDATE applicants SET full_name=%s, email=%s, phone=%s, skills=%s, education=%s,
           experience=%s, total_experience_years=%s, resume_text=%s, resume_links=%s, resume_partial=FALSE,
           extracted_evidence=%s WHERE id=%s RETURNING *""",
        (parsed["full_name"] or applicant["full_name"], parsed["email"] or applicant["email"],
         parsed["phone"] or applicant["phone"], applicant["skills"] if "skills" in review else parsed["skills"],
         Json(education), Json(parsed["experience"]),
         review["total_years"] if review.get("total_years") is not None else years,
         text, links, Json({**parsed, "computed_total_years": years}), applicant["id"]), one=True)


def screen_job(job, *, retry_ocr=False):
    insights = current_plan()["ai_insights"]
    rows = db.query("SELECT * FROM applicants WHERE job_id=%s ORDER BY id", (job["id"],))
    deadline = time.monotonic() + OCR_BUDGET
    for applicant in rows:
        if retry_ocr:
            applicant = retry_incomplete_resume(applicant, deadline)
        screen_applicant(job, applicant, insights)
    return len(rows)


@app.put("/api/jobs/<int:job_id>")
@login_required
def update_job(job_id):
    payload = request.get_json(silent=True) or {}
    settings, message = read_job_payload(payload)
    if message:
        return err(message)
    with db.transaction():
        lock_recruiter()
        old = own_job(job_id, lock=True)
        if not old:
            return err("Job not found.", 404)
        if "skill_recency_years" not in payload:
            settings["skill_recency_years"] = old["skill_recency_years"]
        if "status" not in payload:
            settings["status"] = old["status"]
        if old["status"] == settings["status"] == "closed":
            return err("Reopen screening to edit requirements.", 409)
        assignments = ", ".join(f"{column}=%({column})s" for column in JOB_SETTINGS)
        job = db.query(f"UPDATE jobs SET {assignments} WHERE id=%(id)s RETURNING *",
                       {**settings, "id": job_id}, one=True)
        changed = any(old[column] != job[column] for column in JOB_SETTINGS[5:] if column != "status")
        rescored = screen_job(job) if changed else 0
    return jsonify(job=job, rescreened=rescored)


@app.patch("/api/jobs/<int:job_id>/screening-status")
@login_required
def update_screening_status(job_id):
    payload = request.get_json(silent=True) or {}
    status = payload.get("status")
    if status not in ("open", "closed"):
        return err("Choose open or closed screening.")
    with db.transaction():
        lock_recruiter()
        job = own_job(job_id, lock=True)
        if not job:
            return err("Job not found.", 404)
        if job["status"] != status:
            if status == "closed":
                pending = sum(row["status"] == "new" for row in ranked(job))
                if pending and payload.get("confirm_pending") is not True:
                    return jsonify(error="Confirm closing with applicants still pending review.", pending=pending), 409
            job = db.query("UPDATE jobs SET status=%s WHERE id=%s RETURNING status, screening_closed_at",
                           (status, job_id), one=True)
    return jsonify(status=job["status"], screening_closed_at=job["screening_closed_at"])



@app.delete("/api/jobs/<int:job_id>")
@login_required
def delete_job(job_id):
    if not own_job(job_id):
        return err("Job not found.", 404)
    db.query("DELETE FROM jobs WHERE id=%s", (job_id,))
    return jsonify(ok=True)


@app.post("/api/jobs/<int:job_id>/rescreen")
@login_required
def rescreen_job(job_id):
    with db.transaction():
        job = own_job(job_id, lock=True)
        if not job:
            return err("Job not found.", 404)
        if job["status"] != "open":
            return err("Reopen screening to recalculate scores.", 409)
        count = screen_job(job, retry_ocr=True)
    return jsonify(ok=True, rescreened=count)


@app.post("/api/jobs/<int:job_id>/upload")
@login_required
def upload_resumes(job_id):
    job = own_job(job_id)
    if not job:
        return err("Job not found.", 404)
    if job["status"] != "open":
        return err("This job is closed. Re-open it to screen more resumes.")
    files = request.files.getlist("files")
    if not files:
        return err("Please choose at least one PDF resume.")
    plan = current_plan()
    if len(files) > plan["files_per_upload"]:
        return upgrade_err(f"The {plan['name']} plan screens up to {plan['files_per_upload']} resumes per upload. "
                           "Upgrade for larger batches.")
    if plan["resumes_per_month"] is not None:
        left = plan["resumes_per_month"] - usage_for(g.user_id)["resumes_this_month"]
        if len(files) > max(left, 0):
            return upgrade_err(f"You have {max(left, 0)} resume(s) left this month on the {plan['name']} plan "
                               f"(limit {plan['resumes_per_month']}). Upgrade to keep screening.")
    results = []
    ocr_deadline = time.monotonic() + OCR_BUDGET
    for f in files:
        name = f.filename or "resume.pdf"
        try:
            if not name.lower().endswith(".pdf"):
                raise ValueError("Only PDF files are accepted.")
            results.append({"file": name, "ok": True, **process_resume(job_id, f, ocr_deadline)})
        except ValueError as e:
            results.append({"file": name, "ok": False, "error": str(e)})
        except Exception:
            log.exception("Failed to process %s", name)
            results.append({"file": name, "ok": False, "error": "Unexpected error while screening this file."})
    return jsonify(results=results)


# ============================================================== applicants
RANKED_SQL = """
SELECT a.id, a.full_name, a.email, a.phone, a.skills, a.total_experience_years, a.status, a.file_name, a.legacy_screening_status,
       a.created_at, a.decision_reviewed_at, a.file_hash IS NOT NULL AS resume_can_attach,
       a.portfolio_url, a.resume_links, a.education, a.experience, a.review,
       EXISTS (SELECT 1 FROM applicant_resume_files f WHERE f.applicant_id=a.id) AS resume_available,
       r.total_score, r.skills_score, r.education_score, r.experience_score, r.recommendation,
       r.matched_skills, r.missing_skills, r.strengths, r.concerns, r.ai_summary,
       r.baseline_score, r.model_score, r.review_pending, r.interview_guidance, r.qualification_checks, a.resume_partial,
       (SELECT COUNT(*) FROM anomalies x WHERE x.applicant_id=a.id AND x.type<>'system') AS anomaly_count
FROM applicants a LEFT JOIN screening_results r ON r.applicant_id=a.id AND r.baseline_score IS NOT NULL
WHERE a.job_id=%s
ORDER BY CASE WHEN a.resume_partial AND r.interview_guidance->'calculation' IS NOT NULL
              THEN NULL ELSE r.total_score END DESC NULLS LAST, a.id"""


def ranked(job):
    rows = db.query(RANKED_SQL, (job["id"],))
    for i, r in enumerate(rows, 1):
        held = r["resume_partial"] and (r["interview_guidance"] or {}).get("calculation")
        r["rank"] = i if r["total_score"] is not None and not held else None
        if r["total_score"] is not None:
            r["recommendation"] = recommendation_for(r["total_score"])
        r["interview_guidance"] = present_recommendation(r, job, r)
        r["status"] = decision_status(r, r["interview_guidance"])
        if held:
            withhold_score(r)
        for key in ("portfolio_url", "resume_links", "education", "experience", "review", "qualification_checks"):
            del r[key]
    return rows


def withhold_score(result):
    for key in ("total_score", "skills_score", "education_score", "experience_score", "baseline_score",
                "model_score", "ai_summary", "recommendation"):
        result[key] = None


@app.get("/api/jobs/<int:job_id>/applicants")
@login_required
def job_applicants(job_id):
    job = own_job(job_id)
    if not job:
        return err("Job not found.", 404)
    return jsonify(applicants=ranked(job))


@app.get("/api/applicants/<int:applicant_id>")
@login_required
def applicant_detail(applicant_id):
    a = own_applicant(applicant_id)
    if not a:
        return err("Applicant not found.", 404)
    a.pop("resume_text", None)
    a["resume_available"] = bool(db.query(
        "SELECT 1 FROM applicant_resume_files WHERE applicant_id=%s", (applicant_id,), one=True))
    a["resume_can_attach"] = bool(a.pop("file_hash", None))
    result = db.query("SELECT * FROM screening_results WHERE applicant_id=%s AND baseline_score IS NOT NULL",
                      (applicant_id,), one=True)
    flags = db.query("SELECT * FROM anomalies WHERE applicant_id=%s ORDER BY "
                     "CASE severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, id", (applicant_id,))
    job = own_job(a["job_id"])
    guidance = present_recommendation(result, job, a)
    if result:
        stored_band = result["recommendation"]
        band = recommendation_for(result["total_score"])
        result["recommendation"] = band
        summary = result["ai_summary"] or ""
        if stored_band and stored_band != band and summary.startswith(stored_band + " with an overall score"):
            result["ai_summary"] = band + summary[len(stored_band):]
        result["interview_guidance"] = guidance
        if a["resume_partial"] and guidance.get("calculation"):
            withhold_score(result)
    a["status"] = decision_status(a, guidance)
    return jsonify(applicant=a, result=result, anomalies=flags, job=job)


@app.route("/api/applicants/<int:applicant_id>/resume", methods=["GET", "POST"])
@login_required
def applicant_resume(applicant_id):
    applicant = own_applicant(applicant_id)
    if not applicant:
        return err("Applicant not found.", 404)
    if request.method == "POST":
        upload = request.files.get("file")
        expected = applicant["file_hash"]
        if not expected:
            return err("The original file cannot be verified for this record. Upload it through Jobs & Screening.")
        if not upload:
            return err("Choose the original PDF.")
        data = upload.stream.read(10 * 1024 * 1024 + 1)
        if len(data) > 10 * 1024 * 1024 or not data.startswith(b"%PDF"):
            return err("Choose a PDF no larger than 10 MB.")
        if hashlib.sha256(data).hexdigest() != expected:
            return err("This is a different file. Choose the exact PDF used to screen this applicant.")
        stored = db.query("""INSERT INTO applicant_resume_files (applicant_id, pdf)
                             SELECT id, %s FROM applicants WHERE id=%s AND file_hash=%s
                             ON CONFLICT (applicant_id) DO NOTHING RETURNING applicant_id""",
                          (data, applicant_id, expected), one=True)
        if not stored and not own_applicant(applicant_id):
            return err("Applicant not found.", 404)
        return jsonify(ok=True)
    stored = db.query("SELECT pdf FROM applicant_resume_files WHERE applicant_id=%s", (applicant_id,), one=True)
    if not stored:
        return err("The original PDF was not stored. Attach the same PDF to view it here.", 404)
    name = secure_filename(applicant["file_name"] or "resume.pdf") or "resume.pdf"
    response = send_file(io.BytesIO(bytes(stored["pdf"])), mimetype="application/pdf", download_name=name)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.patch("/api/applicants/<int:applicant_id>")
@login_required
def update_applicant_status(applicant_id):
    payload = request.get_json(silent=True) or {}
    follow_ai = payload.get("follow_ai") is True
    status = payload.get("status")
    if not follow_ai and (not isinstance(status, str) or status not in APPLICANT_STATUSES):
        return err("Invalid status.")
    with db.transaction():
        applicant, job = lock_applicant_job(applicant_id)
        if not applicant:
            return err("Applicant not found.", 404)
        if job["status"] != "open":
            return err("Reopen screening to change decisions.", 409)
        if follow_ai:
            score = db.query("SELECT total_score, interview_guidance FROM screening_results WHERE applicant_id=%s AND baseline_score IS NOT NULL",
                             (applicant_id,), one=True)
            if not score:
                return err("Recalculate the score before following the AI recommendation.", 409)
            guidance = present_recommendation(score, job, applicant)
            db.query("UPDATE applicants SET status='new', decision_reviewed_at=NULL WHERE id=%s", (applicant_id,))
            return jsonify(ok=True, status=guidance["suggested_status"], decision_reviewed_at=None)
        result = db.query(
            "UPDATE applicants SET status=%s, decision_reviewed_at=NOW() WHERE id=%s RETURNING decision_reviewed_at",
            (status, applicant_id), one=True)
    return jsonify(ok=True, status=status, decision_reviewed_at=result["decision_reviewed_at"])


@app.delete("/api/applicants/<int:applicant_id>")
@login_required
def delete_applicant(applicant_id):
    with db.transaction():
        applicant, job = lock_applicant_job(applicant_id)
        if not applicant:
            return err("Applicant not found.", 404)
        if job["status"] != "open":
            return err("Reopen screening to remove applicants.", 409)
        db.query("DELETE FROM applicants WHERE id=%s", (applicant_id,))
    return jsonify(ok=True)


def lock_applicant_job(applicant_id):
    applicant = own_applicant(applicant_id)
    if not applicant:
        return None, None
    job = own_job(applicant["job_id"], lock=True)
    return (own_applicant(applicant_id), job) if job else (None, None)


@app.put("/api/applicants/<int:applicant_id>/review")
@login_required
def review_applicant(applicant_id):
    payload = request.get_json(silent=True) or {}
    with db.transaction():
        applicant, job = lock_applicant_job(applicant_id)
        if not applicant:
            return err("Applicant not found.", 404)
        if job["status"] != "open":
            return err("Reopen screening to review evidence.", 409)
        review = dict(applicant["review"])
        original = applicant["extracted_evidence"] or {
            key: applicant[key] for key in ("skills", "education", "experience")}
        original.setdefault("computed_total_years", float(applicant["total_experience_years"]))
        skills = applicant["skills"]
        if "skills" in payload:
            skills = clean_list(payload["skills"])
            if skills != applicant["skills"] or payload.get("confirm_skills"):
                review["skills"] = True
        education = applicant["education"]
        if "degree" in payload:
            degree = clean_str(payload["degree"], 160)
            field = clean_str(payload.get("field"), 120)
            level = payload.get("education_level")
            if level not in EDUCATION_OPTIONS:
                return err("Choose an education level.")
            if degree or field or level != "Any":
                education = [{"degree": degree, "field": field, "level": None if level == "Any" else level}]
            else:
                education = []
        for key, label in (("total_years", "Total years"), ("relevant_years", "Relevant years")):
            if key not in payload:
                continue
            try:
                value = payload[key]
                years = None if value in (None, "") else float(value)
            except (TypeError, ValueError):
                return err(f"Enter valid {label.lower()}.")
            if years is not None and not 0 <= years <= 80:
                return err(f"{label} must be between 0 and 80.")
            review[key] = years
            if key == "relevant_years":
                review["relevant_terms"] = job["relevant_terms"]
        total_years = review.get("total_years")
        if total_years is None:
            total_years = original["computed_total_years"]
        portfolio = applicant["portfolio_url"]
        if "portfolio_url" in payload:
            portfolio = safe_url(payload["portfolio_url"])
            if payload["portfolio_url"] and not portfolio:
                return err("Use a valid http:// or https:// portfolio link.")
            if portfolio != applicant["portfolio_url"]:
                review.pop("reviewed_portfolio", None)
        if "credential_verified" in payload:
            if payload["credential_verified"] and job["credential_name"]:
                review["verified_credential"] = job["credential_name"]
            else:
                review.pop("verified_credential", None)
        if "portfolio_reviewed" in payload:
            if payload["portfolio_reviewed"]:
                if not portfolio:
                    return err("Save a portfolio link before marking it reviewed.")
                review["reviewed_portfolio"] = portfolio
            else:
                review.pop("reviewed_portfolio", None)
        if "notes" in payload:
            review["notes"] = clean_str(payload["notes"], 1000)
        updated = db.query("""UPDATE applicants SET skills=%s, education=%s, extracted_evidence=%s,
                              review=%s, portfolio_url=%s, total_experience_years=%s
                              WHERE id=%s RETURNING *""",
                           (skills, Json(education), Json(original), Json(review), portfolio or None,
                            total_years, applicant_id),
                           one=True)
        scores, _ = screen_applicant(job, updated, current_plan()["ai_insights"])
    return jsonify(ok=True, total_score=None if updated["resume_partial"] else scores["total_score"])


@app.post("/api/applicants/<int:applicant_id>/rescreen")
@login_required
def rescreen_applicant(applicant_id):
    with db.transaction():
        applicant, job = lock_applicant_job(applicant_id)
        if not applicant:
            return err("Applicant not found.", 404)
        if job["status"] != "open":
            return err("Reopen screening to recalculate scores.", 409)
        applicant = retry_incomplete_resume(applicant, time.monotonic() + OCR_BUDGET)
        scores, _ = screen_applicant(job, applicant, current_plan()["ai_insights"])
    return jsonify(ok=True, total_score=None if applicant["resume_partial"] else scores["total_score"])


# =============================================================== anomalies
@app.get("/api/anomalies")
@login_required
def list_anomalies():
    rows = db.query(
        """SELECT x.id, x.type, x.severity, x.message, x.created_at, a.id AS applicant_id,
                  a.full_name, j.id AS job_id, j.title AS job_title
           FROM anomalies x JOIN applicants a ON a.id=x.applicant_id JOIN jobs j ON j.id=a.job_id
           WHERE j.user_id=%s AND x.type<>'system'
           ORDER BY CASE x.severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, x.created_at DESC""",
        (g.user_id,))
    return jsonify(anomalies=rows)


# ================================================================= reports
@app.get("/api/reports/job/<int:job_id>")
@login_required
def job_report(job_id):
    job = own_job(job_id)
    if not job:
        return err("Job not found.", 404)
    rows = ranked(job)
    scored = [r for r in rows if r["total_score"] is not None]
    scores = [float(r["total_score"]) for r in scored]
    by_rec = {}
    for r in scored:
        by_rec[r["recommendation"]] = by_rec.get(r["recommendation"], 0) + 1
    skill_gap = {}
    for r in scored:
        for s in r["missing_skills"] or []:
            skill_gap[s] = skill_gap.get(s, 0) + 1
    summary = {
        "total": len(rows),
        "average": round(sum(scores) / len(scores), 1) if scores else 0,
        "highest": max(scores) if scores else 0,
        "lowest": min(scores) if scores else 0,
        "flagged": sum(1 for r in rows if r["anomaly_count"]),
        "by_recommendation": by_rec,
        "skill_gaps": sorted(({"skill": k, "count": v} for k, v in skill_gap.items()),
                             key=lambda x: -x["count"])[:8],
    }
    return jsonify(job=job, summary=summary, applicants=rows)


def csv_cell(value):
    text = "" if value is None else str(value)
    return "'" + text if text.lstrip()[:1] in ("=", "+", "-", "@") else text


def report_csv(rows):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Rank", "Name", "Email", "Phone", "Total Score", "Skills Score", "Education Score",
                "Experience Score", "Years Experience", "Match Band", "AI Recommendation",
                "Suggestion Reason", "Screening Decision", "Historical Status", "Matched Skills",
                "Missing Skills", "Flags", "AI Summary", "Required Review Pending", "Resume Partially Read"])
    for r in rows:
        w.writerow([csv_cell(x) for x in [
            r["rank"], r["full_name"], r["email"], r["phone"], r["total_score"], r["skills_score"],
            r["education_score"], r["experience_score"], r["total_experience_years"], r["recommendation"],
            (r["interview_guidance"] or {}).get("label"),
            (r["interview_guidance"] or {}).get("reason"),
            APPLICANT_STATUSES.get(r["status"], LEGACY_STATUS_LABELS.get(r["status"], r["status"])),
            LEGACY_STATUS_LABELS.get(r["legacy_screening_status"]), "; ".join(r["matched_skills"] or []),
            "; ".join(r["missing_skills"] or []),
            r["anomaly_count"], r["ai_summary"], r["review_pending"], r["resume_partial"]]])
    return out.getvalue().encode("utf-8-sig")


def report_filename(job):
    title = re.sub(r"[^A-Za-z0-9_-]+", "_", job["title"]) or "report"
    return f"screening_{title}.csv"


@app.get("/api/reports/job/<int:job_id>/csv")
@login_required
def job_report_csv(job_id):
    job = own_job(job_id)
    if not job:
        return err("Job not found.", 404)
    return Response(report_csv(ranked(job)), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{report_filename(job)}"'})


@app.get("/api/jobs/<int:job_id>/interview-email")
@login_required
def interview_email(job_id):
    job = own_job(job_id)
    if not job:
        return err("Job not found.", 404)
    if job["status"] != "closed":
        return err("End job screening before preparing the interviewer handoff.", 409)
    report_rows = ranked(job)
    applicants = [row for row in report_rows if row["status"] == "shortlisted"]
    if not applicants:
        return err("There are no shortlisted applicants for this job.")
    requested = request.args.get("format")
    if requested not in (None, "zip", "draft"):
        return err("Unsupported handoff format.")
    missing = [row["full_name"] or f"Applicant {row['id']}" for row in applicants if not row["resume_available"]]
    if missing:
        return err("Attach the original PDF for: " + ", ".join(missing) + ".")
    title = " ".join(job["title"].split())
    if not requested:
        return jsonify(count=len(applicants), report_count=len(report_rows), subject="Interview shortlist - " + title,
                       gmail_client_id=os.getenv("GMAIL_OAUTH_CLIENT_ID", ""))
    if requested == "draft" and not os.getenv("GMAIL_OAUTH_CLIENT_ID"):
        return err("Google OAuth is not configured for this HirePoint deployment.")
    ids = [row["id"] for row in applicants]
    files = db.query(
        "SELECT applicant_id, octet_length(pdf) AS length FROM applicant_resume_files WHERE applicant_id=ANY(%s)",
        (ids,))
    if {item["applicant_id"] for item in files} != set(ids):
        return err("A shortlisted file changed. Refresh the job and try again.")
    if sum(item["length"] for item in files) > PDF_LIMIT:
        return err("The shortlist PDFs exceed the 18 MB handoff limit. Download individual résumés and share them separately.")
    rows = db.query("SELECT applicant_id, pdf FROM applicant_resume_files WHERE applicant_id=ANY(%s)", (ids,))
    pdfs = {row["applicant_id"]: bytes(row["pdf"]) for row in rows}
    if set(pdfs) != set(ids):
        return err("A shortlisted file changed. Refresh the job and try again.")
    csv_file = report_csv(report_rows)
    if requested == "draft" and len(csv_file) + sum(len(pdf) for pdf in pdfs.values()) > PDF_LIMIT:
        return err("The CSV and shortlisted PDFs exceed the 18 MiB Gmail handoff limit.")
    result = build_handoff(job, pdfs, applicants, report_filename(job), csv_file, requested)
    if requested == "draft":
        response = jsonify(raw=result)
    else:
        response = send_file(result, mimetype="application/zip", as_attachment=True,
                             download_name="interview_shortlist.zip")
    response.headers["Cache-Control"] = "private, no-store"
    return response


# ============================================================ subscription
def subscription_payload(user_id):
    plan = current_plan(user_id)
    history = db.query(
        "SELECT id, plan, amount_php, status, created_at FROM subscriptions WHERE user_id=%s "
        "ORDER BY created_at DESC, id DESC LIMIT 10", (user_id,))
    return {"plan": plan["key"], "spec": plan, "plans": plans.public_plans(),
            "usage": usage_for(user_id), "history": history}


@app.get("/api/plans")
def list_plans():
    """Public: the plans companies can subscribe to. Applicants never pay."""
    return jsonify(plans=plans.public_plans())


@app.get("/api/subscription")
@login_required
def get_subscription():
    return jsonify(subscription_payload(g.user_id))


@app.post("/api/subscription")
@login_required
def change_subscription():
    """DEMO checkout: switches the plan and records a 'demo' transaction. No card data is collected
    and no real payment is made. A real payment gateway would confirm payment before this update."""
    d = request.get_json(silent=True) or {}
    key = (d.get("plan") or "").strip().lower()
    if key not in plans.PLANS:
        return err("Unknown plan.")
    plan = plans.PLANS[key]
    db.query("UPDATE users SET plan=%s, plan_started_at=NOW() WHERE id=%s", (key, g.user_id))
    db.query("INSERT INTO subscriptions (user_id, plan, amount_php, status) VALUES (%s,%s,%s,'demo')",
             (g.user_id, key, plan["price_php"]))
    return jsonify(subscription_payload(g.user_id))


# ===================================================================== misc
@app.get("/api/health")
def health():
    try:
        db.query("SELECT baseline_score, interview_guidance FROM screening_results LIMIT 0")
        db.query("SELECT model_weight, screening_closed_at, skill_recency_years FROM jobs LIMIT 0")
        db.query("SELECT resume_partial, legacy_screening_status, decision_reviewed_at FROM applicants LIMIT 0")
        db.query("SELECT applicant_id FROM screening_usage LIMIT 0")
        db.query("SELECT applicant_id FROM applicant_resume_files LIMIT 0")
        db_ok = True
    except Exception as e:
        log.error("DB check failed: %s", e)
        db_ok = False
    from ml_service import load_model
    try:
        load_model()
        model_ok = True
    except Exception:
        model_ok = False
    ready = db_ok and model_ok
    return jsonify(status="ok" if ready else "error", database=db_ok, model_ready=model_ok,
                   model=ai_service.MODEL, ocr_available=bool(ocr_binary()), screening_release=7), 200 if ready else 503


# Serve the frontend too when running locally (so one command starts everything).
@app.get("/")
def index():
    if (FRONTEND_DIR / "index.html").exists():
        return send_from_directory(FRONTEND_DIR, "index.html")
    return jsonify(message="HirePoint AI API is running.")


@app.get("/<path:path>")
def static_files(path):
    if path.startswith("api/") or not (FRONTEND_DIR / path).is_file():
        return err("Not found.", 404)
    return send_from_directory(FRONTEND_DIR, path)


ensure_subscription_schema()   # adds the plan column / subscriptions table if missing


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 5000)), debug=os.getenv("FLASK_DEBUG") == "1")
