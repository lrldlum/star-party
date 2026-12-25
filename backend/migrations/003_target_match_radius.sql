-- Wrong-target radius for a party (half the host rig's field diagonal, plus a margin).
-- Applied by app.db.init_db after 002_phase2_party_access.sql.
-- Postgres. SQLite adds the same nullable column from app.db._SQLITE_COLUMNS.
-- Number 003 is this change. The equipment snapshot script that also used 003
-- is not in this build, so the sequence stays 002 then 003.

ALTER TABLE parties ADD COLUMN IF NOT EXISTS target_match_radius_deg DOUBLE PRECISION;
