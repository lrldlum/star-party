-- Mobile Host (2-Person): host_mode and a hard member cap.
-- Applied by app.db.init_db after 007_rig_filter_goals.sql.
-- Postgres. SQLite adds the same columns from app.db._SQLITE_COLUMNS.

ALTER TABLE parties ADD COLUMN IF NOT EXISTS host_mode VARCHAR(16) NOT NULL DEFAULT 'pc';
ALTER TABLE parties ADD COLUMN IF NOT EXISTS max_members INTEGER;
