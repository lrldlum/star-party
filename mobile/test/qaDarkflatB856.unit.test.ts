// QA re-review of rig-features b856fcc: phone-side flat-dark edge cases.
import { test } from "node:test";
import assert from "node:assert/strict";
import { tagFlatDarks, parseAsiairName, nightOf, flatDarkMismatch } from "../src/asiair/names";
import type { RemoteSub } from "../src/asiair/listing";
import { calibrationPlan } from "../src/asiair/wizard";

const f = (path: string, frameType: string): RemoteSub => {
  const name = path.split("/").pop()!;
  const meta = parseAsiairName(name);
  const at = meta.capturedAt ?? Date.UTC(2026, 10, 24);
  return { share: "EMMC Images", root: path.split("/").slice(0, 2).join("/"), target: `Calibration ${frameType}`, path, name,
    size: 28800, mtime: at, capturedAt: at, night: nightOf(at), meta, frameType: frameType as any };
};

test("R3 (pre-existing): 5 s lights + 5 s flats + 5 s Dark_, darks OFF: the 5 s darks still calibrate the flats", () => {
  const files = [f("Autorun/Flat/Flat_5.0s_Bin1_2600MC_gain100_20261123-201500_-10.0C_0001.fit", "flat"),
    f("Autorun/Dark/Dark_5.0s_Bin1_2600MC_gain100_20261123-202000_-10.0C_0001.fit", "dark")];
  const t = tagFlatDarks(files).files;
  const cal = { flat: [t[0]], dark: [], bias: [], darkflat: [t[1]] };
  const l5 = f("Autorun/Light/M31/Light_M31_5.0s_Bin1_2600MC_gain100_20261124-010000_-10.0C_0001.fit", "light");
  const plan = calibrationPlan(cal, [l5], { flats: true, darks: false });
  assert.equal(plan.files.length, 2, plan.files.map((x) => `${x.name}:${x.frameType}`).join(","));
});

test("R4 (info): 4 C apart at 3 s is accepted by the phone (engine side: see test_qa_darkflat_b856 R2)", () => {
  const fl = f("Autorun/Flat/Flat_3.0s_Bin1_585MC_gain100_20261123-180000_18.0C_0001.fit", "flat");
  const d = f("Autorun/Bias/Bias_3.0s_Bin1_585MC_gain100_20261123-190000_14.0C_0001.fit", "bias");
  assert.equal(flatDarkMismatch(fl, d), null);
});
