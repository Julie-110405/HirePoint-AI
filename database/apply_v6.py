"""Apply and verify the bundled screening migration on the configured database."""
from contextlib import closing
from pathlib import Path

import psycopg2
from dotenv import dotenv_values
from psycopg2.extensions import parse_dsn

ROOT = Path(__file__).resolve().parents[1]


def main():
    url = dotenv_values(ROOT / "backend" / ".env").get("DATABASE_URL")
    if not url or "${{" in url or ".railway.internal" in url:
        raise SystemExit("Set DATABASE_URL in backend/.env to the Railway hirepoint-db DATABASE_PUBLIC_URL.")
    migration = (ROOT / "database" / "migration_screening_v2.sql").read_text(encoding="utf-8-sig")
    if "hirepoint_record_screening_closure" not in migration:
        raise SystemExit("The bundled V6 migration is missing. Copy the V6 database folder first.")
    try:
        target = parse_dsn(url)
        with closing(psycopg2.connect(url, connect_timeout=10)) as connection:
            connection.autocommit = True
            with connection.cursor() as cursor:
                cursor.execute("SELECT current_database(), to_regclass('applicants')")
                database, applicants = cursor.fetchone()
                if applicants is None:
                    raise SystemExit("The target database has no applicants table. Check the connection for hirepoint-db.")
                print(f"Connected to {database} on {target.get('host', 'local socket')}.")
                cursor.execute(migration)
                cursor.execute("SELECT legacy_screening_status FROM applicants LIMIT 0")
                cursor.execute("SELECT interview_guidance FROM screening_results LIMIT 0")
                cursor.execute("SELECT applicant_id FROM applicant_resume_files LIMIT 0")
                cursor.execute("SELECT screening_closed_at FROM jobs LIMIT 0")
                cursor.execute("SELECT COUNT(*) FROM jobs WHERE model_weight IS DISTINCT FROM 50")
                if cursor.fetchone()[0]:
                    raise SystemExit("V6 verification failed. Some jobs still have a different ranking method.")
    except psycopg2.Error as error:
        raise SystemExit("V6 migration failed. " + (error.diag.message_primary or str(error)).strip()) from None
    print("SUCCESS: HirePoint V6 migration applied and verified.")


if __name__ == "__main__":
    main()
