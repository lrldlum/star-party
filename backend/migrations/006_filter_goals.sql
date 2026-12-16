-- Per-rig filter goal hours for a party. JSON text, summed on the live dashboard.
-- Postgres. SQLite adds the same column from app.db._SQLITE_COLUMNS.

ALTER TABLE party_members ADD COLUMN IF NOT EXISTS filter_goals TEXT;
