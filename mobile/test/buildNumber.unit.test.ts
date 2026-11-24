// QA IPA d8683d1 P3-2: CFBundleVersion was still 1 (same as the 690dc6e IPA), so crash / install reports could not tell
// the builds apart. The build number now lives in app.json (eas.json appVersionSource "local") as ios.buildNumber and
// android.versionCode, kept equal, and is bumped before EVERY IPA/APK with `npm run bump-build` (AGENTS.md).
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { cpSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const root = join(import.meta.dirname, "..");
const appJson = (dir = root) => JSON.parse(readFileSync(join(dir, "app.json"), "utf8")).expo;

test("P3-2: build number is above the d8683d1 IPA's 1, set locally for both platforms and kept equal", () => {
  const eas = JSON.parse(readFileSync(join(root, "eas.json"), "utf8"));
  assert.equal(eas.cli.appVersionSource, "local", "app.json is the source of truth (remote ignored ios.buildNumber)");
  const { ios, android } = appJson();
  assert.match(String(ios?.buildNumber ?? ""), /^\d+$/, "ios.buildNumber is a whole number string");
  assert.ok(Number(ios.buildNumber) >= 2, `ios.buildNumber ${ios?.buildNumber} must be >= 2`);
  assert.equal(android?.versionCode, Number(ios.buildNumber), "android.versionCode == ios.buildNumber");
});

test("P3-2: npm run bump-build increments both by one and changes nothing else", () => {
  const dir = mkdtempSync(join(tmpdir(), "sp-bump-"));
  try {
    cpSync(join(root, "app.json"), join(dir, "app.json"));
    cpSync(join(root, "tools"), join(dir, "tools"), { recursive: true });
    const before = appJson(dir);
    const out = execFileSync("node", [join(dir, "tools/bump-build.mjs")], { cwd: dir, encoding: "utf8" });
    const after = appJson(dir);
    const n = Number(before.ios.buildNumber) + 1;
    assert.equal(after.ios.buildNumber, String(n));
    assert.equal(after.android.versionCode, n);
    assert.match(out, new RegExp(`build ${n}`));
    after.ios.buildNumber = before.ios.buildNumber; after.android.versionCode = before.android.versionCode;
    assert.deepEqual(after, before);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
