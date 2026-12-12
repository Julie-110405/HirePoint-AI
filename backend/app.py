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
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from functools import wraps
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

import jwt
from flask import Flask, Response, g, jsonify, request, send_from_directory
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
from resume_parser import extract_pdf_text

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("hirepoint")

SECRET_KEY = os.getenv("SECRET_KEY") or os.urandom(32).hex()
if not os.getenv("SECRET_KEY"):
    log.warning("SECRET_KEY not set - using a temporary one. Logins reset on every restart.")

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
EDUCATION_OPTIONS = ["High School", "Associate", "Bachelor", "Master", "Doctorate"]
APPLICANT_STATUSES = ["new", "shortlisted", "interview", "hired", "rejected"]
MAX_FILES_PER_UPLOAD = 20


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


def own_job(job_id):
    return db.query("SELECT * FROM jobs WHERE id=%s AND user_id=%s", (job_id, g.user_id), one=True)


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
        """SELECT COUNT(*) AS n FROM applicants a JOIN jobs j ON j.id=a.job_id
           WHERE j.user_id=%s AND a.created_at >= date_trunc('month', NOW())""", (user_id,), one=True)
    jobs = db.query("SELECT COUNT(*) AS n FROM jobs WHERE user_id=%s", (user_id,), one=True)
    return {"resumes_this_month": int(month["n"]), "jobs": int(jobs["n"])}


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
    for x in (v or []):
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
                           "start": clean_str(e.get("start"), 20), "end": clean_str(e.get("end"), 20)})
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
              matched_skills, missing_skills, strengths, concerns, recommendation, ai_summary)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (applicant_id) DO UPDATE SET
              job_id=EXCLUDED.job_id, skills_score=EXCLUDED.skills_score,
              education_score=EXCLUDED.education_score, experience_score=EXCLUDED.experience_score,
              total_score=EXCLUDED.total_score, matched_skills=EXCLUDED.matched_skills,
              missing_skills=EXCLUDED.missing_skills, strengths=EXCLUDED.strengths,
              concerns=EXCLUDED.concerns, recommendation=EXCLUDED.recommendation,
              ai_summary=EXCLUDED.ai_summary, created_at=NOW()""",
        (applicant["id"], job["id"], scores["skills_score"], scores["education_score"],
         scores["experience_score"], scores["total_score"], scores["matched_skills"],
         scores["missing_skills"], ev["strengths"], ev["concerns"], scores["recommendation"], ev["summary"]))
    return scores


def run_anomaly_checks(job, applicant, stated_years=None, ai_used=True):
    others = db.query(
        "SELECT id, full_name, email, phone, file_hash FROM applicants WHERE job_id=%s AND id<>%s",
        (job["id"], applicant["id"]))
    flags = anomaly.detect(applicant, job, others, stated_years)
    db.query("DELETE FROM anomalies WHERE applicant_id=%s AND type<>'system'", (applicant["id"],))
    for f in flags:
        db.query("INSERT INTO anomalies (applicant_id, type, severity, message) VALUES (%s,%s,%s,%s)",
                 (applicant["id"], f["type"], f["severity"], f["message"]))
    if not ai_used:
        db.query("INSERT INTO anomalies (applicant_id, type, severity, message) VALUES (%s,'system','low',%s)",
                 (applicant["id"], "AI service was unavailable, so basic keyword extraction was used. Review manually."))
    return flags


def process_resume(job, file_storage, deep=True):
    data = file_storage.read()
    filename = secure_filename(file_storage.filename or "resume.pdf") or "resume.pdf"
    if not data:
        raise ValueError("File is empty.")
    if len(data) > 10 * 1024 * 1024:
        raise ValueError("File is larger than 10 MB.")
    text = extract_pdf_text(data)
    file_hash = hashlib.sha256(data).hexdigest()

    raw, ai_used = ai_service.analyze_resume(text)
    p = sanitize_parsed(raw)
    computed = scoring.compute_experience_years(p["experience"])
    years = computed if computed is not None else p["stated_years"]

    row = db.query(
        """INSERT INTO applicants
             (job_id, full_name, email, phone, location, file_name, file_hash, resume_text, skills,
              education, experience, total_experience_years, summary)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
        (job["id"], p["full_name"], p["email"], p["phone"], p["location"], filename, file_hash, text,
         p["skills"], Json(p["education"]), Json(p["experience"]), years, p["summary"]), one=True)

    # All plans use the local model; paid plans include score breakdown.
    scores = save_result(job, row, use_ai=ai_used and deep)
    flags = run_anomaly_checks(job, row, p["stated_years"], ai_used)
    return {"applicant_id": row["id"], "name": row["full_name"], "total_score": scores["total_score"],
            "recommendation": scores["recommendation"], "flags": len(flags), "ai_used": ai_used}


# ===================================================================== auth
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
             (SELECT COUNT(*) FROM applicants a JOIN jobs j ON j.id=a.job_id
                WHERE j.user_id=%(u)s AND a.status='shortlisted')                      AS shortlisted,
             (SELECT COALESCE(ROUND(AVG(r.total_score),1),0) FROM screening_results r JOIN jobs j ON j.id=r.job_id
                WHERE j.user_id=%(u)s)                                                  AS avg_score,
             (SELECT COUNT(DISTINCT x.applicant_id) FROM anomalies x JOIN applicants a ON a.id=x.applicant_id
                JOIN jobs j ON j.id=a.job_id WHERE j.user_id=%(u)s AND x.type<>'system') AS flagged""",
        {"u": uid}, one=True)
    distribution = db.query(
        """SELECT CASE WHEN r.total_score>=80 THEN 'Strong (80-100)'
                       WHEN r.total_score>=65 THEN 'Good (65-79)'
                       WHEN r.total_score>=50 THEN 'Possible (50-64)'
                       ELSE 'Weak (0-49)' END AS bucket, COUNT(*) AS count
           FROM screening_results r JOIN jobs j ON j.id=r.job_id WHERE j.user_id=%s GROUP BY 1""", (uid,))
    by_status = db.query(
        """SELECT a.status, COUNT(*) AS count FROM applicants a JOIN jobs j ON j.id=a.job_id
           WHERE j.user_id=%s GROUP BY a.status""", (uid,))
    jobs = db.query(
        """SELECT j.id, j.title, j.status, COUNT(a.id) AS applicants,
                  COALESCE(ROUND(AVG(r.total_score),1),0) AS avg_score,
                  COALESCE(MAX(r.total_score),0) AS top_score
           FROM jobs j LEFT JOIN applicants a ON a.job_id=j.id
                       LEFT JOIN screening_results r ON r.applicant_id=a.id
           WHERE j.user_id=%s GROUP BY j.id ORDER BY j.created_at DESC LIMIT 8""", (uid,))
    top = db.query(
        """SELECT a.id, a.full_name, j.title AS job_title, r.total_score, r.recommendation
           FROM screening_results r JOIN applicants a ON a.id=r.applicant_id JOIN jobs j ON j.id=r.job_id
           WHERE j.user_id=%s ORDER BY r.total_score DESC LIMIT 5""", (uid,))
    recent = db.query(
        """SELECT a.id, a.full_name, a.created_at, j.title AS job_title, r.total_score
           FROM applicants a JOIN jobs j ON j.id=a.job_id LEFT JOIN screening_results r ON r.applicant_id=a.id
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
        ws, we, wx = int(d.get("weight_skills", 50)), int(d.get("weight_education", 20)), int(d.get("weight_experience", 30))
    except (TypeError, ValueError):
        return None, "Experience and weights must be numbers."
    if not 0 <= exp <= 50:
        return None, "Experience must be between 0 and 50 years."
    if min(ws, we, wx) < 0 or ws + we + wx != 100:
        return None, "Scoring weights must add up to exactly 100."
    status = d.get("status") if d.get("status") in ("open", "closed") else "open"
    return {"title": title, "department": clean_str(d.get("department"), 120),
            "location": clean_str(d.get("location"), 120),
            "employment_type": clean_str(d.get("employment_type"), 40) or "Full-time",
            "description": clean_str(d.get("description"), 5000) if d.get("description") else None,
            "required_skills": skills, "min_education": edu, "min_experience_years": exp,
            "weight_skills": ws, "weight_education": we, "weight_experience": wx, "status": status}, None


@app.get("/api/jobs")
@login_required
def list_jobs():
    rows = db.query(
        """SELECT j.*, COUNT(a.id) AS applicant_count,
                  COALESCE(ROUND(AVG(r.total_score),1),0) AS avg_score
           FROM jobs j LEFT JOIN applicants a ON a.job_id=j.id
                       LEFT JOIN screening_results r ON r.applicant_id=a.id
           WHERE j.user_id=%s GROUP BY j.id ORDER BY j.created_at DESC""", (g.user_id,))
    return jsonify(jobs=rows)


@app.post("/api/jobs")
@login_required
def create_job():
    p, msg = read_job_payload(request.get_json(silent=True) or {})
    if msg:
        return err(msg)
    plan = current_plan()
    if plan["max_jobs"] is not None and usage_for(g.user_id)["jobs"] >= plan["max_jobs"]:
        return upgrade_err(f"The {plan['name']} plan allows {plan['max_jobs']} job postings. "
                           "Upgrade your plan to create more.")
    job = db.query(
        """INSERT INTO jobs (user_id,title,department,location,employment_type,description,required_skills,
                             min_education,min_experience_years,weight_skills,weight_education,weight_experience,status)
           VALUES (%(u)s,%(title)s,%(department)s,%(location)s,%(employment_type)s,%(description)s,%(required_skills)s,
                   %(min_education)s,%(min_experience_years)s,%(weight_skills)s,%(weight_education)s,
                   %(weight_experience)s,%(status)s) RETURNING *""", {**p, "u": g.user_id}, one=True)
    return jsonify(job=job), 201


@app.get("/api/jobs/<int:job_id>")
@login_required
def get_job(job_id):
    job = own_job(job_id)
    return jsonify(job=job) if job else err("Job not found.", 404)


@app.put("/api/jobs/<int:job_id>")
@login_required
def update_job(job_id):
    if not own_job(job_id):
        return err("Job not found.", 404)
    p, msg = read_job_payload(request.get_json(silent=True) or {})
    if msg:
        return err(msg)
    job = db.query(
        """UPDATE jobs SET title=%(title)s, department=%(department)s, location=%(location)s,
             employment_type=%(employment_type)s, description=%(description)s, required_skills=%(required_skills)s,
             min_education=%(min_education)s, min_experience_years=%(min_experience_years)s,
             weight_skills=%(weight_skills)s, weight_education=%(weight_education)s,
             weight_experience=%(weight_experience)s, status=%(status)s
           WHERE id=%(id)s AND user_id=%(u)s RETURNING *""", {**p, "id": job_id, "u": g.user_id}, one=True)
    return jsonify(job=job)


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
    """Recalculate every applicant's score (e.g. after changing requirements or weights)."""
    job = own_job(job_id)
    if not job:
        return err("Job not found.", 404)
    rows = db.query("SELECT * FROM applicants WHERE job_id=%s", (job_id,))
    for a in rows:
        save_result(job, a, use_ai=current_plan()["ai_insights"])
        run_anomaly_checks(job, a)
    return jsonify(ok=True, rescreened=len(rows))


# ============================================================ resume upload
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
    if len(files) > MAX_FILES_PER_UPLOAD:
        return err(f"Upload at most {MAX_FILES_PER_UPLOAD} resumes at a time.")
    plan = current_plan()
    if len(files) > plan["files_per_upload"]:
        return upgrade_err(f"The {plan['name']} plan screens up to {plan['files_per_upload']} resumes per upload. "
                           "Upgrade for larger batches.")
    if plan["resumes_per_month"] is not None:
        left = plan["resumes_per_month"] - usage_for(g.user_id)["resumes_this_month"]
        if len(files) > max(left, 0):
            return upgrade_err(f"You have {max(left, 0)} resume(s) left this month on the {plan['name']} plan "
                               f"(limit {plan['resumes_per_month']}). Upgrade to keep screening.")
    deep = plan["ai_insights"]
    results = []
    for f in files:
        name = f.filename or "resume.pdf"
        try:
            if not name.lower().endswith(".pdf"):
                raise ValueError("Only PDF files are accepted.")
            results.append({"file": name, "ok": True, **process_resume(job, f, deep)})
        except ValueError as e:
            results.append({"file": name, "ok": False, "error": str(e)})
        except Exception:
            log.exception("Failed to process %s", name)
            results.append({"file": name, "ok": False, "error": "Unexpected error while screening this file."})
    return jsonify(results=results)


# ============================================================== applicants
RANKED_SQL = """
SELECT a.id, a.full_name, a.email, a.phone, a.skills, a.total_experience_years, a.status, a.file_name,
       a.created_at, r.total_score, r.skills_score, r.education_score, r.experience_score, r.recommendation,
       r.matched_skills, r.missing_skills, r.strengths, r.concerns, r.ai_summary,
       (SELECT COUNT(*) FROM anomalies x WHERE x.applicant_id=a.id AND x.type<>'system') AS anomaly_count
FROM applicants a LEFT JOIN screening_results r ON r.applicant_id=a.id
WHERE a.job_id=%s ORDER BY r.total_score DESC NULLS LAST, a.id"""


def ranked(job_id):
    rows = db.query(RANKED_SQL, (job_id,))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return rows


@app.get("/api/jobs/<int:job_id>/applicants")
@login_required
def job_applicants(job_id):
    if not own_job(job_id):
        return err("Job not found.", 404)
    return jsonify(applicants=ranked(job_id))


@app.get("/api/applicants/<int:applicant_id>")
@login_required
def applicant_detail(applicant_id):
    a = own_applicant(applicant_id)
    if not a:
        return err("Applicant not found.", 404)
    a.pop("resume_text", None)
    result = db.query("SELECT * FROM screening_results WHERE applicant_id=%s", (applicant_id,), one=True)
    flags = db.query("SELECT * FROM anomalies WHERE applicant_id=%s ORDER BY "
                     "CASE severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, id", (applicant_id,))
    job = db.query("SELECT id, title, required_skills, min_education, min_experience_years, "
                   "weight_skills, weight_education, weight_experience FROM jobs WHERE id=%s", (a["job_id"],), one=True)
    return jsonify(applicant=a, result=result, anomalies=flags, job=job)


@app.patch("/api/applicants/<int:applicant_id>")
@login_required
def update_applicant_status(applicant_id):
    if not own_applicant(applicant_id):
        return err("Applicant not found.", 404)
    status = (request.get_json(silent=True) or {}).get("status")
    if status not in APPLICANT_STATUSES:
        return err("Invalid status.")
    db.query("UPDATE applicants SET status=%s WHERE id=%s", (status, applicant_id))
    return jsonify(ok=True, status=status)


@app.delete("/api/applicants/<int:applicant_id>")
@login_required
def delete_applicant(applicant_id):
    if not own_applicant(applicant_id):
        return err("Applicant not found.", 404)
    db.query("DELETE FROM applicants WHERE id=%s", (applicant_id,))
    return jsonify(ok=True)


@app.post("/api/applicants/<int:applicant_id>/rescreen")
@login_required
def rescreen_applicant(applicant_id):
    a = own_applicant(applicant_id)
    if not a:
        return err("Applicant not found.", 404)
    job = own_job(a["job_id"])
    scores = save_result(job, a, use_ai=current_plan()["ai_insights"])
    run_anomaly_checks(job, a)
    return jsonify(ok=True, total_score=scores["total_score"])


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
    rows = ranked(job_id)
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


def _csv_cell(v):
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@") else s  # block spreadsheet formula injection


@app.get("/api/reports/job/<int:job_id>/csv")
@login_required
def job_report_csv(job_id):
    job = own_job(job_id)
    if not job:
        return err("Job not found.", 404)
    if not current_plan()["csv_export"]:
        return upgrade_err("CSV export is available on the Pro and Business plans.")
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Rank", "Name", "Email", "Phone", "Total Score", "Skills Score", "Education Score",
                "Experience Score", "Years Experience", "Recommendation", "Status", "Matched Skills",
                "Missing Skills", "Flags", "AI Summary"])
    for r in ranked(job_id):
        w.writerow([_csv_cell(x) for x in [
            r["rank"], r["full_name"], r["email"], r["phone"], r["total_score"], r["skills_score"],
            r["education_score"], r["experience_score"], r["total_experience_years"], r["recommendation"],
            r["status"], "; ".join(r["matched_skills"] or []), "; ".join(r["missing_skills"] or []),
            r["anomaly_count"], r["ai_summary"]]])
    fname = re.sub(r"[^A-Za-z0-9_-]+", "_", job["title"]) or "report"
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="screening_{fname}.csv"'})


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
        db.query("SELECT 1")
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
    return jsonify(status="ok" if db_ok and model_ok else "error", database=db_ok, model_ready=model_ok, model=ai_service.MODEL)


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
