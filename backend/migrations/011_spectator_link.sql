-- Host-controlled public spectator watch link. Token is stored so the host can copy it again.
-- Lookup uses the sha256 hash. Postgres.

ALTER TABLE parties ADD COLUMN IF NOT EXISTS spectator_token_hash VARCHAR(64);
ALTER TABLE parties ADD COLUMN IF NOT EXISTS spectator_token VARCHAR(80);
CREATE UNIQUE INDEX IF NOT EXISTS ux_parties_spectator_token_hash
    ON parties (spectator_token_hash) WHERE spectator_token_hash IS NOT NULL;
