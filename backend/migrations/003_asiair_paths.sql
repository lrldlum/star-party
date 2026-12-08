-- ASIAIR storage and folder per frame type (app/asiair_paths.py). One JSON value per account.
-- Applied by app.db.init_db (_patch_schema) after 002. Safe to re-run. SQLite: app.db._SQLITE_COLUMNS.

ALTER TABLE users ADD COLUMN IF NOT EXISTS asiair_paths TEXT;
