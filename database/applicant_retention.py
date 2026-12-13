"""Preview or explicitly apply a recruiter-approved retention period."""
import argparse
import os
from pathlib import Path

import psycopg2
from dotenv import load_dotenv


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.days < 30:
        parser.error("Choose a retention period of at least 30 days.")
    load_dotenv(Path(__file__).resolve().parents[1] / "backend" / ".env")
    if not (url := os.getenv("DATABASE_URL")):
        parser.error("DATABASE_URL is required.")
    where = "WHERE created_at < NOW() - (%s * INTERVAL '1 day')"
    with psycopg2.connect(url) as connection:
        with connection.cursor() as cursor:
            if args.apply:
                cursor.execute("DELETE FROM applicants " + where, (args.days,))
                print(f"Deleted {cursor.rowcount} applicant record(s).")
            else:
                cursor.execute("SELECT COUNT(*) FROM applicants " + where, (args.days,))
                print(f"Preview: {cursor.fetchone()[0]} applicant record(s) qualify for deletion.")


if __name__ == "__main__":
    main()
