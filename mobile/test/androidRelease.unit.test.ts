// QA APK 1b99cdf P2-P (permissions) and P3-D (no expo-dev-client in release).
// Part 1 (always runs): the resolved Expo config for a release build (APP_VARIANT unset) blocks the unneeded
//   library permissions and leaves expo-dev-client out; APP_VARIANT=development keeps it.
// Part 2 (needs a prebuilt + manifest-merged android/ tree; run `npm run test:android-release`, which makes one):
//   the FINAL merged release manifest has exactly the permissions below, no exp+stacktogether scheme, and the Gradle
//   build includes no expo-dev-* projects. Skipped in plain `npm test` when there is no merged manifest.
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

const ROOT = join(import.meta.dirname, "..");

export const BLOCKED = [
  "android.permission.SYSTEM_ALERT_WINDOW",
  "android.permission.USE_BIOMETRIC",
  "android.permission.USE_FINGERPRINT",
  "android.permission.READ_EXTERNAL_STORAGE",
  "android.permission.WRITE_EXTERNAL_STORAGE",
  // OEM launcher-badge permissions added by expo-notifications (ShortcutBadger); the app sets no badges.
  "android.permission.READ_APP_BADGE",
  "com.sec.android.provider.badge.permission.READ",
  "com.sec.android.provider.badge.permission.WRITE",
  "com.htc.launcher.permission.READ_SETTINGS",
  "com.htc.launcher.permission.UPDATE_SHORTCUT",
  "com.sonyericsson.home.permission.BROADCAST_BADGE",
  "com.sonymobile.home.permission.PROVIDER_INSERT_BADGE",
  "com.anddoes.launcher.permission.UPDATE_COUNT",
  "com.majeur.launcher.permission.UPDATE_BADGE",
  "com.huawei.android.launcher.permission.CHANGE_BADGE",
  "com.huawei.android.launcher.permission.READ_SETTINGS",
  "com.huawei.android.launcher.permission.WRITE_SETTINGS",
  "com.oppo.launcher.permission.READ_SETTINGS",
  "com.oppo.launcher.permission.WRITE_SETTINGS",
  "me.everything.badger.permission.BADGE_COUNT_READ",
  "me.everything.badger.permission.BADGE_COUNT_WRITE",
];

// Exactly what the release APK may request (aapt2 dump badging / merged manifest).
export const EXPECTED_RELEASE_PERMISSIONS = [
  // app.json
  "android.permission.INTERNET",
  "android.permission.ACCESS_NETWORK_STATE",
  "android.permission.ACCESS_WIFI_STATE",
  "android.permission.POST_NOTIFICATIONS",
  "android.permission.CHANGE_WIFI_STATE",
  "android.permission.CHANGE_NETWORK_STATE",
  "android.permission.CHANGE_WIFI_MULTICAST_STATE",
  "android.permission.ACCESS_FINE_LOCATION",
  // expo-notifications / Firebase messaging / install referrer / AndroidX (kept on purpose)
  "android.permission.VIBRATE",
  "android.permission.RECEIVE_BOOT_COMPLETED",
  "android.permission.WAKE_LOCK",
  "com.google.android.c2dm.permission.RECEIVE",
  "com.google.android.finsky.permission.BIND_GET_INSTALL_REFERRER_SERVICE",
  "com.polaroytech.starparty.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION",
].sort();

function resolvedConfig(variant?: string) {
  const env = { ...process.env };
  delete env.APP_VARIANT;
  if (variant) env.APP_VARIANT = variant;
  const out = execFileSync("npx", ["expo", "config", "--type", "prebuild", "--json"], { cwd: ROOT, env, encoding: "utf8" });
  return JSON.parse(out);
}
const pluginNames = (c: any) => (c.plugins ?? []).map((p: any) => (Array.isArray(p) ? p[0] : p)).filter((p: any) => typeof p === "string");

test("P2-P: release config blocks the unneeded library permissions", { timeout: 120_000 }, () => {
  const c = resolvedConfig();
  const blocked: string[] = c.android?.blockedPermissions ?? [];
  assert.deepEqual(BLOCKED.filter((p) => !blocked.includes(p)), [], "missing from android.blockedPermissions");
  const declared: string[] = c.android?.permissions ?? [];
  assert.deepEqual(declared.filter((p) => BLOCKED.includes(p) || BLOCKED.includes(`android.permission.${p}`)), [],
    "a blocked permission is also declared");
});

test("P3-D: expo-dev-client plugin only in APP_VARIANT=development", { timeout: 120_000 }, () => {
  const rel = resolvedConfig();
  assert.ok(!pluginNames(rel).includes("expo-dev-client"), "release config still has the expo-dev-client plugin");
  assert.ok(!JSON.stringify(rel).includes("exp+"), "release config carries an exp+ scheme");
  const dev = resolvedConfig("development");
  assert.ok(pluginNames(dev).includes("expo-dev-client"), "development config lost expo-dev-client");
});

function findMergedReleaseManifest(): string | null {
  if (process.env.ANDROID_MERGED_MANIFEST) return process.env.ANDROID_MERGED_MANIFEST;
  const base = join(ROOT, "android/app/build/intermediates/merged_manifest/release");
  if (!existsSync(base)) return null;
  const stack = [base];
  while (stack.length) {
    const d = stack.pop()!;
    for (const n of readdirSync(d)) {
      const p = join(d, n);
      if (statSync(p).isDirectory()) stack.push(p);
      else if (n === "AndroidManifest.xml") return p;
    }
  }
  return null;
}
const manifest = findMergedReleaseManifest();
const requireManifest = process.env.REQUIRE_ANDROID_RELEASE === "1";

test("P2-P/P3-D: final merged release manifest: exact permission set, no exp+ scheme, no expo-dev-* projects",
  { skip: !manifest && !requireManifest ? "no merged release manifest (run npm run test:android-release)" : false }, () => {
  assert.ok(manifest && existsSync(manifest), "merged release manifest not found");
  const xml = readFileSync(manifest!, "utf8").replace(/<!--[\s\S]*?-->/g, "");
  const perms = [...xml.matchAll(/<uses-permission(?:-sdk-23)?\b[^>]*?android:name="([^"]+)"[^>]*>/g)]
    .filter((m) => !/tools:node="remove"/.test(m[0]))
    .map((m) => m[1]);
  const got = [...new Set(perms)].sort();
  assert.deepEqual(got, EXPECTED_RELEASE_PERMISSIONS,
    `merged permissions differ.\n extra: ${got.filter((p) => !EXPECTED_RELEASE_PERMISSIONS.includes(p)).join(", ")}\n missing: ${EXPECTED_RELEASE_PERMISSIONS.filter((p) => !got.includes(p)).join(", ")}`);
  assert.ok(!xml.includes("exp+"), "exp+ deep-link scheme in the release manifest");
  assert.ok(!/devlauncher|devmenu/i.test(xml), "dev launcher/menu component in the release manifest");
  const projects = join(ROOT, "android/build/release-projects.txt");
  assert.ok(existsSync(projects), "android/build/release-projects.txt missing (written by tools/android-release-check.sh)");
  const devProjects = readFileSync(projects, "utf8").match(/:expo-dev-[a-z-]+/g) ?? [];
  assert.deepEqual([...new Set(devProjects)], [], "expo-dev-* Gradle projects in the release build");
});
