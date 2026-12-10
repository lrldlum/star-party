CREATE TABLE IF NOT EXISTS party_mosaics (
    party_id INTEGER PRIMARY KEY REFERENCES parties(id) ON DELETE CASCADE,
    target_id INTEGER NOT NULL REFERENCES targets(id),
    rows INTEGER NOT NULL,
    columns INTEGER NOT NULL,
    overlap_pct FLOAT NOT NULL,
    rotation FLOAT NOT NULL,
    width FLOAT NOT NULL,
    height FLOAT NOT NULL,
    rig_id INTEGER REFERENCES rigs(id) ON DELETE SET NULL,
    rig_name VARCHAR(80) NOT NULL,
    frozen BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE TABLE IF NOT EXISTS mosaic_panels (
    party_id INTEGER NOT NULL REFERENCES party_mosaics(party_id) ON DELETE CASCADE,
    panel_id VARCHAR(8) NOT NULL,
    ra FLOAT NOT NULL,
    dec FLOAT NOT NULL,
    rotation FLOAT NOT NULL,
    PRIMARY KEY (party_id, panel_id)
);
CREATE TABLE IF NOT EXISTS mosaic_assignments (
    party_id INTEGER NOT NULL,
    panel_id VARCHAR(8) NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (party_id, panel_id, user_id),
    FOREIGN KEY (party_id, panel_id) REFERENCES mosaic_panels(party_id, panel_id) ON DELETE CASCADE
);
