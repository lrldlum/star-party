-- Co-host heartbeat, offline failover, and replica revision. Dec 2026.
-- Postgres. SQLite adds the same columns from app.db._SQLITE_COLUMNS.

ALTER TABLE parties ADD COLUMN IF NOT EXISTS host_heartbeat_at TIMESTAMP WITH TIME ZONE;
ALTER TABLE parties ADD COLUMN IF NOT EXISTS heartbeat_timeout_s INTEGER;
ALTER TABLE parties ADD COLUMN IF NOT EXISTS acting_host_user_id INTEGER;
ALTER TABLE parties ADD COLUMN IF NOT EXISTS failover_at TIMESTAMP WITH TIME ZONE;
ALTER TABLE parties ADD COLUMN IF NOT EXISTS failover_reason VARCHAR(16);
ALTER TABLE parties ADD COLUMN IF NOT EXISTS replica_revision INTEGER NOT NULL DEFAULT 0;
ALTER TABLE parties ADD COLUMN IF NOT EXISTS replica_updated_at TIMESTAMP WITH TIME ZONE;
ALTER TABLE party_members ADD COLUMN IF NOT EXISTS last_heartbeat_at TIMESTAMP WITH TIME ZONE;
