-- HirePoint V6: record when job screening was ended.
-- Safe to run more than once. Existing records are not changed.
BEGIN;

ALTER TABLE jobs ADD COLUMN IF NOT EXISTS screening_closed_at TIMESTAMPTZ;

COMMIT;
