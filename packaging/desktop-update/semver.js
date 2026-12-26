"use strict";

// Star Party desktop versions are semver with an optional fourth field (1.0.3.4).

const SEMVER_RE = /^v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:\.(0|[1-9]\d*))?(?:-([0-9A-Za-z.-]+))?(?:\+([0-9A-Za-z.-]+))?$/;

function parseSemver(value) {
  const text = String(value || "").trim();
  const match = SEMVER_RE.exec(text);
  if (!match) {
    const err = new Error("version is not semver: " + text);
    err.code = "bad-semver";
    throw err;
  }
  return {
    major: Number(match[1]),
    minor: Number(match[2]),
    patch: Number(match[3]),
    revision: Number(match[4] || 0),
    prerelease: match[5] || "",
    raw: text.replace(/^v/, ""),
  };
}

function compareSemver(left, right) {
  const a = parseSemver(left);
  const b = parseSemver(right);
  for (const key of ["major", "minor", "patch", "revision"]) {
    if (a[key] !== b[key]) return a[key] < b[key] ? -1 : 1;
  }
  if (a.prerelease === b.prerelease) return 0;
  if (!a.prerelease) return 1;
  if (!b.prerelease) return -1;
  return a.prerelease < b.prerelease ? -1 : 1;
}

function isNewer(latest, current) {
  return compareSemver(latest, current) > 0;
}

module.exports = { parseSemver, compareSemver, isNewer, SEMVER_RE };
