"use strict";
// Shared gate for unlicensed-legacy denylist-adjacent flag: EXPO_PUBLIC_DEFAULT_RIG_PHOTO
// is preview-only (or ALLOW_TEST_RIG_PHOTOS=1). Paths are resolved from this file's
// __dirname so a cwd of the repo root cannot miss the assets (QA abfaf16 P3-C).
// The profile is taken only from EAS_BUILD_PROFILE in the environment (eas.json
// preview env pins it so local `eas build --profile preview` works). Parent
// command lines are not inferred.
const fs = require("node:fs");
const path = require("node:path");

const IMAGE_RE = /\.(png|jpe?g|webp|gif|heic|heif|avif|bmp|tif|tiff)$/i;
const TEST_ONLY = path.join(__dirname, "../assets/test-only");

function listTestOnlyImages(dir = TEST_ONLY, acc = []) {
  if (!fs.existsSync(dir)) return acc;
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    if (e.name.startsWith(".")) continue;
    const p = path.join(dir, e.name);
    if (e.isDirectory()) listTestOnlyImages(p, acc);
    else if (e.isFile() && IMAGE_RE.test(e.name)) acc.push(p);
  }
  return acc;
}

function testPhotosPresent() {
  return listTestOnlyImages().length > 0;
}

/**
 * Profile is only the EAS_BUILD_PROFILE env value (set by EAS or the eas.json
 * preview pin). argv / parent command lines are ignored.
 *
 * @param {Record<string, string | undefined>} [env]
 * @param {{ argv?: string[], parentCmd?: string | null }} [_opts]
 */
function resolveEasBuildProfile(env = process.env, _opts = {}) {
  return String(env.EAS_BUILD_PROFILE || "").trim();
}

/**
 * @param {Record<string, string | undefined>} [env]
 * @param {{ argv?: string[], parentCmd?: string | null }} [opts]
 */
function assertTestRigPhotosAllowed(env = process.env, opts = {}) {
  const flag = env.EXPO_PUBLIC_DEFAULT_RIG_PHOTO === "1";
  const profile = resolveEasBuildProfile(env, opts);
  const allow = env.ALLOW_TEST_RIG_PHOTOS === "1";
  if (profile === "preview") return;
  if (allow && flag) return;
  if (!flag) return;
  const where = profile ? `EAS profile "${profile}"` : "unset EAS_BUILD_PROFILE (counts as non-preview)";
  throw new Error(
    `BLOCKER: EXPO_PUBLIC_DEFAULT_RIG_PHOTO=1 is not allowed when ${where} unless ALLOW_TEST_RIG_PHOTOS=1. ` +
      "Enabling the default rig picture flag outside preview needs Justin's OK for a public release.",
  );
}

/**
 * @param {Record<string, string | undefined>} [env]
 * @param {{ argv?: string[], parentCmd?: string | null }} [opts]
 */
function assertMetroAllowsTestPhotos(env = process.env, opts = {}) {
  if (env.EXPO_PUBLIC_DEFAULT_RIG_PHOTO !== "1") return;
  const profile = resolveEasBuildProfile(env, opts);
  const allowed = profile === "preview" || env.ALLOW_TEST_RIG_PHOTOS === "1";
  const production = env.NODE_ENV === "production";
  if (production && !allowed) {
    throw new Error(
      "BLOCKER: Metro will not bundle EXPO_PUBLIC_DEFAULT_RIG_PHOTO=1 in a production (non-dev) bundle " +
        "unless EAS_BUILD_PROFILE=preview or ALLOW_TEST_RIG_PHOTOS=1. Enabling the flag outside preview needs Justin's OK for a public release.",
    );
  }
}

module.exports = {
  IMAGE_RE,
  TEST_ONLY,
  listTestOnlyImages,
  testPhotosPresent,
  resolveEasBuildProfile,
  assertTestRigPhotosAllowed,
  assertMetroAllowsTestPhotos,
};
