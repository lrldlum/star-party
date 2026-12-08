// Release-blocking check for unlicensed ZWO/Sky-Watcher test rig photos.
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { ALLOWED_OWN_SHA256, checkTree, DENYLIST_SHA256, TEST_ONLY_PREFIX } from "../tools/check-no-test-rig-photos.mjs";

const repo = join(__dirname, "../..");
const easPath = join(repo, "mobile/eas.json");
const sampleOwn = join(repo, "mobile/assets/test-only/default-rig-b/rig_default_B_own_stack_32.png");

test("hygiene check passes on the real tree (photos only under test-only; flag only on preview)", () => {
  const r = checkTree({ repo, publicMode: false });
  assert.equal(r.ok, true, r.errors.join("\n"));
  assert.ok(r.hits.some((h) => h.inTestOnly), "expected the known test photos under test-only");
  assert.deepEqual(r.flagged, []);
});

test("hygiene check fails if a non-preview EAS profile sets EXPO_PUBLIC_DEFAULT_RIG_PHOTO", () => {
  const dir = mkdtempSync(join(tmpdir(), "sp-eas-"));
  try {
    const eas = JSON.parse(readFileSync(easPath, "utf8"));
    eas.build.production = { ...(eas.build.production || {}), env: { ...(eas.build.production?.env || {}), EXPO_PUBLIC_DEFAULT_RIG_PHOTO: "1" } };
    const flipped = join(dir, "eas.json");
    writeFileSync(flipped, JSON.stringify(eas));
    const r = checkTree({ repo, easJson: flipped, publicMode: false });
    assert.equal(r.ok, false);
    assert.ok(r.errors.some((e) => /non-preview EAS profile/.test(e) && /production/.test(e)), r.errors.join("\n"));
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("hygiene check fails if a known photo sha256 appears in a scanned release export", () => {
  const dir = mkdtempSync(join(tmpdir(), "sp-export-"));
  try {
    const dest = join(dir, "webapp", "bundled.png");
    mkdirSync(dirname(dest), { recursive: true });
    copyFileSync(sampleOwn, dest);
    const r = checkTree({ repo, scan: [dir], publicMode: false });
    assert.equal(r.ok, false);
    assert.ok(r.errors.some((e) => /outside mobile\/assets\/test-only/.test(e)), r.errors.join("\n"));
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("public-release check passes on the real tree (own images may stay; flag only on preview; denylist clean)", () => {
  const r = checkTree({ repo, publicMode: true });
  assert.equal(r.ok, true, r.errors.join("\n"));
});

test("manifest covers 15 v2 own images and 30 permanently denied hashes (15 ZWO/Sky-Watcher + 15 v1 red-camera)", () => {
  assert.equal(Object.keys(ALLOWED_OWN_SHA256).length, 15);
  assert.equal(Object.keys(DENYLIST_SHA256).length, 30);
  const v1 = Object.entries(DENYLIST_SHA256).filter(([, name]) => name.startsWith("v1_red_"));
  assert.equal(v1.length, 15);
  for (const h of Object.keys(ALLOWED_OWN_SHA256)) {
    assert.equal(Object.prototype.hasOwnProperty.call(DENYLIST_SHA256, h), false, "v2 allowlist must not overlap the denylist");
  }
  assert.ok(TEST_ONLY_PREFIX.startsWith("mobile/assets/test-only/"));
});

test("denylist: an injected denied sha256 in a scanned export fails hygiene and public mode", () => {
  // Do not require /workspace/astro/design (absent on CI / Justin's Mac). Inject a throwaway file's hash.
  const dir = mkdtempSync(join(tmpdir(), "sp-deny-"));
  try {
    const dest = join(dir, "bundled.png");
    // Size must be within findHashedPhotos' 50..5_000_000 byte window.
    writeFileSync(dest, Buffer.concat([Buffer.from("denied-fixture-"), Buffer.alloc(64, 0xab)]));
    const hash = createHash("sha256").update(readFileSync(dest)).digest("hex");
    const denylist = { ...DENYLIST_SHA256, [hash]: "injected-denylist.png" };
    for (const publicMode of [false, true]) {
      const r = checkTree({ repo, scan: [dir], publicMode, denylist });
      assert.equal(r.ok, false, `publicMode=${publicMode}: ${r.errors.join("\n")}`);
      assert.ok(r.errors.some((e) => /DENYLIST/.test(e) && /injected-denylist/.test(e)), r.errors.join("\n"));
    }
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("denylist: a real ZWO/Sky-Watcher fixture fails when the design folder is present (otherwise skipped)", () => {
  const licensedDir = "/workspace/astro/design/redesign_v5/rig_avatars/default_gear_photo/handoff_B_test";
  const src = join(licensedDir, "rig_default_B_asi2600mc_quattro150p_stack_32@1x.png");
  if (!existsSync(src)) {
    // Portable: no design tree on CI / a Mac checkout.
    return;
  }
  const dir = mkdtempSync(join(tmpdir(), "sp-deny-real-"));
  try {
    const dest = join(dir, "bundled.png");
    copyFileSync(src, dest);
    for (const publicMode of [false, true]) {
      const r = checkTree({ repo, scan: [dir], publicMode });
      assert.equal(r.ok, false, `publicMode=${publicMode}: ${r.errors.join("\n")}`);
      assert.ok(r.errors.some((e) => /DENYLIST/.test(e)), r.errors.join("\n"));
    }
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

// 61172f2 lives in the original local history; a clone of lrldlum/star-party does not have it (the denylist hashes still apply).
const HAS_61172F2 = (() => { try { execFileSync("git", ["-C", repo, "cat-file", "-e", "61172f2^{commit}"], { stdio: "ignore" }); return true; } catch { return false; } })();
test("denylist: v1 red-camera stills from 61172f2 are blocked in hygiene and public mode", { skip: !HAS_61172F2 && "61172f2 is not in this clone" }, () => {
  // The 15 merlot/finned stills shipped in 61172f2 must not appear in any later build.
  // Bytes are read from git history (not /workspace/astro/design) into a throwaway scan dir.
  const v1Files = execFileSync(
    "git",
    ["-C", repo, "ls-tree", "-r", "--name-only", "61172f2", "--", "mobile/assets/test-only/default-rig-b"],
    { encoding: "utf8" },
  )
    .split("\n")
    .filter((f) => f.endsWith(".png"));
  assert.equal(v1Files.length, 15, "61172f2 should have 15 own stills");

  const v1 = new Map<string, string>();
  for (const f of v1Files) {
    const buf = execFileSync("git", ["-C", repo, "show", `61172f2:${f}`]);
    const hash = createHash("sha256").update(buf).digest("hex");
    v1.set(hash, f.split("/").pop() as string);
    assert.equal(Object.prototype.hasOwnProperty.call(ALLOWED_OWN_SHA256, hash), false, `${f} must not collide with a v2 allowlist hash`);
    assert.equal(Object.prototype.hasOwnProperty.call(DENYLIST_SHA256, hash), true, `${f} (${hash.slice(0, 12)}…) must be on the denylist`);
  }
  assert.equal(v1.size, 15);

  const dir = mkdtempSync(join(tmpdir(), "sp-deny-v1-"));
  try {
    for (const f of v1Files) {
      const dest = join(dir, f.split("/").pop() as string);
      writeFileSync(dest, execFileSync("git", ["-C", repo, "show", `61172f2:${f}`]));
    }
    for (const publicMode of [false, true]) {
      const r = checkTree({ repo, scan: [dir], publicMode });
      assert.equal(r.ok, false, `publicMode=${publicMode}: ${r.errors.join("\n")}`);
      const denied = r.errors.filter((e) => /DENYLIST/.test(e));
      assert.ok(denied.length, r.errors.join("\n"));
      // All 15 v1 hashes must be reported.
      for (const hash of v1.keys()) {
        assert.ok(
          r.denied.some((d: { hash: string }) => d.hash === hash) || denied.some((e) => e.includes(hash.slice(0, 12))),
          `missing denylist hit for ${hash.slice(0, 12)}… under publicMode=${publicMode}`,
        );
      }
    }
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
