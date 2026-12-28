// First-launch splash video: show once, persist the seen flag, skip/error/timeout fall back to the app.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  SPLASH_ASSET_NAME,
  SPLASH_SEEN_KEY,
  SPLASH_SEEN_VALUE,
  SPLASH_TIMEOUT_MS,
  beginSplashFade,
  finishSplashIntro,
  memorySplashStore,
  readSplashSeen,
  shouldShowSplashIntro,
  startSplashIntro,
  writeSplashSeen,
} from "../src/splashIntro";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

function read(rel: string): string {
  return fs.readFileSync(path.join(ROOT, rel), "utf8");
}

test("first launch displays the splash video until the seen flag is stored", async () => {
  const store = memorySplashStore();
  assert.equal(await readSplashSeen([store]), false);
  assert.equal(shouldShowSplashIntro(null), true);
  const started = startSplashIntro(false);
  assert.equal(started.visible, true);
  assert.equal(started.seen, false);
  const overlay = read("src/SplashIntroOverlay.tsx");
  assert.match(overlay, /splash-intro-video/);
  assert.match(overlay, /splash-intro\.mp4/);
  assert.match(read("app/_layout.tsx"), /SplashIntroOverlay/);
});

test("playback completion fades out, persists the seen flag, and reveals the app", async () => {
  const store = memorySplashStore();
  let state = startSplashIntro(false);
  state = beginSplashFade(state, "complete");
  assert.equal(state.fading, true);
  assert.equal(state.reason, "complete");
  await writeSplashSeen([store]);
  state = finishSplashIntro(state);
  assert.equal(state.visible, false);
  assert.equal(state.seen, true);
  assert.equal(store.data[SPLASH_SEEN_KEY], SPLASH_SEEN_VALUE);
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
  assert.match(overlay, /splash-intro-tap/);
  assert.match(overlay, /onDismiss\("skip"\)/);
});

test("subsequent launch skips the splash and goes straight into the app", async () => {
  const store = memorySplashStore({ [SPLASH_SEEN_KEY]: SPLASH_SEEN_VALUE });
  assert.equal(await readSplashSeen([store]), true);
  const started = startSplashIntro(true);
  assert.equal(started.visible, false);
  assert.equal(started.seen, true);
  assert.equal(shouldShowSplashIntro(SPLASH_SEEN_VALUE), false);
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
  assert.match(overlay, /SPLASH_TIMEOUT_MS/);
  assert.match(overlay, /onDismiss\("timeout"\)/);
  assert.match(overlay, /onDismiss\("error"\)/);
  assert.match(overlay, /status === "error"/);
});

test("splash asset, expo-video plugin, and Metro mp4 bundling are configured", () => {
  const asset = path.join(ROOT, "assets", SPLASH_ASSET_NAME);
  assert.equal(fs.existsSync(asset), true);
  assert.ok(fs.statSync(asset).size > 1_000_000);
  const app = JSON.parse(read("app.json"));
  const plugins = (app.expo.plugins || []).map((row: unknown) => (Array.isArray(row) ? row[0] : row));
  assert.ok(plugins.includes("expo-video"));
  assert.ok(plugins.includes("expo-splash-screen"));
  assert.deepEqual(app.expo.assetBundlePatterns, ["**/*"]);
  assert.equal(app.expo.splash.backgroundColor, "#000000");
  assert.match(read("metro.config.js"), /assetExts/);
  assert.match(read("metro.config.js"), /mp4/);
  assert.match(read("package.json"), /"expo-video": "~58\./);
  const overlay = read("src/SplashIntroOverlay.tsx");
  assert.match(overlay, /from "expo-video"/);
  assert.match(overlay, /contentFit="cover"/);
  assert.match(overlay, /audioMixingMode = "mixWithOthers"/);
  assert.match(overlay, /instance.muted = true/);
  assert.doesNotMatch(overlay, /<Modal/);
  assert.match(read("app/_layout.tsx"), /preventAutoHideAsync/);
});
