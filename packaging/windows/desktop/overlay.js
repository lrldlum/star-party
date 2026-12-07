"use strict";

// Stage every host file that changed since the TUF package 60bb9dd.
// Nothing in overlay/ is committed. The laptop copy keeps config and data.

const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");

const TUF_BASE = "60bb9dd3cb5b3afe3b67b0586fa09b4dbc95ebe4";
const SKIP_DIRS = new Set(["tests", "__pycache__", ".pytest_cache", "tools"]);
const PRESERVE_NAMES = new Set(["config.json", "secrets.json"]);
const PRESERVE_DIRS = new Set(["data", "spool", "logs", "stacks"]);

function preservedRel(rel) {
  const parts = String(rel || "").split("/");
  if (PRESERVE_NAMES.has(parts[parts.length - 1] || "")) return true;
  return parts.some((part) => PRESERVE_DIRS.has(part));
}

function isRuntimePath(rel) {
  if (rel.startsWith("host/") === false && rel.startsWith("backend/") === false) return false;
  if (preservedRel(rel)) return false;
  const parts = rel.split("/");
  if (parts.some((part) => SKIP_DIRS.has(part))) return false;
  if (/\.test\./.test(rel) || rel.endsWith(".pyc")) return false;
  return true;
}

function overlayMap(repoRoot, runner) {
  const root = repoRoot || path.resolve(__dirname, "../../..");
  const run = runner || ((cmd, args) => execFileSync(cmd, args, { cwd: root, encoding: "utf8" }));
  const chunks = [
    run("git", ["diff", "--name-only", TUF_BASE, "HEAD"]),
    run("git", ["diff", "--name-only", TUF_BASE]),
    run("git", ["ls-files", "--others", "--exclude-standard"]),
  ];
  const names = [];
  const seen = new Set();
  for (const chunk of chunks) {
    for (const line of String(chunk).split("\n")) {
      const rel = line.trim();
      if (!rel || seen.has(rel)) continue;
      seen.add(rel);
      names.push(rel);
    }
  }
  const map = [];
  for (const rel of names) {
    if (!isRuntimePath(rel)) continue;
    const src = path.join(root, ...rel.split("/"));
    let stat;
    try { stat = fs.statSync(src); } catch { continue; }
    if (!stat.isFile()) continue;
    map.push([rel, "app/" + rel]);
  }
  map.sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
  if (!map.some((row) => row[0] === "host/core/app.py")) {
    throw new Error("overlay is missing host/core/app.py");
  }
  return map;
}

const OVERLAY_MAP = overlayMap();

function stageOverlay(repoRoot, destDir, io) {
  const fsio = io || fs;
  const map = io && io.map ? io.map : OVERLAY_MAP;
  const staged = [];
  for (const [srcRel, destRel] of map) {
    if (preservedRel(srcRel) || preservedRel(destRel)) continue;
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
  const staged = stageOverlay(repo, dest);
  process.stdout.write("staged " + staged.length + "\n");
}

module.exports = { TUF_BASE, OVERLAY_MAP, overlayMap, stageOverlay, isRuntimePath, preservedRel };
