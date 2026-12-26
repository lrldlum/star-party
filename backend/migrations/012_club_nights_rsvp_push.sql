-- Scheduled club nights: RSVP rows, push dedupe, and notification preference columns.
-- Postgres. SQLite creates tables from the models and adds columns in db._sqlite_patch.

ALTER TABLE users ADD COLUMN IF NOT EXISTS notify_join_requests BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE users ADD COLUMN IF NOT EXISTS notify_party_reminders BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE users ADD COLUMN IF NOT EXISTS notify_stalled_rigs BOOLEAN NOT NULL DEFAULT TRUE;

CREATE TABLE IF NOT EXISTS party_rsvps (
    id SERIAL PRIMARY KEY,
    party_id INTEGER NOT NULL REFERENCES parties(id),
    user_id INTEGER NOT NULL REFERENCES users(id),
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    UNIQUE (party_id, user_id)
);
CREATE INDEX IF NOT EXISTS ix_party_rsvps_party_id ON party_rsvps (party_id);
CREATE INDEX IF NOT EXISTS ix_party_rsvps_user_id ON party_rsvps (user_id);

CREATE TABLE IF NOT EXISTS push_dispatches (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    kind VARCHAR(32) NOT NULL,
    dedupe_key VARCHAR(160) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, kind, dedupe_key)
);
CREATE INDEX IF NOT EXISTS ix_push_dispatches_user_id ON push_dispatches (user_id);
CREATE INDEX IF NOT EXISTS ix_push_dispatches_kind ON push_dispatches (kind);
