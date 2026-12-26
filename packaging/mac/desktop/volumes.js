"use strict";

const fs = require("node:fs");
const path = require("node:path");

const MARKERS = new Set(["autorun", "plan", "emmc images", "udisk images", "images", "samba"]);
const FITS = /\.(fit|fits|fts)$/i;
const SKIP = new Set(["macintosh hd", "recovery", "preboot", "vm", "update"]);

function parseMountTable(text) {
  const rows = [];
  for (const raw of String(text || "").split(/\n/)) {
    const line = raw.trim();
    const at = line.indexOf(" on ");
    if (at < 0) continue;
    const source = line.slice(0, at).trim();
    const rest = line.slice(at + 4);
    const split = rest.indexOf(" (");
    const mount = (split < 0 ? rest : rest.slice(0, split)).trim();
    const flags = split < 0 ? "" : rest.slice(split + 2);
    const fstype = flags.split(",")[0].replace(")", "").trim().toLowerCase();
    rows.push({
      source,
      mount,
      fstype,
      smb: fstype.includes("smb") || source.startsWith("//"),
    });
  }
  return rows;
}

function parseSmbutilShares(text) {
  const names = [];
  for (const raw of String(text || "").split(/\n/)) {
    const line = raw.trim();
    if (!line || /^share/i.test(line) || line.startsWith("-") || /shares listed/i.test(line)) continue;
    const disk = line.match(/^(.*?)\s+(Disk|Pipe)\b/i);
    const name = (disk ? disk[1] : line.split(/\s{2,}|\t/)[0]).trim();
    if (!name || name.endsWith("$") || /^pipe$/i.test(name)) continue;
    names.push(name);
  }
  return names;
}

function looksLikeAsiair(dir) {
  let names = [];
  try { names = fs.readdirSync(dir); } catch { return false; }
  return names.some((name) => MARKERS.has(String(name).toLowerCase()));
}

function listMountedVolumes(root) {
  const base = root || "/Volumes";
  let entries = [];
  try { entries = fs.readdirSync(base); } catch { return []; }
  const found = [];
  for (const name of entries.sort()) {
    if (name.startsWith(".") || SKIP.has(name.toLowerCase())) continue;
    const full = path.join(base, name);
    let stat;
    try { stat = fs.statSync(full); } catch { continue; }
    if (!stat.isDirectory()) continue;
    found.push({ name, path: full, asiair: looksLikeAsiair(full) });
  }
  return found;
}

function folderHasFits(dir, limit = 40) {
  const stack = [dir];
  let seen = 0;
  while (stack.length && seen < limit) {
    const current = stack.pop();
    let names = [];
    try { names = fs.readdirSync(current); } catch { continue; }
    for (const name of names) {
      const full = path.join(current, name);
      let stat;
      try { stat = fs.statSync(full); } catch { continue; }
      if (stat.isDirectory()) stack.push(full);
      else {
        seen += 1;
        if (FITS.test(name)) return true;
      }
    }
  }
  return false;
}

module.exports = {
  parseMountTable,
  parseSmbutilShares,
  looksLikeAsiair,
  listMountedVolumes,
  folderHasFits,
};
