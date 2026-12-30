"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");
const policy = require("./policy");
const store = require("./store");
const { createSplashController } = require("./controller");
const { overlayScript } = require("./overlay");

const ROOT = __dirname;
const REPO = path.resolve(ROOT, "..", "..");

function clock(start) {
  let now = start;
  return {
    now: () => now,
    advance(ms) { now += ms; },
    set(value) { now = value; },
  };
}

test("first launch shows the splash until it is marked seen", () => {
  const mem = store.memoryStore();
  const time = clock(1_000_000);
  const splash = createSplashController({ store: mem, now: time.now });
  const decision = splash.launchDecision();
  assert.equal(decision.play, true);
  assert.equal(decision.reason, "first-launch");
  assert.equal(splash.session.visible, true);
  assert.equal(policy.shouldPlaySplash(null, time.now()).play, true);
});

test("completion, click, and Skip dismiss the splash and persist the seen flag", () => {
  for (const reason of ["complete", "skip"]) {
    const mem = store.memoryStore();
    const time = clock(2_000_000);
    const splash = createSplashController({ store: mem, now: time.now });
    splash.launchDecision();
    const fading = splash.dismiss(reason);
    assert.equal(fading.fading, true);
    assert.equal(fading.reason, reason);
    splash.finish();
    assert.equal(splash.session.visible, false);
    assert.equal(mem.data.seen, true);
    assert.equal(policy.SPLASH_SEEN_KEY, "sp-splash-intro-seen-v3");
    const html = fs.readFileSync(path.join(ROOT, "splash.html"), "utf8");
    assert.match(html, /splash-intro-skip/);
    assert.match(html, /dismiss\("skip"\)/);
    assert.match(html, /dismiss\("complete"\)/);
  }
});

test("under-30-minute resume or relaunch skips the splash", () => {
  const start = 3_000_000;
  const mem = store.memoryStore({ seen: true, lastActiveAt: start, signedOutPending: false });
  const time = clock(start);
  const splash = createSplashController({ store: mem, now: time.now });
  splash.onBackground();
  time.advance(29 * 60 * 1000);
  const resume = splash.onForeground();
  assert.equal(resume.play, false);
  assert.equal(resume.reason, "recent");
  const relaunch = createSplashController({ store: mem, now: time.now });
  const decision = relaunch.launchDecision();
  assert.equal(decision.play, false);
  assert.equal(decision.reason, "recent");
});

test("30+ minute resume or relaunch plays the splash", () => {
  const start = 4_000_000;
  const mem = store.memoryStore({ seen: true, lastActiveAt: start, signedOutPending: false });
  const time = clock(start);
  const splash = createSplashController({ store: mem, now: time.now });
  splash.onBackground();
  time.advance(30 * 60 * 1000);
  const resume = splash.onForeground();
  assert.equal(resume.play, true);
  assert.equal(resume.reason, "idle");
  splash.dismiss("complete");
  splash.finish();

  const later = store.memoryStore({ seen: true, lastActiveAt: start, signedOutPending: false });
  time.set(start + 31 * 60 * 1000);
  const relaunch = createSplashController({ store: later, now: time.now });
  const decision = relaunch.launchDecision();
  assert.equal(decision.play, true);
  assert.equal(decision.reason, "idle");
});

test("Sign Out plays the splash on the next launch or sign-in", () => {
  const start = 5_000_000;
  const mem = store.memoryStore({ seen: true, lastActiveAt: start, signedOutPending: false });
  const time = clock(start + 1000);
  const splash = createSplashController({ store: mem, now: time.now });
  splash.onSignedOut();
  assert.equal(mem.data.signedOutPending, true);

  const relaunch = createSplashController({ store: mem, now: time.now });
  const launch = relaunch.launchDecision();
  assert.equal(launch.play, true);
  assert.equal(launch.reason, "sign-out");
  relaunch.dismiss("skip");
  relaunch.finish();
  assert.equal(mem.data.signedOutPending, false);

  const again = store.memoryStore({ seen: true, lastActiveAt: time.now(), signedOutPending: false });
  const live = createSplashController({ store: again, now: time.now });
  live.onSignedOut();
  const signIn = live.onSignedIn();
  assert.equal(signIn.play, true);
  assert.equal(signIn.reason, "sign-out");
});

test("playback error or safety timeout dismisses safely and marks the intro seen", () => {
  assert.ok(policy.SPLASH_TIMEOUT_MS >= 9000 && policy.SPLASH_TIMEOUT_MS <= 10000);
  for (const reason of ["error", "timeout"]) {
    const mem = store.memoryStore();
    const splash = createSplashController({ store: mem, now: () => 6_000_000 });
    splash.launchDecision();
    splash.dismiss(reason);
    splash.finish();
    assert.equal(splash.session.visible, false);
    assert.equal(mem.data.seen, true);
  }
  const html = fs.readFileSync(path.join(ROOT, "splash.html"), "utf8");
  assert.match(html, /dismiss\("error"\)/);
  assert.match(html, /dismiss\("timeout"\)/);
  assert.match(html, /9500/);
  const overlay = overlayScript("starparty-splash://intro/splash-intro.mp4");
  assert.match(overlay, /finish\("error"\)/);
  assert.match(overlay, /finish\("timeout"\)/);
});

test("splash asset is the approved H.264 file and desktop shells load it", () => {
  const asset = path.join(ROOT, policy.SPLASH_ASSET_NAME);
  assert.equal(fs.existsSync(asset), true);
  assert.ok(fs.statSync(asset).size > 1_000_000);
  const html = fs.readFileSync(path.join(ROOT, "splash.html"), "utf8");
  assert.match(html, /splash-intro\.mp4/);
  assert.match(html, /object-fit: cover/);
  assert.match(html, /background: #000/);
  assert.match(html, /muted/);
  const macMain = fs.readFileSync(path.join(REPO, "packaging/mac/desktop/main.js"), "utf8");
  const winMain = fs.readFileSync(path.join(REPO, "packaging/windows/desktop/client-main.js"), "utf8");
  assert.match(macMain, /playLaunchIfNeeded/);
  assert.match(winMain, /playLaunchIfNeeded/);
  assert.match(macMain, /registerScheme/);
  assert.match(winMain, /registerScheme/);
  const macBuild = fs.readFileSync(path.join(REPO, "packaging/mac/desktop/build_app.sh"), "utf8");
  const winBuild = fs.readFileSync(path.join(REPO, "packaging/windows/desktop/build_installer.sh"), "utf8");
  const clientBuild = fs.readFileSync(path.join(REPO, "packaging/windows/desktop/build_client.sh"), "utf8");
  assert.match(macBuild, /desktop-splash/);
  assert.match(winBuild, /desktop-splash/);
  assert.match(clientBuild, /desktop-splash/);
});

test("state persists in the desktop userData folder", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "sp-splash-"));
  store.writeState(dir, { seen: true, lastActiveAt: 42, signedOutPending: true });
  const read = store.readState(dir);
  assert.equal(read.seen, true);
  assert.equal(read.lastActiveAt, 42);
  assert.equal(read.signedOutPending, true);
  fs.rmSync(dir, { recursive: true, force: true });
});

test("logout and sign-in URLs are recognized without treating desktop loopback auth as a user sign-in", () => {
  assert.equal(policy.isLogoutUrl("http://127.0.0.1:8741/api/auth/logout"), true);
  assert.equal(policy.isSignInUrl("http://127.0.0.1:8741/api/auth/login"), true);
  assert.equal(policy.isSignInUrl("http://127.0.0.1:8741/api/auth/desktop"), false);
});
