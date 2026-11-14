// Unit tests for per-filter master tabs and Ha blend settings (pure TS).
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  BLEND_MODES, CHANNELS, TAB_ACCENT, blendBody, blendSaveLabel, masterFileName, blendValue, buildTabs, clampStrength, classifySub, defaultBlend, defaultTab,
  formatIntegration, normalizeFilter,
} from "../src/masters";

test("FILTER names normalize like the engine", () => {
  const cases: [string | undefined, string | null][] = [
    ["L", "L"], ["Lum", "L"], ["Luminance", "L"], ["R", "R"], ["Red", "R"], ["G", "G"], ["Blue", "B"],
    ["Ha", "Ha"], ["H-alpha", "Ha"], ["Ha 7nm", "Ha"], ["HA_3nm", "Ha"], ["OIII", "OIII"], ["O3", "OIII"],
    ["O-III 6.5nm", "OIII"], ["SII", "SII"], ["S2", "SII"], ["S-II (6nm)", "SII"], ["Ha Antlia", "Ha"],
    ["", null], [undefined, null], ["CH4", null],
  ];
  for (const [raw, want] of cases) assert.equal(normalizeFilter(raw), want, String(raw));
});

test("OSC goes to color, mono by FILTER, no FILTER is L", () => {
  assert.equal(classifySub({ bayer: "RGGB", filter: "L-eXtreme" }), "color");
  assert.equal(classifySub({ filter: "Ha" }), "Ha");
  assert.equal(classifySub({}), "L");
  assert.equal(classifySub({ filter: "Methane" }), "other");
});

test("tabs are always Color, L, R, G, B, Ha, OIII, SII, Blend with empty states", () => {
  const tabs = buildTabs([
    { channel: "color", subs: 15, exposure_s: 2700, members: ["Justin", "Ada", "Bao", "Cy"] },
    { channel: "Ha", subs: 12, exposure_s: 3600, members: ["Ada"] },
  ]);
  assert.deepEqual(tabs.map((t) => t.label), ["Color", "L", "R", "G", "B", "Ha", "OIII", "SII", "Blend"]);
  const color = tabs[0];
  assert.equal(color.summary, "15 subs · 45m");
  assert.equal(color.rigs, 4);
  const sii = tabs.find((t) => t.key === "SII")!;
  assert.ok(sii.empty);
  assert.equal(sii.emptyText, "No subs yet for the SII filter.");
  assert.equal(tabs.find((t) => t.key === "Ha")!.summary, "12 subs · 1h 00m");
  assert.equal(tabs.at(-1)!.empty, false);
  assert.equal(defaultTab(tabs, "color"), "color");
});

test("blend tab is empty without Ha", () => {
  const tabs = buildTabs([{ channel: "color", subs: 3, exposure_s: 180 }]);
  const blend = tabs.at(-1)!;
  assert.ok(blend.empty);
  assert.match(blend.emptyText, /No Ha subs yet/);
  assert.equal(buildTabs(null).length, CHANNELS.length + 1);
  assert.equal(defaultTab(buildTabs([{ channel: "L", subs: 2, exposure_s: 240 }])), "L");
});

test("integration time formatting", () => {
  assert.equal(formatIntegration(0), "0m");
  assert.equal(formatIntegration(2700), "45m");
  assert.equal(formatIntegration(3900), "1h 05m");
  assert.equal(formatIntegration(36000), "10h 00m");
});

test("blend settings and request body", () => {
  assert.deepEqual(defaultBlend("R"), { target: "R", strength: 50, mode: "screen" });
  assert.deepEqual(defaultBlend("L"), { target: "L", strength: 50, mode: "lighten" });
  assert.equal(clampStrength(-4), 0);
  assert.equal(clampStrength(103), 100);
  assert.equal(clampStrength(62), 60);
  assert.deepEqual(blendBody({ target: "L", strength: 40, mode: "add" }), { target: "L", strength: 0.4, mode: "add" });
  // a mode from the other target falls back to that target's default
  assert.deepEqual(blendBody({ target: "R", strength: 100, mode: "lighten" }), { target: "R", strength: 1, mode: "screen" });
  assert.deepEqual(BLEND_MODES.R.map((m) => m.key), ["screen", "max", "add"]);
});

test("per-pixel blend math matches the engine", () => {
  assert.equal(blendValue(0.2, 0.9, 0, "max"), 0.2);
  assert.equal(blendValue(0.2, 0.9, 1, "max"), 0.9);
  assert.ok(Math.abs(blendValue(0.2, 0.5, 1, "screen") - 0.6) < 1e-12);
  assert.ok(Math.abs(blendValue(0.2, 0.5, 0.5, "add") - 0.45) < 1e-12);
  assert.equal(blendValue(0.7, 0.1, 1, "lighten"), 0.7);
  assert.throws(() => blendValue(0.1, 0.1, 1, "multiply"));
});

test("filter accents are distinct (Ha crimson, OIII cyan-blue)", () => {
  const colors = Object.entries(TAB_ACCENT).filter(([k]) => k !== "blend").map(([, v]) => v.toLowerCase());
  assert.equal(new Set(colors).size, colors.length);
  assert.equal(TAB_ACCENT.Ha, "#D21F6E");
  assert.equal(TAB_ACCENT.OIII, "#1FC8F0");
  assert.notEqual(TAB_ACCENT.Ha, TAB_ACCENT.R);
});

test("blend actions and file names", () => {
  assert.equal(blendSaveLabel("R"), "Save as HaRGB");
  assert.equal(blendSaveLabel("L"), "Save as Ha-L RGB");
  assert.deepEqual(BLEND_MODES.L.map((m) => m.label), ["Lighten", "Weighted", "Screen"]);
  assert.equal(masterFileName("M42 · Penobscot", "Ha"), "M42_Penobscot_Ha_master.fits");
  assert.equal(masterFileName("M42", "color"), "M42_Color_master.fits");
  assert.equal(masterFileName("M42", "blend", "R"), "M42_HaRGB.fits");
  assert.equal(masterFileName("", "blend", "L"), "master_Ha-L_RGB.fits");
});
