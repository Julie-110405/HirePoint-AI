# HirePoint AI — non-generative prototype
Existing Flask / PostgreSQL / HTML application, with local Random Forest classification, TF-IDF cosine similarity over skill terms, and deterministic dictionary/regex resume extraction and explanations. No external AI API. The final score blends 50% model estimate and 50% existing recruiter-weighted score. All plans include detailed score breakdowns, CSV export, and the Gmail interviewer handoff. Checkout is a demo.

## Finalizing update

| Plan | PDFs per upload selection | Résumés screened per month |
|---|---:|---:|
| Free | 5 | 50 |
| Pro | 20 | 5,000 |
| Business | 50 | Unlimited |

Job postings are unlimited. Usage counts successful new screenings across the recruiter's jobs. The browser sends smaller requests when necessary and shows screening progress. All successfully screened applicants are saved to the same job.

The three displayed match bands are Strong Match (80–100), Possible Match (50 to below 80), and Weak Match (below 50). The earlier Good Match range displays as Possible Match. The Dashboard chart displays the three current screening decisions. Historical decisions are preserved in applicant records.

**Updating an existing V6 deployment requires no SQL migration.** Deploy the backend and frontend from this package with your existing configuration. The setup scripts below are for initializing a database or installing an older migration when needed. The trained Random Forest, dataset provenance, and Gmail integration remain in the package.

## Windows VS Code setup
Open the extracted `hirepoint-ai` folder. Install Python 3.11–3.13. In PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
Copy-Item backend/.env.example backend/.env
```
Edit backend/.env: set DATABASE_URL to your Railway PostgreSQL DATABASE_PUBLIC_URL (not the private network URL), set SECRET_KEY to a long random secret, and configure CORS_ORIGINS. Never commit this file. If you already have a working .env, reuse its database URL and secret, removing old AI API settings. Back up Railway before running schema changes.

```powershell
.\.venv\Scripts\python.exe database/init_db.py
.\.venv\Scripts\python.exe tests/test_logic.py
.\.venv\Scripts\python.exe backend/app.py
```
Open http://localhost:5000 and http://localhost:5000/api/health (database and model_ready should be true). The included model is already trained. Optional reproducible synthetic retraining: `.\.venv\Scripts\python.exe training/train_model.py` (restart app afterwards). If using macOS/Linux, use `python3 -m venv .venv` and `.venv/bin/python` instead.

## Railway
`database/railway_update.sql` is the existing idempotent schema including subscription columns; no new columns are needed for the model. Run it using a PostgreSQL SQL client connected to Railway, or use init_db.py above (same schema). It does not intentionally delete records. Keep the backend directory as the deployment root, including datasets and models; install requirements and start `gunicorn app:app`. Set DATABASE_URL and SECRET_KEY in Railway variables. Existing frontend config points to the original production backend; verify/update that URL before deploying frontend separately. For old applicant scores, open each job and click Recalculate scores; old stored resume extraction and summaries may still reflect the previous implementation until reviewed/replaced. New uploads use only local extraction. Do not use real applicant records for testing without permission.

## Limitations and validation
See backend/datasets/README.md. Synthetic training labels are rubric-derived, not independent recruiter labels; public Philippine reference portals are not actual downloaded datasets. This is a classroom prototype pending professor approval, not a validated hiring system. Parser supports text PDFs and limited date/education patterns; scanned PDFs unsupported, and experience relevance, licenses and missing evidence require manual verification. No protected personal fields are intentionally used as model features. Recruiters must review original evidence; do not automatically reject applicants. Release checks used local Flask and a test PostgreSQL database. The Gmail handoff tests verified the CSV and original PDFs in the draft and the ZIP. The original résumé viewer uses the self-hosted Mozilla PDF.js 6.5.438 distribution; its license notices are under `frontend/vendor/pdfjs`. Google account consent and delivery depend on the deployed app’s Google configuration.
