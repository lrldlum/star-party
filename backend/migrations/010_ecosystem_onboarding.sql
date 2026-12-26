-- Imaging ecosystem chosen during mandatory rig onboarding.
-- Postgres. SQLite adds the same column from app.db._SQLITE_COLUMNS.

ALTER TABLE users ADD COLUMN IF NOT EXISTS ecosystem_id VARCHAR(32);
