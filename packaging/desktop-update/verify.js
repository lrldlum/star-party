"use strict";

const crypto = require("node:crypto");
const fs = require("node:fs");
const { ManifestError } = require("./manifest");

function sha256File(file) {
  const hash = crypto.createHash("sha256");
  const fd = fs.openSync(file, "r");
  try {
    const buf = Buffer.alloc(1024 * 1024);
    let n = 0;
    while ((n = fs.readSync(fd, buf, 0, buf.length, null)) > 0) {
      hash.update(n === buf.length ? buf : buf.subarray(0, n));
    }
  } finally {
    fs.closeSync(fd);
  }
  return hash.digest("hex");
}

function verifyPackage(file, sha256, sizeBytes) {
  let stat;
  try { stat = fs.statSync(file); }
  catch { throw new ManifestError("update package is missing"); }
  if (!stat.isFile()) throw new ManifestError("update package is missing");
  if (sizeBytes != null && stat.size !== Number(sizeBytes)) {
    throw new ManifestError("update package size does not match the manifest");
  }
  const actual = sha256File(file);
  if (actual !== String(sha256 || "").trim().toLowerCase()) {
    throw new ManifestError("update package SHA-256 does not match the manifest");
  }
  return { ok: true, sha256: actual, size_bytes: stat.size };
}

function rejectTampered(file) {
  try { fs.rmSync(file, { force: true }); } catch { /* staging cleanup is best-effort */ }
}

module.exports = { sha256File, verifyPackage, rejectTampered };
