"""Extract plain text from an uploaded PDF resume."""
import re
from io import BytesIO

from pypdf import PdfReader


def extract_pdf_text(data: bytes) -> str:
    if not data.startswith(b"%PDF"):
        raise ValueError("File is not a valid PDF.")
    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception:
                raise ValueError("PDF is password protected.")
        pages = [(p.extract_text() or "") for p in reader.pages[:15]]
    except ValueError:
        raise
    except Exception:
        raise ValueError("Could not read this PDF file.")

    text = "\n".join(pages)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) < 40:
        raise ValueError("No readable text found. Scanned/image-only PDFs are not supported.")
    return text[:20000]
