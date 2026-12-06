"use strict";

// Copy the host files this checkout actually has into the overlay the app
// writes over the laptop package. Nothing in overlay/ is committed.

const fs = require("node:fs");
const path = require("node:path");

const OVERLAY_MAP = [
  ["host/core/app.py", "app/host/core/app.py"],
  ["backend/app/webapp.py", "app/backend/app/webapp.py"],
  ["backend/app/party_logic.py", "app/backend/app/party_logic.py"],
  ["host/asiair/smb_io.py", "app/host/asiair/smb_io.py"],
];

function stageOverlay(repoRoot, destDir, io) {
  const fsio = io || fs;
  const staged = [];
  for (const [srcRel, destRel] of OVERLAY_MAP) {
    const src = path.join(repoRoot, ...srcRel.split("/"));
    const dest = path.join(destDir, ...destRel.split("/"));
    fsio.mkdirSync(path.dirname(dest), { recursive: true });
    fsio.copyFileSync(src, dest);
    staged.push({ srcRel, destRel });
  }
  return staged;
}

if (require.main === module) {
  const repo = process.argv[2];
  const dest = process.argv[3];
  if (!repo || !dest) {
    process.stderr.write("usage: node overlay.js <repo> <dest>\n");
    process.exit(1);
  }
  stageOverlay(repo, dest);
}

module.exports = { OVERLAY_MAP, stageOverlay };
