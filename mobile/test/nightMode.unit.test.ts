// True Red-Light Night Mode: preference persistence, token switching, CSS/RN class application.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {
  applyNightClass, CANVAS_COLOR_CLASS, CANVAS_KEY, canvasIsRedTinted, DAY_TOKENS, memoryStore,
  NIGHT_CLASS, NIGHT_CSS, NIGHT_KEY, NIGHT_TOKENS, nightTokensAreTrueRed, readCanvasColorPref,
  readNightPref, rnThemeClass, rnThemeProps, STARBOARD_DAY, THEME_DAY, THEME_NIGHT, tokensFor,
  writeCanvasColorPref, writeNightPref,
} from "../src/nightTheme";
import { applyNightPalette, colors } from "../src/theme";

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
    dataset: {} as { theme?: string },
    names,
  };
}

test("night preference defaults off and persists 1/0 in local storage", () => {
  const store = memoryStore();
  assert.equal(readNightPref(store), false);
  writeNightPref(store, true);
  assert.equal(store.data[NIGHT_KEY], "1");
  assert.equal(readNightPref(store), true);
  writeNightPref(store, false);
  assert.equal(store.data[NIGHT_KEY], "0");
  assert.equal(readNightPref(store), false);
  assert.equal(readNightPref(null), false);
});

test("canvas colour inspect preference persists independently of night mode", () => {
  const store = memoryStore({ [NIGHT_KEY]: "1" });
  assert.equal(readCanvasColorPref(store), false);
  assert.equal(canvasIsRedTinted(true, false), true);
  writeCanvasColorPref(store, true);
  assert.equal(store.data[CANVAS_KEY], "color");
  assert.equal(readCanvasColorPref(store), true);
  assert.equal(canvasIsRedTinted(true, true), false);
  writeCanvasColorPref(store, false);
  assert.equal(store.data[CANVAS_KEY], "red");
  assert.equal(canvasIsRedTinted(false, true), false);
});

test("night tokens are a pure red/black palette and day tokens stay Apple Music observatory", () => {
  assert.equal(nightTokensAreTrueRed(), true);
  assert.equal(tokensFor(false), DAY_TOKENS);
  assert.equal(tokensFor(true), NIGHT_TOKENS);
  assert.equal(DAY_TOKENS.bg, "#101216");
  assert.equal(DAY_TOKENS.pri, "#F2A65E");
  assert.equal(DAY_TOKENS.ink, "#F5F5F7");
  assert.equal(STARBOARD_DAY.bg, "#101216");
  assert.equal(STARBOARD_DAY.primary, "#F2A65E");
  assert.equal(NIGHT_TOKENS.bg, "#000000");
  assert.equal(NIGHT_TOKENS.ink, "#FF0000");
  assert.equal(NIGHT_TOKENS.priInk, "#140000");
  for (const value of Object.values(NIGHT_TOKENS)) {
    assert.equal(/#fff|#ffffff|rgb\(\s*255\s*,\s*255\s*,\s*255/i.test(value), false, value);
  }
});

test("applyNightPalette switches live theme tokens and restores the day snapshot", () => {
  const dayBg = colors.bg;
  const dayPri = colors.pri;
  const dayInk = colors.ink;
  applyNightPalette(true);
  assert.equal(colors.bg, "#000000");
  assert.equal(colors.ink, "#FF0000");
  assert.equal(colors.pri, "#FF0000");
  applyNightPalette(false);
  assert.equal(colors.bg, dayBg);
  assert.equal(colors.pri, dayPri);
  assert.equal(colors.ink, dayInk);
  assert.equal(colors.bg, "#090D14");
});

test("CSS html.night class and RN theme class follow the preference", () => {
  const root = fakeRoot();
  applyNightClass(root, false, false);
  assert.equal(root.classList.contains(NIGHT_CLASS), false);
  assert.equal(root.dataset.theme, "starboard");
  applyNightClass(root, true, false);
  assert.equal(root.classList.contains(NIGHT_CLASS), true);
  assert.equal(root.classList.contains(CANVAS_COLOR_CLASS), false);
  assert.equal(root.dataset.theme, "night");
  applyNightClass(root, true, true);
  assert.equal(root.classList.contains(CANVAS_COLOR_CLASS), true);
  applyNightClass(root, false, true);
  assert.equal(root.classList.contains(NIGHT_CLASS), false);
  assert.equal(root.classList.contains(CANVAS_COLOR_CLASS), false);
  assert.equal(rnThemeClass(false), THEME_DAY);
  assert.equal(rnThemeClass(true), THEME_NIGHT);
  assert.equal(rnThemeProps(true).nativeID, "night");
  assert.equal(rnThemeProps(false).testID, "theme-starboard");
});

test("night CSS keeps a red multiply overlay and lets the live canvas lift out for colour inspect", () => {
  assert.match(NIGHT_CSS, /html\.night::after/);
  assert.match(NIGHT_CSS, /mix-blend-mode:multiply/);
  assert.match(NIGHT_CSS, /html\.night\.canvas-color \[data-testid=live-preview\]/);
  const css = fs.readFileSync(path.join(ROOT, "backend/app/static/starboard/starboard.css"), "utf8");
  assert.match(css, /:root \{\n  --sb-bg: #101216;/);
  assert.match(NIGHT_CSS, /html\.night\.canvas-color::after\{display:none\}/);
  assert.match(css, /--sb-primary: #F2A65E;/);
  assert.match(css, /html\.night \{/);
  assert.match(css, /html\.night\.canvas-color body \{ filter: none; \}/);
  const layout = fs.readFileSync(path.join(HERE, "../app/_layout.tsx"), "utf8");
  assert.match(layout, /AppearanceToggle/);
  assert.doesNotMatch(layout, /NightModeToggle/);
  const gear = fs.readFileSync(path.join(HERE, "../app/asiair/_layout.tsx"), "utf8");
  assert.match(gear, /AppearanceToggle/);
  assert.doesNotMatch(gear, /NightModeToggle/);
  const tabs = fs.readFileSync(path.join(HERE, "../src/PhoneTabBar.tsx"), "utf8");
  assert.doesNotMatch(tabs, /NightModeToggle/);
  assert.match(tabs, /party/);
  assert.match(tabs, /\\d\+/);
  const nav = fs.readFileSync(path.join(HERE, "../src/Starboard.tsx"), "utf8");
  assert.match(nav, /night-mode-toggle/);
  assert.match(nav, /Red-light/);
  // #127 moved the Settings night control into StarboardSettings and labels it "Red night mode".
  const settings = fs.readFileSync(path.join(HERE, "../src/StarboardSettings.tsx"), "utf8");
  assert.match(settings, /settings-night-mode/);
  assert.match(settings, /Red night mode/);
});
