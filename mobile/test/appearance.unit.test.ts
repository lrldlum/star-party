// Light / Dark / System appearance: default, persistence, resolution, Red Night override, live canvas.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {
  APPEARANCE_KEY, applyAppearanceDom, isLiveCanvasPath, LIVE_CANVAS, liveCanvasColor, memoryStore,
  parseAppearancePref, readAppearancePref, resolveAppearance, statusBarStyle, writeAppearancePref,
} from "../src/appearancePref";
import { LIGHT_PHONE, LIGHT_TOKENS } from "../src/lightTokens";
import { applyResolvedPalette, colors } from "../src/theme";
import { applyPhoneAppearance, phone } from "../src/phoneTokens";
import { applyNightPalette } from "../src/theme";

const HERE = path.dirname(new URL(import.meta.url).pathname);
const ROOT = path.join(HERE, "..", "..");

function fakeRoot() {
  const names = new Set<string>();
  return {
    classList: {
      toggle(name: string, force?: boolean) {
        const on = force === undefined ? !names.has(name) : !!force;
        if (on) names.add(name); else names.delete(name);
        return on;
      },
      contains(name: string) { return names.has(name); },
    },
    dataset: {} as { theme?: string; appearance?: string },
    style: {} as { colorScheme?: string },
    names,
  };
}

test("appearance defaults to system and persists system/light/dark", () => {
  const store = memoryStore();
  assert.equal(readAppearancePref(store), "system");
  assert.equal(parseAppearancePref(null), "system");
  assert.equal(parseAppearancePref("nope"), "system");
  writeAppearancePref(store, "light");
  assert.equal(store.data[APPEARANCE_KEY], "light");
  assert.equal(readAppearancePref(store), "light");
  writeAppearancePref(store, "dark");
  assert.equal(readAppearancePref(store), "dark");
  writeAppearancePref(store, "system");
  assert.equal(readAppearancePref(store), "system");
  assert.equal(readAppearancePref(null), "system");
});

test("system follows the OS scheme and explicit light/dark ignore it", () => {
  assert.equal(resolveAppearance("system", "light", false), "light");
  assert.equal(resolveAppearance("system", "dark", false), "dark");
  assert.equal(resolveAppearance("system", null, false), "dark");
  assert.equal(resolveAppearance("light", "dark", false), "light");
  assert.equal(resolveAppearance("dark", "light", false), "dark");
});

test("Red Night Mode overrides both Light and Dark", () => {
  assert.equal(resolveAppearance("light", "light", true), "night");
  assert.equal(resolveAppearance("dark", "dark", true), "night");
  assert.equal(resolveAppearance("system", "light", true), "night");
  applyResolvedPalette("light");
  assert.equal(colors.bg, "#FFFFFF");
  applyResolvedPalette("night");
  assert.equal(colors.bg, "#000000");
  assert.equal(colors.ink, "#FF0000");
  applyNightPalette(false);
  assert.equal(colors.bg, "#101216");
});

test("Live canvas stays true-black in Light Mode", () => {
  assert.equal(LIVE_CANVAS, "#000000");
  assert.equal(liveCanvasColor("light"), "#000000");
  assert.equal(liveCanvasColor("dark"), "#000000");
  assert.equal(isLiveCanvasPath("/party/12"), false);
  assert.equal(isLiveCanvasPath("/party/masters"), false);
  assert.equal(isLiveCanvasPath("/master"), false);
  assert.equal(isLiveCanvasPath("/settings"), false);
  assert.equal(statusBarStyle("light", false), "dark");
  assert.equal(statusBarStyle("light", true), "light");
  const css = fs.readFileSync(path.join(ROOT, "backend/app/static/starboard/light_overrides.css"), "utf8");
  assert.match(css, /#03060a/);
  assert.match(css, /data-theme="light"/);
  assert.match(css, /prefers-color-scheme: light/);
  assert.match(css, /html\.night/);
  assert.match(css, /\.sb-party-card/);
  assert.match(css, /\.sb-concept-chat/);
  assert.doesNotMatch(css, /\[data-testid="starboard-live"\]/);
  assert.doesNotMatch(css, /\[data-testid="live-dashboard"\]/);
  const dash = fs.readFileSync(path.join(HERE, "../src/DashboardPanel.tsx"), "utf8");
  assert.match(dash, /LIVE_CANVAS/);
  assert.doesNotMatch(dash, /#07111B/);
  const preview = fs.readFileSync(path.join(HERE, "../src/LivePreview.tsx"), "utf8");
  assert.match(preview, /LIVE_CANVAS|#000000/);
  const zoom = fs.readFileSync(path.join(HERE, "../src/ZoomableLiveImage.tsx"), "utf8");
  assert.match(zoom, /#000000/);
});

test("light tokens match Justin Section 8 and paint the live palette", () => {
  assert.equal(LIGHT_TOKENS.bg, "#FFFFFF");
  assert.equal(LIGHT_TOKENS.bg2, "#F2F2F7");
  assert.equal(LIGHT_TOKENS.ink, "#1D1D1F");
  assert.equal(LIGHT_TOKENS.ink2, "#6E6E73");
  assert.equal(LIGHT_TOKENS.pri, "#A8540C");
  assert.equal(LIGHT_TOKENS.pri2, "#C86A12");
  assert.equal(LIGHT_TOKENS.acc, "#0F766E");
  assert.equal(LIGHT_PHONE.tabActive, "#A8540C");
  assert.equal(LIGHT_PHONE.frost, "rgba(249,249,251,.88)");
  applyResolvedPalette("light");
  applyPhoneAppearance("light");
  assert.equal(colors.bg, "#FFFFFF");
  assert.equal(colors.ink, "#1D1D1F");
  assert.equal(phone.canvas, "#FFFFFF");
  applyResolvedPalette("dark");
  applyPhoneAppearance("dark");
  assert.equal(colors.bg, "#101216");
});

test("DOM appearance attributes follow preference and night wins", () => {
  const root = fakeRoot();
  applyAppearanceDom(root, "system", "light");
  assert.equal(root.dataset.appearance, "system");
  assert.equal(root.dataset.theme, "light");
  assert.equal(root.classList.contains("light-mode"), true);
  applyAppearanceDom(root, "light", "night");
  assert.equal(root.dataset.theme, "night");
  assert.equal(root.classList.contains("light-mode"), false);
});

test("settings and chrome expose System Light Dark controls", () => {
  const settings = fs.readFileSync(path.join(HERE, "../src/StarboardSettings.tsx"), "utf8");
  assert.match(settings, /AppearanceSegmented/);
  assert.match(settings, /settings-appearance/);
  const phone = fs.readFileSync(path.join(HERE, "../src/PhoneSettings.tsx"), "utf8");
  assert.match(phone, /AppearanceSegmented/);
  const layout = fs.readFileSync(path.join(HERE, "../app/_layout.tsx"), "utf8");
  assert.match(layout, /AppearanceProvider/);
  assert.match(layout, /AppearanceToggle/);
  const nav = fs.readFileSync(path.join(HERE, "../src/Starboard.tsx"), "utf8");
  assert.match(nav, /AppearanceHeaderToggle/);
});
