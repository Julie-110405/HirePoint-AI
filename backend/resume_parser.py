"""Read résumé text and PDF link annotations locally."""
import csv
from contextlib import closing
from threading import Lock
import io
import os
import re
import shutil
import subprocess
import time

from pypdf import PdfReader
import pypdfium2 as pdfium

from qualifications import safe_url

MAX_PAGES = 15
MAX_TEXT = 20000
OCR_SECONDS = 8
OCR_BUDGET = 60
MIN_PAGE_TEXT = 40
PDF_LOCK = Lock()


def ocr_binary():
    configured = os.getenv("TESSERACT_CMD")
    if configured:
        return shutil.which(configured)
    local = os.path.join(os.getenv("ProgramFiles", r"C:\Program Files"), "Tesseract-OCR", "tesseract.exe")
    return shutil.which("tesseract") or (local if os.path.isfile(local) else None)


def _read_ocr(page, executable, timeout):
    """Use Tesseract's layout and word confidence, keeping its reading order."""
    width, height = page.get_size()
    if min(width, height) <= 0:
        return "", False
    with closing(page.render(scale=min(3, 2800 / max(width, height)))) as bitmap:
        with bitmap.to_pil() as image, io.BytesIO() as output:
            image.save(output, format="PNG")
            png = output.getvalue()
    result = subprocess.run([executable, "stdin", "stdout", "-l", "eng", "tsv"],
                            input=png, capture_output=True, timeout=timeout, check=True)
    lines, confidences = {}, []
    for row in csv.DictReader(io.StringIO(result.stdout.decode("utf-8", errors="replace")), delimiter="\t"):
        word = (row.get("text") or "").strip()
        if row["level"] != "5" or not word:
            continue
        key = (row["block_num"], row["par_num"], row["line_num"])
        lines.setdefault(key, []).append(word)
        confidences.append(float(row["conf"]))
    text = "\n".join(" ".join(words) for words in lines.values())
    clear = (len(text.strip()) >= MIN_PAGE_TEXT and confidences
             and sum(confidences) / len(confidences) >= 70
             and sum(confidence < 50 for confidence in confidences) / len(confidences) <= .2)
    return text, bool(clear)


def _text_columns(textpage):
    """Use PDF coordinates to separate columns when many rows share a wide gutter."""
    rows = []
    rects = textpage.count_rects()
    if rects > 3500:
        return textpage.get_text_range().replace("\r\n", "\n")
    for index in range(rects):
        left, bottom, right, top = textpage.get_rect(index)
        text = textpage.get_text_bounded(left-.5, bottom-.5, right+.5, top+.5).strip()
        if text:
            rows.append((left, bottom, right, top, text))
    if not rows:
        return ""
    # The right column commonly starts at a similar x on multiple lines.
    candidates = sorted({round(item[0] / 8) * 8 for item in rows})
    gutter = None
    strength = 0
    for x in candidates:
        right = [r for r in rows if abs(r[0] - x) <= 10]
        left = [r for r in rows if r[2] < x - 14]
        if min(len(right), len(left)) < 3:
            continue
        left_top, left_bottom = max(r[3] for r in left), min(r[1] for r in left)
        right_top, right_bottom = max(r[3] for r in right), min(r[1] for r in right)
        overlap = min(left_top, right_top) - max(left_bottom, right_bottom)
        if overlap < 24:
            continue
        overlap_rows = sum(left_bottom <= a[3] <= left_top + 12 for a in right)
        if overlap_rows >= 3 and overlap_rows > strength:
            gutter, strength = x, overlap_rows
    if gutter is None:
        return textpage.get_text_range().replace("\r\n", "\n")
    left = [r for r in rows if r[0] < gutter - 10]
    right = [r for r in rows if r[0] >= gutter - 10]
    return "\n".join(r[4] for column in (left, right) for r in sorted(column, key=lambda r: (-r[3], r[0])))


def read_resume(data, ocr_deadline=None):
    if not data.startswith(b"%PDF"):
        raise ValueError("File is not a valid PDF.")
    pages, urls = [], []
    deadline = ocr_deadline if ocr_deadline is not None else time.monotonic() + OCR_BUDGET
    executable = ocr_binary()
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("PDF is password protected.")
        count = len(reader.pages)
        partial = count > MAX_PAGES
        with PDF_LOCK, pdfium.PdfDocument(data, password="") as document:
            for index in range(min(count, MAX_PAGES)):
                with closing(document[index]) as page, closing(page.get_textpage()) as textpage:
                    text = _text_columns(textpage)
                    if len(text.strip()) < MIN_PAGE_TEXT:
                        remaining = deadline - time.monotonic()
                        recovered, clear = "", False
                        if executable and remaining > .25:
                            try:
                                recovered, clear = _read_ocr(page, executable, min(OCR_SECONDS, remaining))
                            except (subprocess.SubprocessError, OSError, ValueError):
                                pass
                        if len(recovered) > len(text):
                            text = recovered
                        partial |= not clear
                    pages.append(text)
                for annotation in (reader.pages[index].get("/Annots") or []):
                    link = annotation.get_object()
                    action = link.get("/A")
                    if action and action.get_object().get("/S") == "/URI":
                        urls.append(safe_url(action.get_object().get("/URI")))
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Could not read this PDF file.") from exc
    text = re.sub(r"[ \t]+", " ", "\n".join(pages))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    text_urls = [safe_url(url.rstrip(".,);")) for url in re.findall(r"https?://[^\s<>]+", text[:MAX_TEXT], re.I)]
    partial |= len(text) > MAX_TEXT or len(text) < MIN_PAGE_TEXT
    return text[:MAX_TEXT], list(dict.fromkeys(url for url in urls + text_urls if url))[:20], partial


def extract_pdf_text(data):
    return read_resume(data)[0]
