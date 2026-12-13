"""Build a shortlist CSV and vetted attachments without sending an email."""
import base64
from email.message import EmailMessage
from email import policy
import io
from zipfile import ZipFile, ZIP_DEFLATED

from werkzeug.utils import secure_filename

# Leave room for MIME encoding and the CSV under Gmail's attachment size limit.
PDF_LIMIT = 18 * 1024 * 1024


def build_handoff(job, pdfs, applicants, csv_name, csv_file, output_format):
    title = " ".join(job["title"].split())
    subject = "Interview shortlist - " + title
    body = (f"Hello,\n\nPlease find the overall screening report for {title} and résumés for the "
            "shortlisted applicants attached.\n\nThank you.")
    attachments = []
    for applicant in applicants:
        applicant_id = applicant["id"]
        name = secure_filename(applicant["file_name"] or "resume.pdf") or "resume.pdf"
        attachments.append((f"{applicant_id}_{name}", pdfs[applicant_id]))
    if output_format == "draft":
        message = EmailMessage(policy=policy.SMTP)
        message["Subject"] = subject
        message.set_content(body)
        message.add_attachment(csv_file, maintype="text", subtype="csv", filename=csv_name)
        for filename, data in attachments:
            message.add_attachment(data, maintype="application", subtype="pdf", filename=filename)
        return base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
    output = io.BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as bundle:
        bundle.writestr(csv_name, csv_file)
        for filename, data in attachments:
            bundle.writestr(filename, data)
    output.seek(0)
    return output
