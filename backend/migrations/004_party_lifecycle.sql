-- Close reason, last host action, and which open party the ASIAIR feeds.
-- Applied by app.db.init_db after 003_target_match_radius.sql.
-- Postgres. SQLite adds the same columns from app.db._SQLITE_COLUMNS.
-- Times in these columns are UTC.

ALTER TABLE parties ADD COLUMN IF NOT EXISTS close_reason VARCHAR(16);
ALTER TABLE parties ADD COLUMN IF NOT EXISTS activity_at TIMESTAMP WITH TIME ZONE;
ALTER TABLE parties ADD COLUMN IF NOT EXISTS ingest_selected BOOLEAN NOT NULL DEFAULT FALSE;
