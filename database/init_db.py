"""Creates all HirePoint AI tables in your Railway PostgreSQL database.

Usage (from the project root):
    python database/init_db.py
Requires DATABASE_URL in backend/.env
"""
import os
import sys
from pathlib import Path

import psycopg2
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / "backend" / ".env")

url = os.getenv("DATABASE_URL")
if not url:
    sys.exit("DATABASE_URL is missing. Put it in backend/.env first.")

sql = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")

with psycopg2.connect(url) as conn:
    with conn.cursor() as cur:
        cur.execute(sql)
print("Database tables created successfully.")
