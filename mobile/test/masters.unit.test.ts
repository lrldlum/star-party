// Unit tests for per-filter master tabs and Ha blend settings (pure TS).
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  BLEND_MODES, CHANNELS, COMBINE_SAVE_LABEL, TAB_ACCENT, autoBeforeKind, autoChips, autoComparedText, autoMockLine, bandText, blendTargetText,
  chipText, paletteBody, scoreBand, blendSources, combineBody, combineDisabledText, defaultCombine,
  missingRgb, productName, tweakFromAuto, blendBody, blendSaveLabel, masterFileName, blendValue, buildTabs, clampStrength, classifySub, defaultBlend, defaultTab,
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

test("tabs are always Color, L, R, G, B, Ha, OIII, SII, RGB, Blend with empty states", () => {
  const tabs = buildTabs([
    { channel: "color", subs: 15, exposure_s: 2700, members: ["Justin", "Ada", "Bao", "Cy"] },
    { channel: "Ha", subs: 12, exposure_s: 3600, members: ["Ada"] },
  ]);
  assert.deepEqual(tabs.map((t) => t.label), ["Color", "L", "R", "G", "B", "Ha", "OIII", "SII", "RGB", "Blend"]);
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

test("blend tab is empty without any narrowband", () => {
  const tabs = buildTabs([{ channel: "color", subs: 3, exposure_s: 180 }]);
  const blend = tabs.at(-1)!;
  assert.ok(blend.empty);
  assert.match(blend.emptyText, /No narrowband subs yet/);
  assert.equal(buildTabs(null).length, CHANNELS.length + 2);
  const oiiiOnly = buildTabs([{ channel: "color", subs: 3, exposure_s: 180 }, { channel: "OIII", subs: 8, exposure_s: 2400 }]);
  assert.equal(oiiiOnly.at(-1)!.empty, false);
  assert.equal(oiiiOnly.at(-1)!.summary, "OIII · 40m");
  assert.equal(defaultTab(buildTabs([{ channel: "L", subs: 2, exposure_s: 240 }])), "L");
});

test("integration time formatting", () => {
  assert.equal(formatIntegration(0), "0m");
  assert.equal(formatIntegration(2700), "45m");
  assert.equal(formatIntegration(3900), "1h 05m");
  assert.equal(formatIntegration(36000), "10h 00m");
});

test("blend settings and request body", () => {
  assert.deepEqual(defaultBlend("R"), { source: "Ha", target: "R", strength: 50, mode: "screen" });
  assert.deepEqual(defaultBlend("L"), { source: "Ha", target: "L", strength: 50, mode: "lighten" });
  assert.deepEqual(defaultBlend("G", "OIII"), { source: "OIII", target: "G", strength: 50, mode: "screen" });
  assert.equal(clampStrength(-4), 0);
  assert.equal(clampStrength(103), 100);
  assert.equal(clampStrength(62), 60);
  assert.deepEqual(blendBody({ source: "Ha", target: "L", strength: 40, mode: "add" }), { source: "Ha", target: "L", strength: 0.4, mode: "add" });
  // a mode from the other target falls back to that target's default
  assert.deepEqual(blendBody({ source: "OIII", target: "B", strength: 100, mode: "lighten" }), { source: "OIII", target: "B", strength: 1, mode: "screen" });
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
  const colors = Object.entries(TAB_ACCENT).filter(([k]) => k !== "blend" && k !== "rgb").map(([, v]) => v.toLowerCase());
  assert.equal(new Set(colors).size, colors.length);
  assert.equal(TAB_ACCENT.Ha, "#D21F6E");
  assert.equal(TAB_ACCENT.OIII, "#1FC8F0");
  assert.notEqual(TAB_ACCENT.Ha, TAB_ACCENT.R);
});

test("blend actions and file names", () => {
  assert.equal(blendSaveLabel("R"), "Save as HaRGB");
  assert.equal(blendSaveLabel("L"), "Save as HaLRGB");
  assert.equal(blendSaveLabel("G", "OIII"), "Save as RGB + OIII");
  assert.equal(blendSaveLabel("R", "SII"), "Save as RGB + SII");
  assert.equal(blendTargetText("G"), "Into green of the Color master");
  assert.equal(blendTargetText("L"), "Into luminance of the Color master");
  assert.equal(COMBINE_SAVE_LABEL, "Save as Color + RGB");
  assert.equal(productName("OIII", "G"), "RGB+OIII→G"); // file names keep the target
  assert.equal(productName("OIII", "L"), "OIIILRGB");
  assert.deepEqual(BLEND_MODES.L.map((m) => m.label), ["Lighten", "Weighted", "Screen"]);
  assert.equal(masterFileName("M42 · Penobscot", "Ha"), "M42_Penobscot_Ha_master.fits");
  assert.equal(masterFileName("M42", "color"), "M42_Color_master.fits");
  assert.equal(masterFileName("M42", "blend", "R"), "M42_HaRGB.fits");
  assert.equal(masterFileName("", "blend", "L"), "master_HaLRGB.fits");
  assert.equal(masterFileName("M42", "blend", "G", "OIII"), "M42_RGB+OIII-to-G.fits");
  assert.equal(masterFileName("M42", "rgb"), "M42_OSC+RGB.fits");
  assert.equal(masterFileName("M42", "auto", "R", "Ha", "HOO"), "M42_HOO.fits");
  assert.equal(masterFileName("M42", "palette", "R", "Ha", "Foraxx"), "M42_Foraxx.fits");
});

test("RGB combine: disabled state names the missing channel", () => {
  const rows = [{ channel: "R", subs: 10, exposure_s: 1800 }, { channel: "G", subs: 10, exposure_s: 1800 }];
  const tabs = buildTabs(rows);
  assert.deepEqual(missingRgb(tabs), ["B"]);
  const rgb = tabs.find((t) => t.key === "rgb")!;
  assert.ok(rgb.empty);
  assert.equal(rgb.summary, "Missing B");
  assert.equal(rgb.emptyText, "RGB combine needs a B master. No B subs yet.");
  assert.equal(combineDisabledText(["G", "B"]), "RGB combine needs G and B masters. No G and B subs yet.");
  const full = buildTabs([...rows, { channel: "B", subs: 9, exposure_s: 1620 }]).find((t) => t.key === "rgb")!;
  assert.equal(full.empty, false);
  assert.equal(full.summary, "29 subs · 1h 27m");
  assert.deepEqual(combineBody({ ...defaultCombine(), weights: [1, 1.234, 9], strength: 72, mode: "x" }),
    { weights: [1, 1.23, 4], strength: 0.7, mode: "average" });
});

test("SII shows as a blend source but disabled when empty", () => {
  const tabs = buildTabs([{ channel: "color", subs: 3, exposure_s: 180 }, { channel: "Ha", subs: 2, exposure_s: 600 },
    { channel: "OIII", subs: 2, exposure_s: 600 }]);
  assert.deepEqual(blendSources(tabs), [{ key: "Ha", enabled: true }, { key: "OIII", enabled: true },
    { key: "SII", enabled: false, reason: "No SII subs yet" }]);
});

test("Auto card: band first, number secondary, mock line", () => {
  assert.equal(autoComparedText({ compared: 3, target: "M42", provider: "fixture", score: 64 }), "64/100 · vs 3 images of M42");
  assert.equal(autoComparedText({ compared: 0, target: "M1", provider: "astrobin", score: 0 }), "No reference images of M1 found");
  assert.equal(autoMockLine("fixture"), "Mock comparison · AstroBin images never stored");
  assert.deepEqual([scoreBand(64), scoreBand(60), scoreBand(41), scoreBand(39), scoreBand(null)], ["Good", "Good", "Close", "Weak", "None"]);
  assert.equal(bandText("Good"), "Good match");
});

test("Auto chips centre the recommended variant", () => {
  const c = (scale: number, score: number) => ({ recipe: "HaRGB", label: `HaRGB · scale ${scale}`, params: { scale }, score });
  const cands = [c(0.5, 30), c(0.7, 45), c(1.0, 58), c(1.4, 64), c(2.0, 55), c(2.8, 40)];
  const { chips, pick } = autoChips({ candidates: cands, best: 3 });
  assert.deepEqual(chips.map((x) => x.params.scale), [1.0, 1.4, 2.0]);
  assert.equal(pick, 1);
  assert.equal(autoChips({ candidates: cands }).pick, 1); // best inferred from scores
  assert.equal(chipText(cands[3]), "Ha ×1.40");
  assert.equal(chipText({ recipe: "HOO", label: "", params: { palette: "HOO", ha_in_green: 0.2 }, score: 70 }), "Ha 20% in G");
});

test("Tweak pre-fills Manual, including palettes", () => {
  assert.deepEqual(tweakFromAuto({ recipe: "HaRGB", params: { scale: 0.7 } }),
    { kind: "blend", blend: { source: "Ha", target: "R", strength: 50, mode: BLEND_MODES.R[0].key } });
  assert.deepEqual(tweakFromAuto({ recipe: "HaLRGB", params: { scale: 2.8 } }),
    { kind: "blend", blend: { source: "Ha", target: "L", strength: 100, mode: "lighten" } });
  assert.deepEqual(tweakFromAuto({ recipe: "RGB+OIII", params: { scale: 1.4 } }),
    { kind: "blend", blend: { source: "OIII", target: "G", strength: 100, mode: BLEND_MODES.G[0].key } });
  assert.deepEqual(tweakFromAuto({ recipe: "HOO", params: { palette: "HOO", ha_in_green: 0.2 } }),
    { kind: "palette", palette: { palette: "HOO", haInGreen: 20 } });
  assert.deepEqual(tweakFromAuto({ recipe: "Foraxx", params: { palette: "Foraxx", dynamic: true } }),
    { kind: "palette", palette: { palette: "Foraxx", haInGreen: 0 } });
  assert.deepEqual(paletteBody({ palette: "HOO", haInGreen: 73 }), { name: "HOO", ha_in_green: 0.5 });
});

test("Auto Before: base render for line blends, raw master for palettes", () => {
  assert.equal(autoBeforeKind("HaRGB", true), "base");
  assert.equal(autoBeforeKind("HaLRGB", false), "base");
  assert.equal(autoBeforeKind("HOO", false), "Ha");
  assert.equal(autoBeforeKind("Foraxx", true), "color");
});
