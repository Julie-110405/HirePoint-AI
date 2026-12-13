"""Read text and hyperlink targets from PDFs without fetching any URLs."""
import re
from io import BytesIO

from pypdf import PdfReader
from qualifications import safe_url

MAX_PAGES = 15
MAX_TEXT = 20000


def read_resume(data):
    if not data.startswith(b"%PDF"):
        raise ValueError("File is not a valid PDF.")
    pages, urls = [], []
    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("PDF is password protected.")
        count = len(reader.pages)
        readable_pages = 0
        for page in reader.pages[:MAX_PAGES]:
            page_text = page.extract_text() or ""
            readable_pages += bool(page_text.strip())
            pages.append(page_text)
            for annotation in (page.get("/Annots") or []):
                link = annotation.get_object()
                action = link.get("/A")
                if action:
                    action = action.get_object()
                    if action.get("/S") == "/URI":
                        urls.append(safe_url(action.get("/URI")))
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Could not read this PDF file.") from exc

    text = re.sub(r"[ \t]+", " ", "\n".join(pages))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) < 40:
        raise ValueError("No readable text found. Scanned/image-only PDFs are not supported.")
    text_urls = [safe_url(url.rstrip(".,);")) for url in re.findall(r"https?://[^\s<>]+", text[:MAX_TEXT], re.I)]
    partial = count > MAX_PAGES or len(text) > MAX_TEXT or readable_pages < len(pages)
    return text[:MAX_TEXT], list(dict.fromkeys(url for url in urls + text_urls if url))[:20], partial


def extract_pdf_text(data):
    return read_resume(data)[0]
