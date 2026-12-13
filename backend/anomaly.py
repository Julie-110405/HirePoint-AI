"""Rule-Based Anomaly Detection: missing info, duplicates, inconsistencies."""
import re
from datetime import date

import scoring


def _flag(type_, severity, message):
    return {"type": type_, "severity": severity, "message": message}


def _digits(s):
    return re.sub(r"\D", "", s or "")


def _norm_name(s):
    return re.sub(r"[^a-z]", "", (s or "").lower())


# --------------------------------------------------------------- missing
def check_missing(a, job):
    f = []
    if not a.get("full_name"):
        f.append(_flag("missing_info", "high", "Applicant name could not be found."))
    if not a.get("email"):
        f.append(_flag("missing_info", "medium", "No email address found."))
    elif not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", a["email"]):
        f.append(_flag("inconsistency", "medium", f"Email address looks invalid: {a['email']}"))
    if not a.get("phone"):
        f.append(_flag("missing_info", "low", "No phone number found."))
    elif len(_digits(a["phone"])) < 7:
        f.append(_flag("inconsistency", "low", f"Phone number looks incomplete: {a['phone']}"))
    if not (a.get("skills") or a.get("matched_skills")):
        f.append(_flag("missing_info", "high", "No skills could be confirmed from the available evidence."))
    if not a.get("education"):
        f.append(_flag("missing_info", "medium", "No education details found."))
    exp = a.get("experience") or []
    if not exp:
        sev = "medium" if float(job.get("min_experience_years") or 0) > 0 else "low"
        f.append(_flag("missing_info", sev, "Work experience could not be extracted."))
    else:
        undated = [e for e in exp if not (scoring.parse_date(e.get("start")) and scoring.parse_date(e.get("end"), True))]
        if undated:
            f.append(_flag("missing_info", "low", f"{len(undated)} work entr{'y' if len(undated)==1 else 'ies'} missing readable dates."))
        if any(not e.get("company") for e in exp):
            f.append(_flag("missing_info", "low", "Company names could not be extracted for some work entries."))
    return f


# -------------------------------------------------------- inconsistencies
def check_inconsistencies(a, stated_years=None):
    f = []
    today = date.today()
    exp = a.get("experience") or []

    for e in exp:
        s = scoring.parse_date(e.get("start"))
        en = scoring.parse_date(e.get("end"), end=True)
        label = e.get("title") or e.get("company") or "a job"
        if s and en and en < s:
            f.append(_flag("inconsistency", "high", f"End date is before start date for \"{label}\"."))
        if s and s > today:
            f.append(_flag("inconsistency", "medium", f"Start date for \"{label}\" is in the future."))

    # overlapping jobs (12+ months overlap)
    iv = sorted(i for i in scoring.experience_intervals(exp) if i[1] >= i[0])
    for i in range(len(iv)):
        for j in range(i + 1, len(iv)):
            overlap = scoring._months(iv[j][0], min(iv[i][1], iv[j][1]))
            if overlap >= 12:
                f.append(_flag("inconsistency", "medium",
                               f"Two jobs overlap by about {overlap} months ({iv[j][0].year}). Possible parallel work or a date error."))
                break

    # stated vs computed years
    computed = scoring.compute_experience_years(exp)
    if computed is not None and stated_years not in (None, 0):
        if abs(float(stated_years) - computed) > 2:
            f.append(_flag("inconsistency", "medium",
                           f"Resume claims about {float(stated_years):g} years of experience but listed jobs add up to {computed:g}."))

    # experience vs graduation year
    years = [int(e["year"]) for e in (a.get("education") or [])
             if str(e.get("year", "")).isdigit() and 1950 <= int(e["year"]) <= today.year + 10]
    if years:
        if max(years) > today.year + 1:
            f.append(_flag("inconsistency", "medium", f"Education year {max(years)} is in the future."))
        if computed and computed > (today.year - min(years)) + 4:
            f.append(_flag("inconsistency", "medium",
                           f"Experience ({computed:g} yrs) is much longer than time since earliest education year ({min(years)})."))
    return f


# -------------------------------------------------------------- duplicates
def check_duplicates(a, others):
    """others = rows of other applicants for the same job (id, full_name, email, phone, file_hash)."""
    f, seen = [], set()

    def add(sev, msg, oid):
        if (msg, oid) not in seen:
            seen.add((msg, oid))
            f.append(_flag("duplicate", sev, msg))

    for o in others:
        who = f"#{o['id']} ({o.get('full_name') or 'unnamed'})"
        if a.get("file_hash") and a["file_hash"] == o.get("file_hash"):
            add("high", f"Identical resume file already uploaded for applicant {who}.", o["id"])
        if a.get("email") and o.get("email") and a["email"].lower() == o["email"].lower():
            add("high", f"Same email address as applicant {who}.", o["id"])
        if len(_digits(a.get("phone"))) >= 7 and _digits(a.get("phone"))[-9:] == _digits(o.get("phone"))[-9:]:
            add("medium", f"Same phone number as applicant {who}.", o["id"])
        if _norm_name(a.get("full_name")) and _norm_name(a.get("full_name")) == _norm_name(o.get("full_name")):
            add("medium", f"Same name as applicant {who}. Possible duplicate record.", o["id"])
    return f


def detect(a, job, others, stated_years=None):
    return check_missing(a, job) + check_inconsistencies(a, stated_years) + check_duplicates(a, others)
