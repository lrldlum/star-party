-- Live image pins and callouts on the party stack.
-- Postgres. SQLite creates the table from the models and in db._sqlite_patch.

CREATE TABLE IF NOT EXISTS party_pins (
    id SERIAL PRIMARY KEY,
    party_id INTEGER NOT NULL REFERENCES parties(id),
    user_id INTEGER NOT NULL REFERENCES users(id),
    x DOUBLE PRECISION NOT NULL,
    y DOUBLE PRECISION NOT NULL,
    note VARCHAR(140) NOT NULL,
    author VARCHAR(80) NOT NULL,
    color VARCHAR(16),
    icon VARCHAR(16),
    pinned BOOLEAN NOT NULL DEFAULT FALSE,
    ttl_s INTEGER,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    deleted_at TIMESTAMP WITH TIME ZONE
);
CREATE INDEX IF NOT EXISTS ix_party_pins_party_id ON party_pins (party_id);
CREATE INDEX IF NOT EXISTS ix_party_pins_user_id ON party_pins (user_id);
