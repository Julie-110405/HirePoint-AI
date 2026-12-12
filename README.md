# HirePoint AI — non-generative prototype
Existing Flask / PostgreSQL / HTML application, with local Random Forest classification, TF-IDF cosine similarity over skill terms, and deterministic dictionary/regex resume extraction and explanations. No external AI API. The final score blends 50% model estimate and 50% existing recruiter-weighted score. All plans use the model; paid demo plans show additional breakdown and retain existing export limits. No real payments.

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
See backend/datasets/README.md. Synthetic training labels are rubric-derived, not independent recruiter labels; public Philippine reference portals are not actual downloaded datasets. This is a classroom prototype pending professor approval, not a validated hiring system. Parser supports text PDFs and limited date/education patterns; scanned PDFs unsupported, and experience relevance, licenses and missing evidence require manual verification. No protected personal fields are intentionally used as model features. Recruiters must review original evidence; do not automatically reject applicants. Local logic tests and Python/JS syntax checks passed; live Railway, browser flows, and full Flask integration were not tested in the build environment (Flask dependency unavailable). spaCy was not included: deterministic extraction was chosen to avoid external model downloads. Existing authentication, jobs, reports and subscription routes were retained, not comprehensively verified.

## File changes
Modified: backend/ai_service.py, backend/scoring.py, backend/app.py, backend/plans.py, backend/requirements.txt, backend/.env.example, frontend/js/app.js, tests/test_logic.py, README.md.
Added: backend/ml_service.py, backend/datasets/occupations.csv, backend/datasets/labeled_matches.csv, backend/datasets/README.md, backend/models/match_model.joblib, backend/models/evaluation.json, training/train_model.py, database/railway_update.sql.
Excluded from delivery: private backend/.env, Git metadata and Python caches. Other source files retained.
