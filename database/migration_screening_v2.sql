-- Apply to the existing HirePoint database before deploying the updated backend.
-- Existing records remain intact. Historic scores need recalculation in the UI.
BEGIN;

ALTER TABLE jobs
    ADD COLUMN IF NOT EXISTS accepted_fields TEXT[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS field_required BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS relevant_terms TEXT[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS experience_required BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS credential_name TEXT,
    ADD COLUMN IF NOT EXISTS credential_required BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS portfolio_mode VARCHAR(12) NOT NULL DEFAULT 'off',
    ADD COLUMN IF NOT EXISTS model_weight INTEGER NOT NULL DEFAULT 50;

ALTER TABLE applicants
    ADD COLUMN IF NOT EXISTS extracted_evidence JSONB,
    ADD COLUMN IF NOT EXISTS review JSONB NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS resume_links TEXT[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS portfolio_url TEXT,
    ADD COLUMN IF NOT EXISTS resume_partial BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE screening_results
    ADD COLUMN IF NOT EXISTS baseline_score NUMERIC(5,2),
    ADD COLUMN IF NOT EXISTS model_score NUMERIC(5,2),
    ADD COLUMN IF NOT EXISTS evidence JSONB NOT NULL DEFAULT '[]',
    ADD COLUMN IF NOT EXISTS qualification_checks JSONB NOT NULL DEFAULT '[]',
    ADD COLUMN IF NOT EXISTS review_pending BOOLEAN NOT NULL DEFAULT FALSE;

CREATE TABLE IF NOT EXISTS screening_usage (
    applicant_id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    screened_at TIMESTAMP NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_screening_usage_user_date ON screening_usage(user_id, screened_at);

INSERT INTO screening_usage(applicant_id, user_id, screened_at)
SELECT a.id, j.user_id, a.created_at
FROM applicants a
JOIN jobs j ON j.id=a.job_id
JOIN screening_results r ON r.applicant_id=a.id
WHERE r.baseline_score IS NULL
ON CONFLICT (applicant_id) DO NOTHING;

-- Early-screening upgrade. Preserve past decisions for display and review.
ALTER TABLE applicants
    ADD COLUMN IF NOT EXISTS legacy_screening_status VARCHAR(20);
ALTER TABLE screening_results
    ADD COLUMN IF NOT EXISTS interview_guidance JSONB;

UPDATE applicants
SET legacy_screening_status = status
WHERE status IN ('interview', 'hired') AND legacy_screening_status IS NULL;

-- Store original PDFs separately from the applicant API and preserve confirmed decisions.
ALTER TABLE applicants ADD COLUMN IF NOT EXISTS decision_reviewed_at TIMESTAMPTZ;
UPDATE applicants SET decision_reviewed_at = NOW()
WHERE status <> 'new' AND decision_reviewed_at IS NULL;

CREATE TABLE IF NOT EXISTS applicant_resume_files (
    applicant_id INTEGER PRIMARY KEY REFERENCES applicants(id) ON DELETE CASCADE,
    pdf BYTEA NOT NULL CHECK (octet_length(pdf) BETWEEN 1 AND 10485760)
);

-- V5 uses Hybrid ranking for every job. Refresh legacy scores after updating.
UPDATE jobs SET model_weight = 50 WHERE model_weight IS DISTINCT FROM 50;

-- Keep the real close time. Jobs closed before V6 retain an unknown date.
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS screening_closed_at TIMESTAMPTZ;

CREATE OR REPLACE FUNCTION hirepoint_record_screening_closure()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status <> 'closed' THEN
        NEW.screening_closed_at := NULL;
    ELSIF TG_OP = 'INSERT' THEN
        NEW.screening_closed_at := CURRENT_TIMESTAMP;
    ELSIF OLD.status IS DISTINCT FROM NEW.status THEN
        NEW.screening_closed_at := CURRENT_TIMESTAMP;
    ELSE
        NEW.screening_closed_at := OLD.screening_closed_at;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS hirepoint_screening_closure ON jobs;
CREATE TRIGGER hirepoint_screening_closure
BEFORE INSERT OR UPDATE OF status ON jobs
FOR EACH ROW EXECUTE FUNCTION hirepoint_record_screening_closure();

COMMIT;
