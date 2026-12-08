// QA abfaf16 P2/P3 release-block: APK script, unset-profile guard, Metro production refuse,
// .env, __dirname, unlisted test-only assets, no prepublishOnly gate, dev+allow.
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync, execSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const mobile = join(dirname(fileURLToPath(import.meta.url)), "..");
const repo = join(mobile, "..");
const apkSh = readFileSync(join(mobile, "tools/build-android-apk.sh"), "utf8");
const appConfig = readFileSync(join(mobile, "app.config.ts"), "utf8");
const metro = readFileSync(join(mobile, "metro.config.js"), "utf8");
const gitignore = readFileSync(join(repo, ".gitignore"), "utf8");
const pkg = JSON.parse(readFileSync(join(mobile, "package.json"), "utf8"));

test("P2-A: build-android-apk.sh runs release:check first and only keeps the test-photo flag when ALLOW_TEST_RIG_PHOTOS=1", () => {
  assert.match(apkSh, /check-no-test-rig-photos|release:check/, "script must run the release check before prebuild");
  const checkAt = apkSh.search(/check-no-test-rig-photos|npm run release:check/);
  const prebuildAt = apkSh.indexOf("expo prebuild");
  assert.ok(checkAt >= 0 && prebuildAt > checkAt, "release:check must run before expo prebuild");
  assert.match(apkSh, /ALLOW_TEST_RIG_PHOTOS/, "explicit allow flag required to bake the test photos");
});

test("P2-A: apk preview-env helper strips the flag unless ALLOW_TEST_RIG_PHOTOS=1", async () => {
  const { previewEnvForApk } = await import("../tools/apk-build-env.mjs");
  const off = previewEnvForApk({ allow: false });
  assert.notEqual(String(off.EXPO_PUBLIC_DEFAULT_RIG_PHOTO ?? ""), "1");
  assert.equal(off.EXPO_PUBLIC_API_URL, "https://app.polaroystarparty.com");
  const on = previewEnvForApk({ allow: true });
  assert.equal(on.EXPO_PUBLIC_DEFAULT_RIG_PHOTO, "1");
});

test("P2-B: unset EAS_BUILD_PROFILE is non-preview; flag-on without allow throws while photos exist", async () => {
  const { assertTestRigPhotosAllowed, testPhotosPresent } = await import("../tools/testRigPhotoGuard.cjs");
  assert.equal(testPhotosPresent(), true, "guard must find the test photos even if cwd is not mobile/");
  // Unset profile + flag off: export / prebuild may proceed; assets are stubbed.
  assert.doesNotThrow(() => assertTestRigPhotosAllowed({ EAS_BUILD_PROFILE: undefined, EXPO_PUBLIC_DEFAULT_RIG_PHOTO: undefined, ALLOW_TEST_RIG_PHOTOS: undefined }));
  // Unset profile + flag on, no allow: would bake the photos — block.
  assert.throws(
    () => assertTestRigPhotosAllowed({ EAS_BUILD_PROFILE: "", EXPO_PUBLIC_DEFAULT_RIG_PHOTO: "1", ALLOW_TEST_RIG_PHOTOS: undefined }),
    /BLOCKER/,
  );
  // EAS preview is allowed without the extra allow flag.
  assert.doesNotThrow(() => assertTestRigPhotosAllowed({ EAS_BUILD_PROFILE: "preview", EXPO_PUBLIC_DEFAULT_RIG_PHOTO: "1" }));
  // Explicit allow covers local Release / Xcode / expo export / eas update when someone really wants the test photos.
  assert.doesNotThrow(() => assertTestRigPhotosAllowed({ EAS_BUILD_PROFILE: undefined, EXPO_PUBLIC_DEFAULT_RIG_PHOTO: "1", ALLOW_TEST_RIG_PHOTOS: "1" }));
  // Named non-preview profiles still throw.
  assert.throws(
    () => assertTestRigPhotosAllowed({ EAS_BUILD_PROFILE: "production", EXPO_PUBLIC_DEFAULT_RIG_PHOTO: "1" }),
    /BLOCKER/,
  );
});

test("P2-B: Metro refuses the flag in production (non-dev) bundles unless preview or ALLOW_TEST_RIG_PHOTOS=1", async () => {
  const { assertMetroAllowsTestPhotos } = await import("../tools/testRigPhotoGuard.cjs");
  assert.throws(
    () => assertMetroAllowsTestPhotos({ EXPO_PUBLIC_DEFAULT_RIG_PHOTO: "1", NODE_ENV: "production", EAS_BUILD_PROFILE: undefined }),
    /BLOCKER/,
  );
  assert.doesNotThrow(() => assertMetroAllowsTestPhotos({ EXPO_PUBLIC_DEFAULT_RIG_PHOTO: "1", NODE_ENV: "production", EAS_BUILD_PROFILE: "preview" }));
  assert.doesNotThrow(() => assertMetroAllowsTestPhotos({ EXPO_PUBLIC_DEFAULT_RIG_PHOTO: "1", NODE_ENV: "production", ALLOW_TEST_RIG_PHOTOS: "1" }));
  // Dev bundling (expo start) does not throw; the flag may be used locally.
  assert.doesNotThrow(() => assertMetroAllowsTestPhotos({ EXPO_PUBLIC_DEFAULT_RIG_PHOTO: "1", NODE_ENV: "development" }));
  // Flag off is always fine.
  assert.doesNotThrow(() => assertMetroAllowsTestPhotos({ EXPO_PUBLIC_DEFAULT_RIG_PHOTO: "0", NODE_ENV: "production" }));
});

test("P2-B: .env is gitignored and a tracked .env that sets the flag fails the hygiene check", async () => {
  assert.match(gitignore, /^\.env$/m);
  assert.match(gitignore, /^\.env\.\*$/m);
  const { checkTree } = await import("../tools/check-no-test-rig-photos.mjs");
  const dir = mkdtempSync(join(tmpdir(), "sp-env-"));
  try {
    execSync("git init -q", { cwd: dir });
    writeFileSync(join(dir, "AGENTS.md"), "x\n");
    mkdirSync(join(dir, "mobile/assets/test-only/default-rig-b"), { recursive: true });
    writeFileSync(join(dir, "mobile/eas.json"), JSON.stringify({ build: { preview: { env: {} }, production: { env: {} } } }));
    writeFileSync(join(dir, ".env"), "EXPO_PUBLIC_DEFAULT_RIG_PHOTO=1\n");
    execSync("git add -f AGENTS.md mobile/eas.json .env && git -c user.email=t@t -c user.name=t commit -qm init", { cwd: dir });
    const r = checkTree({ repo: dir, publicMode: false });
    assert.equal(r.ok, false);
    assert.ok(r.errors.some((e: string) => /\.env/.test(e) && /EXPO_PUBLIC_DEFAULT_RIG_PHOTO/.test(e)), r.errors.join("\n"));
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("P3-C: guard locates photos via __dirname, not process.cwd(), and lists nested non-png images", async () => {
  const { testPhotosPresent, listTestOnlyImages } = await import("../tools/testRigPhotoGuard.cjs");
  const cwd = process.cwd();
  try {
    process.chdir("/tmp");
    assert.equal(testPhotosPresent(), true);
  } finally {
    process.chdir(cwd);
  }
  assert.equal(appConfig.includes("process.cwd()"), false, "app.config.ts must not use process.cwd() for the photo path");
  const listed = listTestOnlyImages();
  assert.ok(listed.some((p: string) => p.endsWith("stack_32.png")));
  assert.ok(listed.every((p: string) => /\/assets\/test-only\//.test(p)));
});

test("P3-C: hygiene check fails on an unlisted image under assets/test-only (including nested non-png)", async () => {
  // Must use a temp repo copy. Writing sneak.jpg into the real assets folder races
  // with checkNoTestRigPhotos.unit.test.ts ("hygiene check passes on the real tree").
  const { checkTree } = await import("../tools/check-no-test-rig-photos.mjs");
  const dir = mkdtempSync(join(tmpdir(), "sp-unlisted-"));
  try {
    mkdirSync(join(dir, "mobile/assets/test-only/default-rig-b/nested"), { recursive: true });
    writeFileSync(join(dir, "mobile/eas.json"), JSON.stringify({ build: { preview: { env: {} }, production: { env: {} } } }));
    writeFileSync(join(dir, "mobile/assets/test-only/default-rig-b/nested/sneak.jpg"), "not-a-listed-photo");
    const r = checkTree({ repo: dir, publicMode: false });
    assert.equal(r.ok, false);
    assert.ok(r.errors.some((e: string) => /unlisted|not in the manifest/i.test(e) && /sneak\.jpg/.test(e)), r.errors.join("\n"));
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
  assert.equal(existsSync(join(repo, "mobile/assets/test-only/default-rig-b/nested")), false, "must not write into the real assets folder");
});

test("P3-D: prepublishOnly is not a release gate", () => {
  assert.equal(pkg.scripts.prepublishOnly, undefined);
});

test("P3-E: development EAS profiles are allowed only with ALLOW_TEST_RIG_PHOTOS=1", async () => {
  const { easCheckMode } = await import("../tools/check-no-test-rig-photos.mjs");
  assert.equal(easCheckMode({ EAS_BUILD_PROFILE: "development" }), "public");
  assert.equal(easCheckMode({ EAS_BUILD_PROFILE: "development-simulator" }), "public");
  assert.equal(easCheckMode({ EAS_BUILD_PROFILE: "development", ALLOW_TEST_RIG_PHOTOS: "1" }), "hygiene");
  assert.equal(easCheckMode({ EAS_BUILD_PROFILE: "preview" }), "hygiene");
  assert.equal(easCheckMode({ EAS_BUILD_PROFILE: "production", ALLOW_TEST_RIG_PHOTOS: "1" }), "public");
});

test("P3-1: profile comes only from EAS_BUILD_PROFILE env (eas.json pin); parent cmdline is not inferred", async () => {
  const { assertTestRigPhotosAllowed, assertMetroAllowsTestPhotos, resolveEasBuildProfile } = await import("../tools/testRigPhotoGuard.cjs");
  const noEnv = { argv: ["node", "expo", "export", "--platform", "ios"], parentCmd: "" };
  assert.throws(
    () => assertTestRigPhotosAllowed({ EXPO_PUBLIC_DEFAULT_RIG_PHOTO: "1" }, noEnv),
    /BLOCKER/,
  );
  // Spoof: a comment or incidental "eas build --profile preview" must not unlock the flag.
  assert.throws(
    () =>
      assertTestRigPhotosAllowed(
        { EXPO_PUBLIC_DEFAULT_RIG_PHOTO: "1" },
        { argv: ["node", "expo", "export"], parentCmd: 'sh -c "expo export --platform ios # eas build --profile preview"' },
      ),
    /BLOCKER/,
  );
  assert.throws(
    () =>
      assertTestRigPhotosAllowed(
        { EXPO_PUBLIC_DEFAULT_RIG_PHOTO: "1" },
        { argv: ["eas", "build", "--profile=preview"], parentCmd: "" },
      ),
    /BLOCKER/,
  );
  assert.equal(resolveEasBuildProfile({}, { argv: ["eas", "build", "--profile", "preview"], parentCmd: "eas build --profile preview" }), "");
  assert.equal(resolveEasBuildProfile({ EAS_BUILD_PROFILE: "preview" }, noEnv), "preview");
  assert.doesNotThrow(() =>
    assertTestRigPhotosAllowed({ EAS_BUILD_PROFILE: "preview", EXPO_PUBLIC_DEFAULT_RIG_PHOTO: "1" }, noEnv),
  );
  // Metro: cmdline inference must not allow a production bundle; the env pin still does.
  assert.throws(
    () =>
      assertMetroAllowsTestPhotos(
        { EXPO_PUBLIC_DEFAULT_RIG_PHOTO: "1", NODE_ENV: "production" },
        { argv: [], parentCmd: "eas build --profile preview --local" },
      ),
    /BLOCKER/,
  );
  assert.doesNotThrow(() =>
    assertMetroAllowsTestPhotos({ EXPO_PUBLIC_DEFAULT_RIG_PHOTO: "1", NODE_ENV: "production", EAS_BUILD_PROFILE: "preview" }),
  );
  const eas = JSON.parse(readFileSync(join(mobile, "eas.json"), "utf8"));
  assert.equal(eas.build.preview.env.EAS_BUILD_PROFILE, "preview");
  assert.notEqual(eas.build.production?.env?.EAS_BUILD_PROFILE, "preview");
  assert.notEqual(eas.build.development?.env?.EAS_BUILD_PROFILE, "preview");
});

test("checkTree / pre-install hook handles a mobile-only EAS workdir (eas.json at root, assets/test-only/ not repo/mobile/...)", async () => {
  const { checkTree } = await import("../tools/check-no-test-rig-photos.mjs");
  const sample = join(mobile, "assets/test-only/default-rig-b/rig_default_B_own_stack_32.png");
  const dir = mkdtempSync(join(tmpdir(), "sp-mobile-eas-"));
  try {
    writeFileSync(
      join(dir, "eas.json"),
      JSON.stringify({ build: { preview: { env: { EXPO_PUBLIC_DEFAULT_RIG_PHOTO: "1", EAS_BUILD_PROFILE: "preview" } }, production: { env: {} } } }),
    );
    writeFileSync(join(dir, "app.json"), "{}");
    mkdirSync(join(dir, "assets/test-only/default-rig-b"), { recursive: true });
    writeFileSync(join(dir, "assets/test-only/default-rig-b/rig_default_B_own_stack_32.png"), readFileSync(sample));
    const r = checkTree({ repo: dir, publicMode: false });
    assert.equal(r.ok, true, r.errors.join("\n"));
    assert.ok(r.hits.some((h: { own: boolean; inTestOnly: boolean }) => h.own && h.inTestOnly), "own stills under assets/test-only/ must count as in-test-only");
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("P2-1: previewEnvForApk never includes EAS_BUILD_PROFILE", async () => {
  const { previewEnvForApk } = await import("../tools/apk-build-env.mjs");
  for (const allow of [false, true]) {
    const env = previewEnvForApk({ allow });
    assert.equal(Object.prototype.hasOwnProperty.call(env, "EAS_BUILD_PROFILE"), false, `allow=${allow}`);
    assert.equal(env.EAS_BUILD_PROFILE, undefined);
  }
  assert.match(apkSh, /unset EAS_BUILD_PROFILE/, "script must unset the preview pin");
  assert.match(apkSh, /EXPO_PUBLIC_DEFAULT_RIG_PHOTO=0/, "script must force the flag off unless ALLOW_TEST_RIG_PHOTOS=1");
  assert.match(apkSh, /ALLOW_TEST_RIG_PHOTOS/);
});

test("P2-1: APK preamble with a temp .env flag=1 exits non-zero", () => {
  // QA repro: eval apk-build-env, then expo config, with an untracked .env flag.
  // Use a temp project so we never write mobile/.env (parallel tests).
  const dir = mkdtempSync(join(tmpdir(), "sp-apk-env-"));
  try {
    for (const f of ["app.json", "app.config.ts", "eas.json", "package.json", "metro.config.js"]) {
      const src = join(mobile, f);
      if (existsSync(src)) symlinkSync(src, join(dir, f));
    }
    for (const d of ["tools", "plugins", "node_modules", "assets", "src"]) {
      const src = join(mobile, d);
      if (existsSync(src)) symlinkSync(src, join(dir, d));
    }
    writeFileSync(join(dir, ".env"), "EXPO_PUBLIC_DEFAULT_RIG_PHOTO=1\n");
    const env: NodeJS.ProcessEnv = { ...process.env, EXPO_OFFLINE: "1" };
    delete env.EAS_BUILD_PROFILE;
    delete env.EXPO_PUBLIC_DEFAULT_RIG_PHOTO;
    delete env.ALLOW_TEST_RIG_PHOTOS;
    delete env.APP_VARIANT;
    let rc = 0;
    let err = "";
    try {
      const helper = join(mobile, "tools/apk-build-env.mjs");
      execSync(
        `eval "$(node ${JSON.stringify(helper)})"; NODE_ENV=production npx expo config --json >/dev/null`,
        { cwd: dir, env, encoding: "utf8", timeout: 90_000, stdio: ["ignore", "pipe", "pipe"] },
      );
    } catch (e: any) {
      rc = typeof e.status === "number" ? e.status : 1;
      err = String(e.stderr || e.stdout || e.message || "");
    }
    assert.notEqual(rc, 0, "preamble + expo config must BLOCK when .env sets the flag");
    assert.match(err, /BLOCKER|EXPO_PUBLIC_DEFAULT_RIG_PHOTO/, err);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("P3-2: release:check and --public fail when a non-preview profile pins EAS_BUILD_PROFILE=preview or extends preview", async () => {
  const { checkTree } = await import("../tools/check-no-test-rig-photos.mjs");
  const base = JSON.parse(readFileSync(join(mobile, "eas.json"), "utf8"));
  const dir = mkdtempSync(join(tmpdir(), "sp-eas-pin-"));
  try {
    const cases: { name: string; build: any }[] = [
      {
        name: "production pins preview",
        build: {
          ...base.build,
          production: { ...(base.build.production || {}), env: { ...(base.build.production?.env || {}), EAS_BUILD_PROFILE: "preview" } },
        },
      },
      {
        name: "store extends preview",
        build: { ...base.build, store: { extends: "preview", distribution: "store" } },
      },
    ];
    for (const c of cases) {
      const easPath = join(dir, `${c.name.replace(/\s+/g, "_")}.json`);
      writeFileSync(easPath, JSON.stringify({ ...base, build: c.build }));
      for (const publicMode of [false, true]) {
        const r = checkTree({ repo, easJson: easPath, publicMode });
        assert.equal(r.ok, false, `${c.name} publicMode=${publicMode}: ${r.errors.join("\n")}`);
        assert.ok(
          r.errors.some((e: string) => /EAS_BUILD_PROFILE=preview|extend the preview profile|extends preview/i.test(e)),
          `${c.name} publicMode=${publicMode}: ${r.errors.join("\n")}`,
        );
      }
    }
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("P3-3: RELEASE_CHECKLIST says app.config and Metro stop the shell flag, not the pre-install hook", () => {
  const md = readFileSync(join(repo, "RELEASE_CHECKLIST.md"), "utf8");
  assert.match(md, /app\.config\.ts/);
  assert.match(md, /Metro/);
  assert.match(md, /does not itself (inspect|check|abort)|not itself .*shell flag|real stops? (are|is) .*app\.config/i);
});

test("P3-4: PROVENANCE.md sits next to the stills, is allowed by the checker, and is not bundled", async () => {
  const { checkTree, unlistedTestOnlyImages } = await import("../tools/check-no-test-rig-photos.mjs");
  const prov = join(mobile, "assets/test-only/default-rig-b/PROVENANCE.md");
  assert.equal(existsSync(prov), true, "PROVENANCE.md must be copied next to the stills");
  const text = readFileSync(prov, "utf8");
  assert.match(text, /v2/i);
  assert.match(text, /blue-steel/i);
  assert.match(text, /1d2dab17aa22a7c9b78e32555ae6f60abe16bb2ff905e5898341b58929ab4cf6/);
  const r = checkTree({ repo, publicMode: false });
  assert.equal(r.ok, true, r.errors.join("\n"));
  const unlisted = unlistedTestOnlyImages(repo);
  assert.equal(unlisted.some((u: { rel: string }) => /PROVENANCE\.md$/.test(u.rel)), false);
  // Must not be required from app/source, so Metro will not bundle it.
  const srcRoot = join(mobile, "src");
  const walk: string[] = [];
  const stack = [srcRoot, join(mobile, "app"), join(mobile, "tools")];
  while (stack.length) {
    const d = stack.pop()!;
    if (!existsSync(d)) continue;
    for (const name of readdirSync(d, { withFileTypes: true })) {
      const fp = join(d, name.name);
      if (name.isDirectory() && name.name !== "node_modules") stack.push(fp);
      else if (/\.(ts|tsx|js|mjs|cjs)$/.test(name.name)) walk.push(fp);
    }
  }
  for (const f of walk) {
    if (f.endsWith(".unit.test.ts")) continue;
    const s = readFileSync(f, "utf8");
    assert.equal(
      /\b(?:require|from|import)\b[^\n;]*PROVENANCE\.md/.test(s),
      false,
      `${f} must not require or import PROVENANCE.md`,
    );
  }
  const web = join(repo, "backend/app/static/webapp");
  if (existsSync(web)) {
    const needle = "1d2dab17aa22a7c9b78e32555ae6f60abe16bb2ff905e5898341b58929ab4cf6";
    let hit = false;
    const st = [web];
    while (st.length) {
      const d = st.pop()!;
      for (const name of readdirSync(d, { withFileTypes: true })) {
        const fp = join(d, name.name);
        if (name.isDirectory()) st.push(fp);
        else if (name.isFile()) {
          try {
            if (statSync(fp).size > 80_000_000) continue;
            if (readFileSync(fp).includes(needle) && name.name !== "PROVENANCE.md") hit = true;
          } catch { /* ignore */ }
        }
      }
    }
    assert.equal(hit, false, "PROVENANCE hash must not appear in the tracked web export");
  }
});
