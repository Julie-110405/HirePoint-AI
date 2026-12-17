"""Extract dated duties and apply a curated, non-generative occupational task map."""
import json
import re
from pathlib import Path

from qualifications import NEGATED, evidence_for

with (Path(__file__).parent / "datasets" / "work_evidence.json").open(encoding="utf-8") as source:
    DATA = json.load(source)

DATE = (r"(?:(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
        r"Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s+(?:19|20)\d{2}"
        r"|(?:19|20)\d{2}(?:[-/]\d{1,2})?|\d{1,2}/(?:19|20)\d{2})")
DATE_RANGE = re.compile(rf"(?<!\d)({DATE})\s*(?:\bto\b|[-–—])\s*({DATE}|present|current|ongoing)(?!\d)", re.I)
SINGLE_DATE = re.compile(rf"^\s*({DATE})\s*$", re.I)
HEADINGS = {
    "work": r"(?:(?:work|professional|employment|relevant|career|internship) )?experience|employment history|work history|professional projects|client projects|freelance projects",
    "project": r"(?:(?:personal|academic|school|selected|technical|university) )?projects?|academic work|portfolio projects",
    "other": r"education(?:al background)?|academic background|(?:technical |core |professional |key )?skills|qualifications|"
             r"certifications?|references?|training|awards|interests|languages|summary|contact|profile",
}
HYPOTHETICAL = re.compile(r"\b(?:not responsible for|did not|didn.t|never|observed|plan(?:ning)? to|"
                          r"hope to|would like to|shadowed|assisted with learning)\b", re.I)
SENIOR = re.compile(r"\b(?:senior|sr\.?|lead|principal|staff engineer)\b", re.I)
TASKS = [
    (set(row["names"]), re.compile(rf"\b(?:{row['verb']})\w*\b[^;.!?]{{0,65}}?\b(?:{row['task']})\b", re.I),
     DATA["sources"][row["source"]])
    for row in DATA["skills"]
]
ROLES = [(row, re.compile(rf"\b(?:{row['pattern']})\b", re.I)) for row in DATA["roles"]]


def experience_sections(text):
    """Return work and project entries, associating bullets with the closest dated heading."""
    section = None
    entries = {"work": [], "project": []}
    current = None
    previous = ""
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        heading = next((key for key, pattern in HEADINGS.items()
                        if re.fullmatch(pattern, line.rstrip(":").strip(), re.I)), None)
        if heading:
            section, previous, current = heading, "", None
            continue
        if section not in entries:
            continue
        period = DATE_RANGE.search(line)
        single = SINGLE_DATE.fullmatch(line) if section == "project" else None
        if period or single:
            end = period[2] if period else single[1]
            mark = period or single
            header = line[:mark.start()].strip(" ,–—-|") or previous or "Unspecified"
            if current and previous and current["duties"] and current["duties"][-1] == header:
                current["duties"].pop()
            title, _, company = header.partition(" | ")
            current = {"title": title[:160], "company": company[:160] or None,
                       "start": mark[1], "end": end, "duties": []}
            suffix = line[mark.end():].strip(" ,–—-|")
            if suffix and not current["company"]:
                current["company"] = suffix[:160]
            entries[section].append(current)
        elif current is None and section == "project":
            current = {"title": "Project", "company": None, "start": None, "end": None, "duties": [line[:320]]}
            entries[section].append(current)
        elif current is not None and len(current["duties"]) < 30:
            current["duties"].append(line[:320])
        elif current is None and section == "work" and re.match(r"^[•*–-]\s+", line):
            current = {"title": previous or "Unspecified", "company": None, "start": None, "end": None,
                       "duties": [line[:320]]}
            entries[section].append(current)
        previous = line
    return entries["work"][:20], entries["project"][:20]


def role_family(title):
    title = title or ""
    return next((row for row, pattern in ROLES if pattern.search(title)), None)


def task_match(skill, line):
    for names, pattern, source in TASKS:
        if skill in names:
            match = pattern.search(line)
            if match and not (NEGATED.search(line[:match.start()]) or HYPOTHETICAL.search(line[:match.start()])):
                return source
    return ""


def entry_evidence(entry, skill, terms):
    for line in entry.get("duties", []):
        proof = evidence_for(terms, line)[0]
        if proof:
            return proof, ""
        source = task_match(skill, line)
        if source:
            return line, source
    return "", ""


def inferred_skills(work, projects):
    found = {}
    for entry in [*work, *projects]:
        for line in entry.get("duties", []):
            for row in DATA["skills"]:
                name = row["names"][0]
                if name in found:
                    continue
                source = task_match(name, line)
                if source:
                    found[name] = {"label": name, "evidence": line, "source": source}
    return list(found.values())
