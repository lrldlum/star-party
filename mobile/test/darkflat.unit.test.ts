// Flat darks (lights + flats + flat darks, no darks, no bias): found on the ASIAIR, uploaded as frame_type=darkflat.
// The ASIAIR app has no flat-dark frame type: they are shot as Bias (or Dark) frames at the flats' exposure.
import { test } from "node:test";
import assert from "node:assert/strict";
import { calibrationKindOf, frameTypeOfPath, isLightPath, sameExposure, tagFlatDarks, CALIBRATION_ROOTS } from "../src/asiair/names";
import type { RemoteSub } from "../src/asiair/listing";
import { calibrationPlan, summaryLines, emptyChoices } from "../src/asiair/wizard";
import { calibrationLine } from "../src/asiair/job";
import { interleavePlan } from "../src/asiair/pipeline";
import { httpSender, MemoryQueueStore, UploadQueue } from "../src/asiair/uploadQueue";
import { parseAsiairName, nightOf } from "../src/asiair/names";

const T0 = Date.UTC(2026, 10, 24, 1, 0, 0);
const f = (path: string, frameType: string, at = T0): RemoteSub => {
  const name = path.split("/").pop()!;
  const meta = parseAsiairName(name);
  return { share: "EMMC Images", root: path.split("/").slice(0, 2).join("/"), target: `Calibration ${frameType}`, path, name,
    size: 2880 * 10, mtime: at, capturedAt: meta.capturedAt ?? at, night: nightOf(meta.capturedAt ?? at), meta, frameType: frameType as any };
};
// ASIAIR 2600MC names (custom file name on): exposure, bin, camera, gain, time, temperature, index
const FLAT = (i: number) => `Autorun/Flat/Flat_60.0ms_Bin1_2600MC_gain100_20261123-201500_-10.0C_000${i}.fit`;
const FD_AS_BIAS = (i: number) => `Autorun/Bias/Bias_60.0ms_Bin1_2600MC_gain100_20261123-202000_-10.0C_000${i}.fit`;
const REAL_BIAS = (i: number) => `Autorun/Bias/Bias_0.032ms_Bin1_2600MC_gain100_20261101-190000_-10.0C_000${i}.fit`;
const FD_AS_DARK = (i: number) => `Autorun/Dark/Dark_60.0ms_Bin1_2600MC_gain100_20261123-202500_-10.0C_000${i}.fit`;
const LIGHT_DARK = (i: number) => `Autorun/Dark/Dark_180.0s_Bin1_2600MC_gain100_20261120-030000_-10.0C_000${i}.fit`;

test("darkflat is a frame type with its own (member-made) folders", () => {
  assert.ok(CALIBRATION_ROOTS.darkflat.includes("Autorun/DarkFlat"));
  const ft: import("../src/asiair/names").FrameType = "darkflat";
  assert.equal(ft, "darkflat");
});

test("named flat darks are darkflat wherever they sit, and never lights", () => {
  for (const p of ["Autorun/DarkFlat/DarkFlat_0001.fit", "Autorun/Flat/DarkFlat_60.0ms_Bin1_gain100_0001.fit",
    "Autorun/Dark/Dark_Flat_0001.fits", "Autorun/Bias/FlatDark_0001.fit", "Autorun/Flat/Flat-Dark_0001.fit",
    "Autorun/Bias/Dark Flats/Bias_60.0ms_0001.fit", "Plan/FlatDarks/x_0001.fit"]) {
    assert.equal(calibrationKindOf(p), "darkflat", p);
    assert.equal(isLightPath(p), false, p);
    assert.equal(frameTypeOfPath(p), "darkflat", p);
  }
  // not flat darks
  assert.equal(calibrationKindOf(FLAT(1)), "flat");
  assert.equal(calibrationKindOf("Autorun/Dark/Dark_300.0s_Bin1_0001.fit"), "dark");
  assert.equal(calibrationKindOf("Autorun/Flat/Flat_Darkroom_0001.fit"), "flat");
});

test("ASIAIR flat darks shot as Bias or Dark at the flats' exposure are tagged darkflat", () => {
  const files = [f(FLAT(1), "flat"), f(FLAT(2), "flat"), f(FD_AS_BIAS(1), "bias"), f(FD_AS_BIAS(2), "bias"),
    f(REAL_BIAS(1), "bias"), f(FD_AS_DARK(1), "dark"), f(LIGHT_DARK(1), "dark")];
  const { files: out, flatDarks } = tagFlatDarks(files, [180]);
  const typeOf = (p: string) => out.find((x) => x.path === p)!.frameType;
  assert.equal(typeOf(FD_AS_BIAS(1)), "darkflat");
  assert.equal(typeOf(FD_AS_BIAS(2)), "darkflat");
  assert.equal(typeOf(FD_AS_DARK(1)), "darkflat");
  assert.equal(typeOf(REAL_BIAS(1)), "bias"); // 0.032 ms is not the flats' 60 ms
  assert.equal(typeOf(LIGHT_DARK(1)), "dark");
  assert.deepEqual([...flatDarks].sort(), [FD_AS_BIAS(1), FD_AS_BIAS(2), FD_AS_DARK(1)].sort());
  // the re-queue path keeps the type
  assert.equal(frameTypeOfPath(FD_AS_BIAS(1), flatDarks), "darkflat");
  assert.equal(frameTypeOfPath(REAL_BIAS(1), flatDarks), "bias");
});

test("tagFlatDarks: other gain, other binning, another night or a light's exposure are not flat darks", () => {
  const flats = [f(FLAT(1), "flat")];
  const other = [
    f("Autorun/Bias/Bias_60.0ms_Bin1_2600MC_gain0_20261123-202000_-10.0C_0001.fit", "bias"),
    f("Autorun/Bias/Bias_60.0ms_Bin2_2600MC_gain100_20261123-202000_-10.0C_0002.fit", "bias"),
    f("Autorun/Bias/Bias_60.0ms_Bin1_2600MC_gain100_20261110-202000_-10.0C_0003.fit", "bias"),
  ];
  const { flatDarks } = tagFlatDarks([...flats, ...other]);
  assert.equal(flatDarks.size, 0);
  // a 5 s dark that matches 5 s lights stays a dark even if the flats were 5 s too
  const f5 = f("Autorun/Flat/Flat_5.0s_Bin1_2600MC_gain100_20261123-201500_-10.0C_0001.fit", "flat");
  const d5 = f("Autorun/Dark/Dark_5.0s_Bin1_2600MC_gain100_20261123-202000_-10.0C_0001.fit", "dark");
  // listing tags it; the plan gives it back to the darks when the PICKED lights are 5 s (QA P3-D)
  const tagged = tagFlatDarks([f5, d5]).files;
  const cal = { flat: [tagged[0]], dark: [], bias: [], darkflat: [tagged[1]] };
  const l5 = f("Autorun/Light/M31/Light_M31_5.0s_Bin1_2600MC_gain100_20261124-010000_-10.0C_0001.fit", "light");
  const l120 = f("Autorun/Light/M31/Light_M31_120.0s_Bin1_2600MC_gain100_20261124-010000_-10.0C_0001.fit", "light");
  const p5 = calibrationPlan(cal, [l5], { flats: true, darks: true });
  assert.deepEqual([p5.darkflat.length, p5.dark.map((d) => d.frameType)], [0, ["dark"]]);
  const p120 = calibrationPlan(cal, [l120], { flats: true, darks: true });
  assert.deepEqual([p120.darkflat.length, p120.dark.length], [1, 0]);
});

test("sameExposure: 0.5 % or 0.5 ms", () => {
  assert.ok(sameExposure(0.06, 0.0604));
  assert.ok(!sameExposure(0.06, 0.07));
  assert.ok(sameExposure(2.0, 2.009));
  assert.ok(!sameExposure(2.0, 2.02));
  assert.ok(!sameExposure(undefined, 2));
});

test("calibrationPlan: flat darks go with the flats (Upload flats?), matched to the flats' exposure", () => {
  const cal = { flat: [f(FLAT(1), "flat"), f(FLAT(2), "flat")], dark: [], bias: [],
    darkflat: [f(FD_AS_BIAS(1), "darkflat"), f(FD_AS_BIAS(2), "darkflat"),
      f("Autorun/Bias/Bias_2.0s_Bin1_2600MC_gain100_20261123-202000_-10.0C_0009.fit", "darkflat")] };
  const lights = [f("Autorun/Light/M31/Light_M31_180.0s_Bin1_2600MC_gain100_20261124-010000_-10.0C_0001.fit", "light")];
  const plan = calibrationPlan(cal, lights, { flats: true, darks: false });
  assert.deepEqual(plan.darkflat.map((x) => x.path).sort(), [FD_AS_BIAS(1), FD_AS_BIAS(2)].sort());
  assert.equal(plan.files.filter((x) => x.frameType === "darkflat").length, 2);
  assert.equal(plan.counts.darkFlatCount, 2);
  assert.equal(calibrationPlan(cal, lights, { flats: false, darks: true }).darkflat.length, 0);
  const lines = summaryLines({ ...emptyChoices, flats: true, darks: false }, { sources: [], ...plan.counts });
  assert.ok(lines.includes("Flats: yes (2 + 2 flat darks)"), lines.join("|"));
});

test("upload order puts a flat dark after each flat; banner names flat darks", () => {
  const L = Array.from({ length: 6 }, (_, i) => ({ frameType: "light", n: i }));
  const C = (t: string, n: number) => Array.from({ length: n }, (_, i) => ({ frameType: t, n: i }));
  const plan = interleavePlan(L, [...C("flat", 2), ...C("darkflat", 2)]);
  const order = plan.flatMap((b) => b.files.filter((x) => x.frameType !== "light").map((x) => x.frameType));
  assert.deepEqual(order, ["flat", "darkflat", "flat", "darkflat"]);
  assert.equal(calibrationLine({ planned: { flat: 5, darkflat: 5 }, done: { flat: 5, darkflat: 1 } }),
    "Calibrating with 5 flats + 1 flat dark (more coming)");
  assert.equal(calibrationLine({ planned: { flat: 1, darkflat: 2 }, done: { flat: 1, darkflat: 2 } }), "Calibrated with 1 flat + 2 flat darks");
});

test("a darkflat upload is sent with frame_type=darkflat (live-party calibration upload)", async () => {
  const forms: Record<string, string>[] = [];
  const fetchImpl = (async (_url: string, init: any) => {
    const f: Record<string, string> = {};
    for (const [k, v] of (init.body as FormData).entries()) if (typeof v === "string") f[k] = v;
    forms.push(f);
    return new Response(JSON.stringify({ sub: { id: "cal-darkflat-1", status: "calibration" } }), { status: 200 });
  }) as unknown as typeof fetch;
  const q = new UploadQueue(new MemoryQueueStore(), httpSender({ baseUrl: () => "http://api", filePart: () => new Blob([new Uint8Array(4)]), fetchImpl }));
  await q.init();
  await q.enqueue({ sourceKey: "fd1", localPath: "/p/fd", filename: "Bias_60.0ms_0001.fit", stackId: "s", rig: "asiair", frameType: "darkflat" });
  assert.equal(q.items[0].frameType, "darkflat");
  assert.equal((await q.pump()).uploaded, 1);
  assert.equal(forms[0].frame_type, "darkflat");
});
