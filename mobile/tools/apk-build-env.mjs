#!/usr/bin/env node
// Resolve the env for tools/build-android-apk.sh: start from eas.json preview
// (live URLs) but keep EXPO_PUBLIC_DEFAULT_RIG_PHOTO off unless ALLOW_TEST_RIG_PHOTOS=1.
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

export function previewEnvForApk({ allow = process.env.ALLOW_TEST_RIG_PHOTOS === "1", easJson } = {}) {
  const here = dirname(fileURLToPath(import.meta.url));
  const eas = JSON.parse(readFileSync(easJson || join(here, "../eas.json"), "utf8"));
  const env = { ...(eas.build?.preview?.env || {}) };
  // The preview pin must not make a local sideload build look like an EAS preview build.
  delete env.EAS_BUILD_PROFILE;
  if (!allow) delete env.EXPO_PUBLIC_DEFAULT_RIG_PHOTO;
  else env.EXPO_PUBLIC_DEFAULT_RIG_PHOTO = env.EXPO_PUBLIC_DEFAULT_RIG_PHOTO || "1";
  return env;
}

function main() {
  const env = previewEnvForApk();
  for (const [k, v] of Object.entries(env)) {
    console.log(`export ${k}=${JSON.stringify(v)}`);
  }
  if (!env.EXPO_PUBLIC_DEFAULT_RIG_PHOTO) console.log("unset EXPO_PUBLIC_DEFAULT_RIG_PHOTO");
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) main();
