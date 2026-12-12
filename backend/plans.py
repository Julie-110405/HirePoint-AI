"""Subscription plans for HirePoint AI.

Business model: recruiters / HR teams (companies) are the paying users.
Applicants never pay and never need an account.
Plans differ in volume (resumes per month, active jobs), automation (files per upload)
and depth of AI insight (Detailed model score breakdowns, CSV export).

Checkout is a DEMO: no real payment is collected (see POST /api/subscription in app.py).
"""

PLANS = {
    "free": {
        "key": "free",
        "name": "Free",
        "price_php": 0,
        "tagline": "Try HirePoint AI on a small hiring pipeline.",
        "resumes_per_month": 20,      # None = unlimited
        "max_jobs": 2,                # None = unlimited
        "files_per_upload": 5,
        "ai_insights": False,         # Detailed model score breakdown per applicant
        "csv_export": False,
    },
    "pro": {
        "key": "pro",
        "name": "Pro",
        "price_php": 499,
        "tagline": "For HR teams screening every week.",
        "resumes_per_month": 200,
        "max_jobs": 10,
        "files_per_upload": 20,
        "ai_insights": True,
        "csv_export": True,
    },
    "business": {
        "key": "business",
        "name": "Business",
        "price_php": 1499,
        "tagline": "High-volume hiring with no limits.",
        "resumes_per_month": None,
        "max_jobs": None,
        "files_per_upload": 20,
        "ai_insights": True,
        "csv_export": True,
    },
}

DEFAULT_PLAN = "free"


def get_plan(key):
    """Return the plan dict for a key (falls back to Free for unknown / missing values)."""
    return PLANS.get(key or DEFAULT_PLAN, PLANS[DEFAULT_PLAN])


def public_plans():
    return list(PLANS.values())


def describe_limit(value, unit):
    return "Unlimited " + unit if value is None else f"{value} {unit}"
