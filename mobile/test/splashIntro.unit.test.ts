// Splash replay: first launch, idle resume, sign-out, and skip/complete/error fallbacks.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  SPLASH_AFTER_SIGNOUT_KEY,
  SPLASH_AFTER_SIGNOUT_VALUE,
  SPLASH_ASSET_NAME,
  SPLASH_IDLE_MS,
  SPLASH_LAST_ACTIVE_KEY,
  SPLASH_SEEN_KEY,
  SPLASH_SEEN_VALUE,
  SPLASH_TIMEOUT_MS,
  beginSplashFade,
  finishSplashIntro,
  markSplashAfterSignOut,
  memorySplashStore,
  readSplashAfterSignOut,
  readSplashReplayState,
  readSplashSeen,
  shouldReplaySplash,
  shouldShowSplashIntro,
  startSplashIntro,
  writeSplashAfterSignOut,
  writeSplashLastActive,
  writeSplashSeen,
} from "../src/splashIntro";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const NOW = 1_800_000_000_000;

function read(rel: string): string {
  return fs.readFileSync(path.join(ROOT, rel), "utf8");
}

test("first launch displays the splash video until the seen flag is stored", async () => {
  const store = memorySplashStore();
  assert.equal(await readSplashSeen([store]), false);
  assert.equal(shouldShowSplashIntro(null), true);
  assert.equal(shouldReplaySplash({ seen: false, lastActiveAt: null, now: NOW, afterSignOut: false }), true);
  const started = startSplashIntro(false);
  assert.equal(started.visible, true);
  const overlay = read("src/SplashIntroOverlay.tsx");
  assert.match(overlay, /splash-intro-video/);
  assert.match(overlay, /splash-intro\.mp4/);
  assert.match(read("app/_layout.tsx"), /SplashIntroOverlay/);
});

test("resume under 30 minutes does not replay the splash", async () => {
  const store = memorySplashStore();
  await writeSplashSeen([store]);
  await writeSplashLastActive([store], NOW - (SPLASH_IDLE_MS - 1));
  const snapshot = await readSplashReplayState([store], NOW);
  assert.equal(shouldReplaySplash(snapshot), false);
  assert.equal(startSplashIntro(true).visible, false);
});

test("resume or relaunch after 30 minutes or more replays the splash", async () => {
  const store = memorySplashStore();
  await writeSplashSeen([store]);
  await writeSplashLastActive([store], NOW - SPLASH_IDLE_MS);
  assert.equal(shouldReplaySplash(await readSplashReplayState([store], NOW)), true);
  await writeSplashLastActive([store], NOW - SPLASH_IDLE_MS - 60_000);
  assert.equal(shouldReplaySplash(await readSplashReplayState([store], NOW)), true);
  const overlay = read("src/SplashIntroOverlay.tsx");
  assert.match(overlay, /AppState\.addEventListener/);
  assert.match(overlay, /evaluateReplay\(false\)/);
  assert.match(overlay, /key=\{playId\}/);
  assert.match(read("app/_layout.tsx"), /<ThemedApp \/>[\s\S]*<SplashIntroOverlay \/>/);
});

test("sign-out then the next launch or sign-in replays the splash", async () => {
  const store = memorySplashStore();
  await writeSplashSeen([store]);
  await writeSplashLastActive([store], NOW);
  await markSplashAfterSignOut([store]);
  assert.equal(store.data[SPLASH_AFTER_SIGNOUT_KEY], SPLASH_AFTER_SIGNOUT_VALUE);
  assert.equal(await readSplashAfterSignOut([store]), true);
  assert.equal(shouldReplaySplash(await readSplashReplayState([store], NOW + 1000)), true);
  await writeSplashAfterSignOut([store], false);
  assert.equal(shouldReplaySplash(await readSplashReplayState([store], NOW + 1000)), false);
  assert.match(read("src/session.ts"), /markSplashAfterSignOut/);
  assert.match(read("src/PhoneSettings.tsx"), /markSplashAfterSignOut/);
  assert.match(read("src/EpicHomeLogin.tsx"), /notifySplashSignIn/);
  assert.match(read("src/SplashIntroOverlay.tsx"), /subscribeSplashSignIn/);
});

test("playback completion fades out, persists the seen flag, and reveals the app", async () => {
  const store = memorySplashStore();
  let state = startSplashIntro(false);
  state = beginSplashFade(state, "complete");
  assert.equal(state.fading, true);
  await writeSplashSeen([store]);
  await writeSplashAfterSignOut([store], false);
  state = finishSplashIntro(state);
  assert.equal(state.visible, false);
  assert.equal(store.data[SPLASH_SEEN_KEY], SPLASH_SEEN_VALUE);
  assert.equal(store.data[SPLASH_LAST_ACTIVE_KEY], undefined);
});

test("tap or Skip dismisses the splash and persists the seen flag", async () => {
  const store = memorySplashStore();
  let state = startSplashIntro(false);
  state = beginSplashFade(state, "skip");
  await writeSplashSeen([store]);
  state = finishSplashIntro(state);
  assert.equal(state.visible, false);
  assert.equal(await readSplashSeen([store]), true);
  const overlay = read("src/SplashIntroOverlay.tsx");
  assert.match(overlay, /splash-intro-skip/);
  assert.match(overlay, /onDismiss\("skip"\)/);
});

test("playback error or safety timeout dismisses safely and marks the intro seen", async () => {
  assert.ok(SPLASH_TIMEOUT_MS >= 9000 && SPLASH_TIMEOUT_MS <= 10000);
  const store = memorySplashStore();
  for (const reason of ["error", "timeout"] as const) {
    let state = startSplashIntro(false);
    state = beginSplashFade(state, reason);
    await writeSplashSeen([store]);
    state = finishSplashIntro(state);
    assert.equal(state.visible, false);
    assert.equal(state.reason, reason);
  }
  const overlay = read("src/SplashIntroOverlay.tsx");
  assert.match(overlay, /onDismiss\("timeout"\)/);
  assert.match(overlay, /onDismiss\("error"\)/);
  assert.match(overlay, /status === "error"/);
});

test("splash asset, expo-video plugin, and Metro mp4 bundling are configured", () => {
  const asset = path.join(ROOT, "assets", SPLASH_ASSET_NAME);
  assert.equal(fs.existsSync(asset), true);
  const overlay = read("src/SplashIntroOverlay.tsx");
  assert.match(overlay, /from "expo-video"/);
  assert.match(overlay, /contentFit="cover"/);
  assert.match(overlay, /audioMixingMode = "mixWithOthers"/);
  assert.match(overlay, /instance.muted = true/);
  assert.doesNotMatch(overlay, /<Modal/);
  assert.match(read("app/_layout.tsx"), /preventAutoHideAsync/);
  assert.equal(SPLASH_IDLE_MS, 30 * 60 * 1000);
});
