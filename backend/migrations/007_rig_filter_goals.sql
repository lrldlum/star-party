-- Per-rig filter goals. 006 stays the member column for upgrades that already applied it.
-- Postgres. SQLite creates this table from the model.

CREATE TABLE IF NOT EXISTS rig_filter_goals (
    id SERIAL PRIMARY KEY,
    party_id INTEGER NOT NULL REFERENCES parties(id),
    rig_id INTEGER NOT NULL REFERENCES rigs(id),
    user_id INTEGER NOT NULL REFERENCES users(id),
    filter_goals TEXT,
    UNIQUE (party_id, rig_id)
);
CREATE INDEX IF NOT EXISTS ix_rig_filter_goals_party_id ON rig_filter_goals (party_id);
CREATE INDEX IF NOT EXISTS ix_rig_filter_goals_rig_id ON rig_filter_goals (rig_id);
CREATE INDEX IF NOT EXISTS ix_rig_filter_goals_user_id ON rig_filter_goals (user_id);
