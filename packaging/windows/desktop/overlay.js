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

const ALLOWED_EXT = new Set([
  ".py", ".html", ".js", ".css", ".json", ".png", ".jpg", ".jpeg", ".webp", ".svg",
  ".txt", ".pyd", ".dll", ".pem",
]);

function preservedRel(rel) {
  const parts = String(rel || "").split("/");
  const name = (parts[parts.length - 1] || "").toLowerCase();
  if (PRESERVE_NAMES.has(name)) return true;
  return parts.some((part) => PRESERVE_DIRS.has(part.toLowerCase()));
}

function allowedFile(rel) {
  const norm = String(rel || "").replace(/\\/g, "/");
  if (norm.split("/").includes("bin")) return false;
  if (norm.includes(".dist-info/")) return true;
  return ALLOWED_EXT.has(path.extname(norm).toLowerCase());
}

function referencedWebBundles(repoRoot) {
  const indexPath = path.join(repoRoot, "backend/app/static/webapp/index.html");
  let text = "";
  try { text = fs.readFileSync(indexPath, "utf8"); } catch { return null; }
  const found = new Set();
  const re = /_expo\/static\/js\/web\/[^"'()\s]+/g;
  let match;
  while ((match = re.exec(text))) found.add("backend/app/static/webapp/" + match[0]);
  return found;
}

function isRuntimePath(rel, bundles) {
  if (rel.startsWith("host/") === false && rel.startsWith("backend/") === false) return false;
  if (preservedRel(rel)) return false;
  if (!allowedFile(rel)) return false;
  const parts = rel.split("/");
  if (parts.some((part) => SKIP_DIRS.has(part.toLowerCase()))) return false;
  if (/\.test\./.test(rel) || rel.endsWith(".pyc")) return false;
  if (rel.includes("backend/app/static/webapp/_expo/") && bundles && !bundles.has(rel)) return false;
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
  const bundles = referencedWebBundles(root);
  const map = [];
  for (const rel of names) {
    if (!isRuntimePath(rel, bundles)) continue;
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

module.exports = {
  TUF_BASE, OVERLAY_MAP, overlayMap, stageOverlay, isRuntimePath, preservedRel, allowedFile,
};
