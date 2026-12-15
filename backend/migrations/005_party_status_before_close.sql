-- Status to restore when an inactivity-closed party is reopened.
-- Applied by app.db.init_db after 004_party_lifecycle.sql.
-- Postgres. SQLite adds the same column from app.db._SQLITE_COLUMNS.
-- Null on parties closed before this column existed.

ALTER TABLE parties ADD COLUMN IF NOT EXISTS status_before_close VARCHAR(16);
