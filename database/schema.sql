-- =====================================================================
-- HirePoint AI : Database Schema (PostgreSQL / Railway)
-- Paste this whole file into Railway > Postgres > Data > Query,
-- or run:  python database/init_db.py
-- Safe to run more than once.
-- =====================================================================

CREATE TABLE IF NOT EXISTS users (
    id            SERIAL PRIMARY KEY,
    full_name     VARCHAR(120) NOT NULL,
    email         VARCHAR(160) NOT NULL UNIQUE,
    password_hash TEXT         NOT NULL,
    company       VARCHAR(160),
    created_at    TIMESTAMP    NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS jobs (
    id                  SERIAL PRIMARY KEY,
    user_id             INTEGER      NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title               VARCHAR(160) NOT NULL,
    department          VARCHAR(120),
    location            VARCHAR(120),
    employment_type     VARCHAR(40)  DEFAULT 'Full-time',
    description         TEXT,
    required_skills     TEXT[]       NOT NULL DEFAULT '{}',
    min_education       VARCHAR(80)  DEFAULT 'Bachelor',
    min_experience_years NUMERIC(4,1) NOT NULL DEFAULT 0,
    weight_skills       INTEGER      NOT NULL DEFAULT 50,
    weight_education    INTEGER      NOT NULL DEFAULT 20,
    weight_experience   INTEGER      NOT NULL DEFAULT 30,
    status              VARCHAR(20)  NOT NULL DEFAULT 'open',   -- open | closed
    created_at          TIMESTAMP    NOT NULL DEFAULT NOW(),
    CONSTRAINT weights_sum_100 CHECK (weight_skills + weight_education + weight_experience = 100)
);

CREATE TABLE IF NOT EXISTS applicants (
    id               SERIAL PRIMARY KEY,
    job_id           INTEGER      NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    full_name        VARCHAR(160),
    email            VARCHAR(160),
    phone            VARCHAR(60),
    location         VARCHAR(160),
    file_name        VARCHAR(255),
    file_hash        VARCHAR(64),
    resume_text      TEXT,
    skills           TEXT[]       NOT NULL DEFAULT '{}',
    education        JSONB        NOT NULL DEFAULT '[]',   -- [{degree, field, school, year}]
    experience       JSONB        NOT NULL DEFAULT '[]',   -- [{title, company, start, end, years}]
    total_experience_years NUMERIC(4,1) NOT NULL DEFAULT 0,
    summary          TEXT,
    status           VARCHAR(20)  NOT NULL DEFAULT 'new',  -- new | shortlisted | interview | rejected | hired
    created_at       TIMESTAMP    NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_applicants_job   ON applicants(job_id);
CREATE INDEX IF NOT EXISTS idx_applicants_email ON applicants(LOWER(email));
CREATE INDEX IF NOT EXISTS idx_applicants_hash  ON applicants(file_hash);

CREATE TABLE IF NOT EXISTS screening_results (
    id                SERIAL PRIMARY KEY,
    applicant_id      INTEGER NOT NULL UNIQUE REFERENCES applicants(id) ON DELETE CASCADE,
    job_id            INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    skills_score      NUMERIC(5,2) NOT NULL DEFAULT 0,
    education_score   NUMERIC(5,2) NOT NULL DEFAULT 0,
    experience_score  NUMERIC(5,2) NOT NULL DEFAULT 0,
    total_score       NUMERIC(5,2) NOT NULL DEFAULT 0,
    matched_skills    TEXT[] NOT NULL DEFAULT '{}',
    missing_skills    TEXT[] NOT NULL DEFAULT '{}',
    strengths         TEXT[] NOT NULL DEFAULT '{}',
    concerns          TEXT[] NOT NULL DEFAULT '{}',
    recommendation    VARCHAR(30),         -- Strong Match | Good Match | Possible Match | Weak Match
    ai_summary        TEXT,
    created_at        TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_results_job   ON screening_results(job_id);
CREATE INDEX IF NOT EXISTS idx_results_score ON screening_results(total_score DESC);

CREATE TABLE IF NOT EXISTS anomalies (
    id            SERIAL PRIMARY KEY,
    applicant_id  INTEGER NOT NULL REFERENCES applicants(id) ON DELETE CASCADE,
    type          VARCHAR(40) NOT NULL,     -- missing_info | duplicate | inconsistency
    severity      VARCHAR(10) NOT NULL DEFAULT 'medium',  -- low | medium | high
    message       TEXT NOT NULL,
    created_at    TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_anomalies_applicant ON anomalies(applicant_id);

-- ---------------------------------------------------------------------
-- Subscriptions (companies pay; applicants never pay)
-- ---------------------------------------------------------------------
ALTER TABLE users ADD COLUMN IF NOT EXISTS plan            VARCHAR(20) NOT NULL DEFAULT 'free';  -- free | pro | business
ALTER TABLE users ADD COLUMN IF NOT EXISTS plan_started_at TIMESTAMP;

CREATE TABLE IF NOT EXISTS subscriptions (
    id          SERIAL PRIMARY KEY,
    user_id     INTEGER     NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    plan        VARCHAR(20) NOT NULL,
    amount_php  INTEGER     NOT NULL DEFAULT 0,
    status      VARCHAR(20) NOT NULL DEFAULT 'demo',   -- demo checkout: no real payment
    created_at  TIMESTAMP   NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_subscriptions_user ON subscriptions(user_id);
