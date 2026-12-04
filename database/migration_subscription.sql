-- Optional: the backend runs this automatically on start-up. Paste into Railway > hirepoint-db > Data > Query if you prefer.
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
