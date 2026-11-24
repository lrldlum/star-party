// QA edge cases for ASIAIR flat-dark tagging and picking (review of rig-features 581ad03), Nov 24 2026.
import { test } from "node:test";
import assert from "node:assert/strict";
import { tagFlatDarks, parseAsiairName, nightOf } from "../src/asiair/names";
import type { RemoteSub } from "../src/asiair/listing";
import { calibrationPlan } from "../src/asiair/wizard";

const f = (path: string, frameType: string): RemoteSub => {
  const name = path.split("/").pop()!;
  const meta = parseAsiairName(name);
  const at = meta.capturedAt ?? Date.UTC(2026, 10, 24);
  return { share: "EMMC Images", root: path.split("/").slice(0, 2).join("/"), target: `Calibration ${frameType}`, path, name,
    size: 28800, mtime: at, capturedAt: at, night: nightOf(at), meta, frameType: frameType as any };
};
const LIGHT = f("Autorun/Light/M31/Light_M31_180.0s_Bin1_2600MC_gain100_20261124-010000_-10.0C_0001.fit", "light");

test("M1 (threshold 2, no match): flat darks at another exposure are NOT uploaded for 60 ms flats", () => {
  const cal = { flat: [f("Autorun/Flat/Flat_60.0ms_Bin1_2600MC_gain100_20261123-201500_-10.0C_0001.fit", "flat")], dark: [], bias: [],
    darkflat: [f("Autorun/Bias/Bias_2.0s_Bin1_2600MC_gain100_20261123-202000_-10.0C_0001.fit", "darkflat"),
      f("Autorun/Bias/Bias_2.0s_Bin1_2600MC_gain0_20261123-202000_-10.0C_0002.fit", "darkflat")] };
  const plan = calibrationPlan(cal, [LIGHT], { flats: true, darks: false });
  assert.deepEqual(plan.darkflat.map((x) => x.name), []);
});

test("M2 (threshold 3, short flats): a real minimum-exposure bias shot the same night stays a bias", () => {
  const files = [f("Autorun/Flat/Flat_0.3ms_Bin1_2600MC_gain100_20261123-201500_-10.0C_0001.fit", "flat"),
    f("Autorun/Bias/Bias_0.032ms_Bin1_2600MC_gain100_20261123-203000_-10.0C_0001.fit", "bias")];
  const { files: out } = tagFlatDarks(files, [180]);
  assert.equal(out[1].frameType, "bias");
});

test("M3 (threshold 3, multi-night): cooled flat darks at the same set-point 30 h after the flats are flat darks", () => {
  const files = [f("Autorun/Flat/Flat_2.5s_Bin1_2600MC_gain100_20261123-060000_-10.0C_0001.fit", "flat"),
    f("Autorun/Bias/Bias_2.5s_Bin1_2600MC_gain100_20261124-120000_-10.0C_0001.fit", "bias")];
  const { files: out } = tagFlatDarks(files, [180]);
  assert.equal(out[1].frameType, "darkflat");
});

test("M4 (threshold 3, uncooled): a 3 s flat dark 13 C colder than the flats is not silently a flat dark", () => {
  const files = [f("Autorun/Flat/Flat_3.0s_Bin1_585MC_gain100_20261123-180000_18.0C_0001.fit", "flat"),
    f("Autorun/Bias/Bias_3.0s_Bin1_585MC_gain100_20261124-020000_5.0C_0001.fit", "bias")];
  const { files: out } = tagFlatDarks(files, [60]);
  assert.notEqual(out[1].frameType, "darkflat");
});

test("M5 (info): a 2 s light anywhere on the card blocks 2 s Dark_ flat darks for tonight's 2 s flats", () => {
  const files = [f("Autorun/Flat/Flat_2.0s_Bin1_2600MC_gain100_20261123-201500_-10.0C_0001.fit", "flat"),
    f("Autorun/Dark/Dark_2.0s_Bin1_2600MC_gain100_20261123-202000_-10.0C_0001.fit", "dark")];
  // controller passes the exposures of EVERY light on every share (controller.ts:537), not the picked lights
  const { files: out } = tagFlatDarks(files, [180, 2.0]);
  assert.equal(out[1].frameType, "darkflat");
});

test("M6 (info): when a Bias_ and a Dark_ both match the flats, both become flat darks (no winner, one master)", () => {
  const files = [f("Autorun/Flat/Flat_60.0ms_Bin1_2600MC_gain100_20261123-201500_-10.0C_0001.fit", "flat"),
    f("Autorun/Bias/Bias_60.0ms_Bin1_2600MC_gain100_20261123-202000_-10.0C_0001.fit", "bias"),
    f("Autorun/Dark/Dark_60.0ms_Bin1_2600MC_gain100_20261123-202500_-10.0C_0001.fit", "dark")];
  const { flatDarks } = tagFlatDarks(files, [180]);
  assert.equal(flatDarks.size, 2);
});
