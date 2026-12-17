BEGIN;

ALTER TABLE jobs
    ADD COLUMN IF NOT EXISTS skill_recency_years SMALLINT NOT NULL DEFAULT 0
        CHECK (skill_recency_years BETWEEN 0 AND 10);

COMMIT;
