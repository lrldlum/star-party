-- Phase 2 party access, scored votes, and framing lock.
-- Applied by app.db.init_db (_patch_schema). Safe to re-run: IF NOT EXISTS throughout.
-- Postgres. SQLite uses the same columns with its own types in app.db._SQLITE_COLUMNS.

ALTER TABLE parties ADD COLUMN IF NOT EXISTS visibility VARCHAR(16) NOT NULL DEFAULT 'public';
ALTER TABLE parties ADD COLUMN IF NOT EXISTS session_starts_at TIMESTAMP WITH TIME ZONE;
ALTER TABLE parties ADD COLUMN IF NOT EXISTS session_ends_at TIMESTAMP WITH TIME ZONE;
ALTER TABLE parties ADD COLUMN IF NOT EXISTS max_rigs INTEGER NOT NULL DEFAULT 12;
ALTER TABLE parties ADD COLUMN IF NOT EXISTS join_approval BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE parties ADD COLUMN IF NOT EXISTS voting_policy TEXT;
ALTER TABLE parties ADD COLUMN IF NOT EXISTS acquisition_policy TEXT;
ALTER TABLE parties ADD COLUMN IF NOT EXISTS export_policy TEXT;
ALTER TABLE parties ADD COLUMN IF NOT EXISTS tie_break VARCHAR(24) NOT NULL DEFAULT 'votes';
ALTER TABLE parties ADD COLUMN IF NOT EXISTS remote_control BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE parties ADD COLUMN IF NOT EXISTS max_spectators INTEGER NOT NULL DEFAULT 25;
ALTER TABLE parties ADD COLUMN IF NOT EXISTS waitlist_enabled BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE parties ADD COLUMN IF NOT EXISTS cohost_can_approve BOOLEAN NOT NULL DEFAULT TRUE;

ALTER TABLE party_members ADD COLUMN IF NOT EXISTS role VARCHAR(16) NOT NULL DEFAULT 'contributor';
ALTER TABLE party_members ADD COLUMN IF NOT EXISTS terms_accepted_at TIMESTAMP WITH TIME ZONE;
ALTER TABLE party_members ADD COLUMN IF NOT EXISTS join_status VARCHAR(16) NOT NULL DEFAULT 'active';

CREATE TABLE IF NOT EXISTS vote_vetoes (
    id SERIAL PRIMARY KEY,
    party_id INTEGER NOT NULL REFERENCES parties(id),
    user_id INTEGER NOT NULL REFERENCES users(id),
    nomination_id INTEGER NOT NULL REFERENCES nominations(id),
    reason VARCHAR(500) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE
);
CREATE INDEX IF NOT EXISTS ix_vote_vetoes_party ON vote_vetoes (party_id);

CREATE TABLE IF NOT EXISTS framing_locks (
    id SERIAL PRIMARY KEY,
    party_id INTEGER NOT NULL REFERENCES parties(id),
    version INTEGER NOT NULL,
    ra DOUBLE PRECISION NOT NULL,
    dec DOUBLE PRECISION NOT NULL,
    reference_field VARCHAR(160) NOT NULL,
    rotation_deg DOUBLE PRECISION NOT NULL DEFAULT 0,
    mosaic_tile VARCHAR(80),
    filters_json TEXT NOT NULL DEFAULT '[]',
    note VARCHAR(500),
    created_by INTEGER REFERENCES users(id),
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    UNIQUE (party_id, version)
);
CREATE INDEX IF NOT EXISTS ix_framing_locks_party ON framing_locks (party_id);
