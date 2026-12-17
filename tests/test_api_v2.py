"""Run against an isolated test PostgreSQL database, not the live Railway database."""
import base64
import io
from email import policy
from email.parser import BytesParser
from zipfile import ZipFile
import os
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
FIXTURES = Path(__file__).parent / "fixtures"


def run():
    import psycopg2
    from psycopg2.extensions import make_dsn
    from psycopg2 import sql
    from uuid import uuid4

    test_dsn = os.getenv("HIREPOINT_TEST_DATABASE_URL")
    if not test_dsn:
        raise SystemExit("Set HIREPOINT_TEST_DATABASE_URL to a dedicated test PostgreSQL connection.")
    namespace = "hirepoint_test_" + uuid4().hex
    with psycopg2.connect(test_dsn) as admin:
        with admin.cursor() as cursor:
            cursor.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(namespace)))
        admin.commit()
        os.environ["DATABASE_URL"] = make_dsn(test_dsn, options="-c search_path=" + namespace)
        os.environ.setdefault("SECRET_KEY", "synthetic-test-signing-key-local-only")
        try:
            with psycopg2.connect(os.environ["DATABASE_URL"]) as connection:
                with connection.cursor() as cursor:
                    cursor.execute((ROOT / "database" / "schema.sql").read_text())
                    cursor.execute("INSERT INTO users(full_name,email,password_hash) VALUES ('Demo','old@example.test','demo') RETURNING id")
                    old_user = cursor.fetchone()[0]
                    cursor.execute("INSERT INTO jobs(user_id,title) VALUES (%s,'Legacy job') RETURNING id", (old_user,))
                    old_job = cursor.fetchone()[0]
                    cursor.execute("INSERT INTO jobs(user_id,title,status) VALUES (%s,'Old closed job','closed') RETURNING id", (old_user,))
                    legacy_closed_job = cursor.fetchone()[0]
                    cursor.execute("INSERT INTO applicants(job_id,full_name,status) VALUES (%s,'Legacy Applicant','hired') RETURNING id", (old_job,))
                    old_applicant = cursor.fetchone()[0]
                    cursor.execute("INSERT INTO screening_results(applicant_id,job_id,total_score) VALUES (%s,%s,88)", (old_applicant, old_job))
            with psycopg2.connect(os.environ["DATABASE_URL"]) as connection:
                with connection.cursor() as cursor:
                    for _ in range(2):
                        cursor.execute((ROOT / "database" / "migration_screening_v2.sql").read_text())
                        cursor.execute((ROOT / "database" / "migration_screening_v7.sql").read_text())
                    cursor.execute("SELECT COUNT(*) FROM screening_usage")
                    assert cursor.fetchone()[0] == 1
                    cursor.execute("SELECT full_name FROM applicants WHERE id=%s", (old_applicant,))
                    assert cursor.fetchone()[0] == "Legacy Applicant"
            import app as server
            client = server.app.test_client()

            def call(method, endpoint, expected=200, auth=None, **kwargs):
                result = client.open("/api" + endpoint, method=method, headers=auth or {}, **kwargs)
                assert result.status_code == expected, (method, endpoint, result.status_code, result.get_data(as_text=True))
                return result

            def register(name):
                result = call("POST", "/auth/register", 201, json={"full_name": name, "email": name + "@example.test",
                              "password": "capstone-demo-password"}).json
                return {"Authorization": "Bearer " + result["token"]}

            headers = register("recruiter")
            other = register("separate")
            old_headers = {"Authorization": "Bearer " + server.make_token(old_user)}
            assert call("GET", f"/jobs/{legacy_closed_job}", auth=old_headers).json["job"]["screening_closed_at"] is None
            assert call("GET", f"/jobs/{old_job}/applicants", auth=old_headers).json["applicants"][0]["rank"] is None
            call("POST", f"/jobs/{old_job}/rescreen", auth=old_headers)
            assert call("GET", f"/jobs/{old_job}/applicants", auth=old_headers).json["applicants"][0]["rank"] == 1
            assert call("GET", "/health").json["model"] == "random-forest-external-pilot-v3"
            legacy = call("GET", f"/applicants/{old_applicant}", auth=old_headers).json
            assert legacy["applicant"]["status"] == legacy["applicant"]["legacy_screening_status"] == "hired"
            call("PATCH", f"/applicants/{old_applicant}", 400, old_headers, json={"status": "hired"})
            call("PATCH", f"/applicants/{old_applicant}", auth=old_headers, json={"status": "shortlisted"})
            call("POST", f"/applicants/{old_applicant}/rescreen", auth=old_headers)
            legacy = call("GET", f"/applicants/{old_applicant}", auth=old_headers).json
            assert legacy["applicant"]["status"] == "shortlisted" and legacy["applicant"]["legacy_screening_status"] == "hired"
            suggestions = call("POST", "/jobs/skill-suggestions", auth=headers,
                               json={"skills": ["Pyhton", "Java", "C++"]}).json["suggestions"]
            assert suggestions == [{"typed": "Pyhton", "suggested": "python"}]
            with patch("ml_service.load_model", side_effect=RuntimeError("fixture")):
                assert not call("GET", "/health", 503).json["model_ready"]

            payload = {"title": "Registered Nurse", "required_skills": ["patient assessment", "clinical documentation"],
                       "min_education": "Bachelor", "accepted_fields": ["Nursing"], "min_experience_years": 2,
                       "relevant_terms": ["Registered Nurse"], "credential_name": "Demo license"}
            job = call("POST", "/jobs", 201, headers, json=payload).json["job"]["id"]
            video = {"title": "Video Editor", "required_skills": ["video editing"], "min_education": "Any",
                     "portfolio_mode": "required", "model_weight": 0}
            video_id = call("POST", "/jobs", 201, headers, json=video).json["job"]["id"]
            call("POST", "/jobs", 201, headers, json=video)
            call("GET", f"/jobs/{job}/applicants", 404, other)

            def upload(job_id, *names):
                return call("POST", f"/jobs/{job_id}/upload", auth=headers, data={
                    "files": [(io.BytesIO((FIXTURES / name).read_bytes()), name) for name in names]
                }, content_type="multipart/form-data").json["results"]

            response = upload(job, "nurse_biology.pdf", "nurse_bsn.pdf", "unreadable_resume.pdf")
            weak, strong, invalid = response
            assert weak["ok"] and strong["ok"] and invalid["ok"]
            assert invalid["resume_partial"] and invalid["total_score"] is None
            assert strong["total_score"] > weak["total_score"] and strong["review_pending"]
            assert not upload(job, "nurse_bsn.pdf")[0]["ok"]
            aid = strong["id"]
            call("GET", f"/applicants/{aid}", 404, other)
            call("PUT", f"/applicants/{aid}/review", auth=headers,
                 json={"credential_verified": True, "relevant_years": 3, "total_years": 4})
            detail = call("GET", f"/applicants/{aid}", auth=headers).json
            assert detail["result"]["interview_guidance"]["label"] == "Consider for Interview"
            assert detail["applicant"]["status"] == "shortlisted"
            assert detail["applicant"]["total_experience_years"] == 4
            assert not detail["result"]["review_pending"]
            changed = call("PUT", f"/jobs/{job}", auth=headers, json={**payload, "accepted_fields": ["Biology"]}).json
            assert changed["rescreened"] == 3
            assert call("GET", f"/applicants/{aid}", auth=headers).json["result"]["review_pending"]
            call("GET", f"/reports/job/{job}", auth=headers)

            with patch.object(server, "screen_applicant", side_effect=RuntimeError("simulate failed screen")):
                assert not upload(video_id, "video_editor_portfolio.pdf")[0]["ok"]
            assert not call("GET", f"/jobs/{video_id}/applicants", auth=headers).json["applicants"]
            video_app = upload(video_id, "video_editor_portfolio.pdf")[0]
            assert video_app["ok"] and video_app["review_pending"]
            video_aid = video_app["id"]
            detail = call("GET", f"/applicants/{video_aid}", auth=headers).json
            url = detail["applicant"]["resume_links"][0]
            assert detail["result"]["model_score"] is not None
            assert detail["job"]["model_weight"] == 50
            guidance = detail["result"]["interview_guidance"]
            assert guidance["label"] == "Consider for Interview" and guidance["suggested_status"] == "shortlisted"
            assert "Video Editor" in guidance["reason"]
            assert detail["applicant"]["status"] == "shortlisted" and not detail["applicant"]["decision_reviewed_at"]
            assert detail["applicant"]["resume_available"]
            original_pdf = (FIXTURES / "video_editor_portfolio.pdf").read_bytes()
            pdf_path = f"/applicants/{video_aid}/resume"
            call("GET", pdf_path, 401)
            call("GET", pdf_path, 404, other)
            pdf = call("GET", pdf_path, auth=headers)
            assert pdf.mimetype == "application/pdf" and pdf.data == original_pdf
            assert "no-store" in pdf.headers["Cache-Control"]
            server.db.query("DELETE FROM applicant_resume_files WHERE applicant_id=%s", (video_aid,))
            call("GET", pdf_path, 404, headers)

            def attach(data, access, status):
                return call("POST", pdf_path, status, access,
                            data={"file": (io.BytesIO(data), "original.pdf")})

            attach(original_pdf, other, 404)
            attach((FIXTURES / "partial_resume.pdf").read_bytes(), headers, 400)
            before_attach = call("GET", "/subscription", auth=headers).json["usage"]
            attach(original_pdf, headers, 200)
            attach(original_pdf, headers, 200)
            assert call("GET", pdf_path, auth=headers).data == original_pdf
            assert call("GET", "/subscription", auth=headers).json["usage"] == before_attach
            call("PATCH", f"/applicants/{video_aid}", auth=headers, json={"status": "new"})
            call("POST", f"/applicants/{video_aid}/rescreen", auth=headers)
            after_decision = call("GET", f"/applicants/{video_aid}", auth=headers).json["applicant"]
            assert after_decision["status"] == "new" and after_decision["decision_reviewed_at"]

            reset = call("PATCH", f"/applicants/{video_aid}", auth=headers, json={"follow_ai": True}).json
            assert reset["status"] == "shortlisted" and reset["decision_reviewed_at"] is None
            assert call("GET", f"/applicants/{video_aid}", auth=headers).json["applicant"]["status"] == "shortlisted"
            call("PUT", f"/applicants/{video_aid}/review", 400, headers, json={"portfolio_url": "javascript:example"})
            call("PUT", f"/applicants/{video_aid}/review", auth=headers,
                 json={"portfolio_url": url, "portfolio_reviewed": True, "skills": [], "confirm_skills": True})
            detail = call("GET", f"/applicants/{video_aid}", auth=headers).json
            assert detail["result"]["skills_score"] == 0 and not detail["result"]["review_pending"]
            partial = upload(video_id, "partial_resume.pdf")[0]
            assert partial["ok"] and partial["resume_partial"]
            screening = f"/jobs/{video_id}/screening-status"
            handoff = f"/jobs/{video_id}/interview-email"
            call("GET", handoff, 409, headers)
            call("PATCH", screening, 404, other, json={"status": "closed"})
            server.db.query("UPDATE screening_results SET total_score=60 WHERE applicant_id=%s", (partial["id"],))
            possible = call("GET", f"/applicants/{partial['id']}", auth=headers).json
            assert possible["result"]["total_score"] is None and possible["applicant"]["status"] == "new"
            assert possible["result"]["interview_guidance"]["label"] == "Needs Further Review"
            weak = call("GET", f"/applicants/{video_aid}", auth=headers).json
            assert weak["result"]["recommendation"] == "Weak Match" and weak["applicant"]["status"] == "rejected"
            assert call("PATCH", screening, 409, headers, json={"status": "closed"}).json["pending"] == 1
            call("PATCH", f"/applicants/{video_aid}", auth=headers, json={"status": "shortlisted"})
            closed_at = call("PATCH", screening, auth=headers, json={"status": "closed", "confirm_pending": True}).json["screening_closed_at"]
            assert closed_at and call("PATCH", screening, auth=headers, json={"status": "closed"}).json["screening_closed_at"] == closed_at
            assert call("GET", f"/jobs/{video_id}", auth=headers).json["job"]["screening_closed_at"] == closed_at
            assert call("GET", handoff, auth=headers).json["count"] == 1
            call("GET", handoff, 404, other)
            call("POST", f"/jobs/{video_id}/upload", 400, headers)
            call("PATCH", f"/applicants/{video_aid}", 409, headers, json={"status": "new"})
            call("GET", f"/reports/job/{video_id}", auth=headers)
            assert call("GET", pdf_path, auth=headers).data == original_pdf
            assert call("GET", "/subscription", auth=headers).json["plan"] == "free"
            with patch.dict(os.environ, {"GMAIL_OAUTH_CLIENT_ID": "fixture.apps.googleusercontent.com"}):
                metadata = call("GET", handoff, auth=headers).json
                assert metadata["count"] == 1 and metadata["report_count"] == 2
                report = call("GET", f"/reports/job/{video_id}/csv", auth=headers).data
                for _ in range(2):
                    data = call("GET", handoff + "?format=draft", auth=headers).json
                    message = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(data["raw"]))
                    assert not message["To"]
                    attachments = list(message.iter_attachments())
                    assert len(attachments) == 2 and attachments[1].get_payload(decode=True) == original_pdf
                    assert attachments[0].get_filename() == "screening_Video_Editor.csv"
                    assert attachments[0].get_payload(decode=True) == report
                    assert b"Pending Review" in report and b"Shortlisted for Interview" in report
                package = call("GET", handoff + "?format=zip", auth=headers)
                assert "no-store" in package.headers["Cache-Control"]
                with ZipFile(io.BytesIO(package.data)) as archive:
                    csv, pdf = archive.namelist()
                    assert archive.read(pdf) == original_pdf and b"Shortlisted" in archive.read(csv)
            assert call("PATCH", screening, auth=headers, json={"status": "open"}).json["screening_closed_at"] is None
            call("GET", handoff, 409, headers)
            usage_before = call("GET", "/subscription", auth=headers).json["usage"]["resumes_this_month"]
            call("DELETE", f"/applicants/{video_aid}", auth=headers)
            assert not server.db.query("SELECT 1 FROM applicant_resume_files WHERE applicant_id=%s", (video_aid,))
            assert call("GET", "/subscription", auth=headers).json["usage"]["resumes_this_month"] == usage_before
            assert call("PATCH", screening, auth=headers, json={"status": "closed", "confirm_pending": True}).json["screening_closed_at"] > closed_at
            call("POST", "/jobs", 201, headers, json=video)
            call("PATCH", screening, auth=headers, json={"status": "open"})
            call("POST", "/subscription", auth=headers, json={"plan": "pro"})
            export = call("GET", f"/reports/job/{job}/csv", auth=headers)
            assert b"Required Review Pending" in export.data and b"AI Recommendation" in export.data
            call("GET", "/dashboard", auth=headers)

            new_job = call("POST", "/jobs", 201, headers, json={
                "title": "Payroll Specialist", "required_skills": ["Payroll"], "min_education": "Any",
                "min_experience_years": 2, "skill_recency_years": 3,
            }).json["job"]
            assert new_job["skill_recency_years"] == 3
            new_job_id = new_job["id"]
            with patch("resume_parser.ocr_binary", return_value=None):
                held = upload(new_job_id, "v7/scanned.pdf")[0]
            assert held["ok"] and held["resume_partial"] and held["total_score"] is None
            listing = call("GET", f"/jobs/{new_job_id}/applicants", auth=headers).json["applicants"][0]
            assert listing["rank"] is None and listing["status"] == "new"
            if server.ocr_binary():
                call("POST", f"/applicants/{held['id']}/rescreen", auth=headers)
                recovered = call("GET", f"/jobs/{new_job_id}/applicants", auth=headers).json["applicants"][0]
                assert recovered["rank"] == 1 and not recovered["resume_partial"]
                assert recovered["matched_skills"] == ["Payroll"]
                assert recovered["interview_guidance"]["calculation"]["experience_years"] == 3
                assert recovered["interview_guidance"]["calculation"]["recency_years"] == 3
        finally:
            pool = getattr(sys.modules.get("db"), "_pool", None)
            if pool:
                pool.closeall()
            with admin.cursor() as cursor:
                cursor.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(namespace)))
            admin.commit()
    print("Flask + PostgreSQL screening regression tests passed.")


if __name__ == "__main__":
    run()
