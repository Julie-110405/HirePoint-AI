"""Build a shortlist CSV and vetted attachments without sending an email."""
import base64
import csv
from email.message import EmailMessage
from email import policy
import io
from zipfile import ZipFile, ZIP_DEFLATED

from werkzeug.utils import secure_filename

# Leave room for MIME encoding and the CSV under Gmail's attachment size limit.
PDF_LIMIT = 18 * 1024 * 1024


def cell(value):
    value = "" if value is None else str(value)
    return "'" + value if value.lstrip()[:1] in ("=", "+", "-", "@") else value


def build_handoff(job, applicants, pdfs, output_format):
    title = " ".join(job["title"].split())
    subject = "Interview shortlist - " + title
    body = f"Hello,\n\nPlease find the interview shortlist and résumés for {title} attached.\n\nThank you."
    table = io.StringIO()
    writer = csv.writer(table)
    writer.writerow(["Rank", "Applicant", "Email", "Score", "Screening decision", "AI recommendation", "Reason", "Resume file"])
    attachments = []
    for applicant in applicants:
        applicant_id = applicant["id"]
        name = secure_filename(applicant["file_name"] or "resume.pdf") or "resume.pdf"
        filename = f"{applicant_id}_{name}"
        guidance = applicant.get("interview_guidance") or {}
        writer.writerow([cell(value) for value in (
            applicant["rank"], applicant["full_name"], applicant["email"], applicant["total_score"],
            "Shortlisted for Interview", guidance.get("label"), guidance.get("reason"), filename)])
        attachments.append((filename, pdfs[applicant_id]))
    csv_file = table.getvalue().encode("utf-8-sig")
    if output_format == "draft":
        message = EmailMessage(policy=policy.SMTP)
        message["Subject"] = subject
        message.set_content(body)
        message.add_attachment(csv_file, maintype="text", subtype="csv", filename="interview_shortlist.csv")
        for filename, data in attachments:
            message.add_attachment(data, maintype="application", subtype="pdf", filename=filename)
        return base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
    output = io.BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as bundle:
        bundle.writestr("interview_shortlist.csv", csv_file)
        for filename, data in attachments:
            bundle.writestr(filename, data)
    output.seek(0)
    return output
