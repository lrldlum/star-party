// QA 263bb4b P2-2: on a slow, flaky ASIAIR link calibration is interleaved with the lights so the first calibrated
// stack comes minutes in (was 36 min lights-first); the banner says what the Live view is calibrated with.
import { test } from "node:test";
import assert from "node:assert/strict";
import { interleavePlan, runAdaptive, shouldInterleave } from "../src/asiair/pipeline";
import { calibrationLine, jobProgress, type UploadJob } from "../src/asiair/job";
import { MemoryQueueStore, UploadQueue } from "../src/asiair/uploadQueue";

const MB = 1e6;
const L = (n: number) => Array.from({ length: n }, (_, i) => ({ n: `L${i + 1}`, frameType: "light", size: 52 * MB }));
const C = (t: string, n: number) => Array.from({ length: n }, (_, i) => ({ n: `${t[0].toUpperCase()}${i + 1}`, frameType: t, size: 52 * MB }));

test("shouldInterleave: only when the rest of the lights would keep calibration waiting for minutes on a slow link", () => {
  const rest = { lightBytesLeft: 11 * 52 * MB, calFiles: 6 };
  assert.equal(shouldInterleave({ ...rest, readMbps: 0.7 }), true); // flaky SMB: 817 s of lights
  assert.equal(shouldInterleave({ ...rest, readMbps: 8 }), false); // fast link: lights first
  assert.equal(shouldInterleave({ ...rest, readMbps: 1.9, lightBytesLeft: 2 * 52 * MB }), false); // 55 s left
  assert.equal(shouldInterleave({ ...rest, readMbps: null }), false);
  assert.equal(shouldInterleave({ ...rest, readMbps: 0.7, calFiles: 0 }), false);
});

test("interleavePlan: 1 dark + 1 flat, then one calibration frame per 3 lights (dark/flat alternating), bias last", () => {
  const plan = interleavePlan(L(11).slice(1), [...C("bias", 2), ...C("dark", 2), ...C("flat", 2)]);
  const s = plan.map((b) => `${b.phase === "lights" ? "L" : "C"}:${b.files.map((f) => f.n).join(",")}`);
  assert.deepEqual(s, ["C:D1,F1", "L:L2,L3,L4", "C:D2", "L:L5,L6,L7", "C:F2", "L:L8,L9,L10", "C:B1", "L:L11", "C:B2"]);
  // no lights left: the rest of the calibration in one go
  assert.deepEqual(interleavePlan([], [...C("dark", 3), ...C("bias", 1)]).map((b) => b.files.length), [1, 3]);
  // flats only
  assert.deepEqual(interleavePlan(L(4), C("flat", 2)).map((b) => b.files.map((f) => f.n).join(",")), ["F1", "L1,L2,L3", "F2", "L4"]);
});

test("runAdaptive: first light alone, then the plan; lights batches are not drained (queue keeps pumping)", async () => {
  const log: string[] = [];
  const steps = {
    copy: async (subs: any[], phase: string) => { log.push(`copy:${phase}:${subs.map((s) => s.n).join(",")}`); return true; },
    drain: async (phase: string) => { log.push(`drain:${phase}`); },
  };
  let seen: any = null;
  const ok = await runAdaptive([...C("dark", 2), ...L(4), ...C("flat", 1)], { ...steps, decide: (r) => { seen = r; return true; } });
  assert.equal(ok, true);
  assert.equal(seen.lights.length, 3);
  assert.deepEqual(log, ["copy:lights:L1", "copy:calibration:D1,F1", "copy:lights:L2,L3,L4", "copy:calibration:D2", "drain:calibration"]);
  log.length = 0;
  await runAdaptive([...C("dark", 1), ...L(3)], { ...steps, decide: () => false }); // fast link: lights first as before
  assert.deepEqual(log, ["copy:lights:L1", "copy:lights:L2,L3", "drain:lights", "copy:calibration:D1", "drain:calibration"]);
  log.length = 0;
  const stopped = await runAdaptive([...C("dark", 1), ...L(3)], { ...steps, copy: async (s, p) => (log.push(p), false), decide: () => true });
  assert.equal(stopped, false);
  assert.deepEqual(log, ["lights"]);
});

test("calibrationLine: what the Live view is calibrated with, and whether more is coming", () => {
  assert.equal(calibrationLine({ planned: { dark: 5, flat: 5, bias: 5 }, done: { dark: 1, flat: 1 } }), "Calibrating with 1 dark + 1 flat (more coming)");
  assert.equal(calibrationLine({ planned: { dark: 2, flat: 2, bias: 2 }, done: { dark: 2, flat: 2, bias: 2 } }), "Calibrated with 2 darks + 2 flats + 2 biases");
  assert.equal(calibrationLine({ planned: { dark: 2 }, done: {} }), "Not calibrated yet (calibration frames coming)");
  assert.equal(calibrationLine({ planned: {}, done: {}, reused: ["dark", "bias"] }), "Calibrated with your saved master dark + bias");
  assert.equal(calibrationLine({ planned: { flat: 3 }, done: { flat: 1 }, reused: ["dark", "bias"] }), "Calibrating with your saved master dark + bias + 1 flat (more coming)");
  assert.equal(calibrationLine({ planned: {}, done: {} }), null);
});

test("jobProgress carries the calibration line from the job's files and the queue", () => {
  const job: UploadJob = {
    id: "j", partyId: "p", stackId: "s", stackName: null, phase: "uploading", startedAt: 0, copied: [], copyFailed: [],
    files: [{ key: "l1", name: "L1", frameType: "light" }, { key: "d1", name: "D1", frameType: "dark" }, { key: "d2", name: "D2", frameType: "dark" },
      { key: "f1", name: "F1", frameType: "flat" }],
    reusedCalibration: ["bias"],
  };
  const items: any[] = [{ sourceKey: "d1", stackId: "s", state: "done" }, { sourceKey: "f1", stackId: "s", state: "done" }, { sourceKey: "d2", stackId: "s", state: "uploading" }];
  assert.equal(jobProgress(job, items)!.calibration, "Calibrating with your saved master bias + 1 dark + 1 flat (more coming)");
});

test("queue: while interleaving, calibration goes beside a light stream instead of waiting for it", async () => {
  const sent: string[] = [];
  let interleaving = false;
  const q = new UploadQueue(new MemoryQueueStore(), async (i) => { sent.push(i.filename); return { status: 200, body: { sub: { id: i.id, status: "calibration" } } }; },
    { holdUploads: () => true, calibrationBesideStream: () => interleaving } as any);
  await q.init();
  await q.enqueue({ sourceKey: "d1", localPath: "/d1", filename: "D1.fit", stackId: "s", frameType: "dark" } as any);
  await q.enqueue({ sourceKey: "l2", localPath: "/l2", filename: "L2.fit", stackId: "s" });
  await q.pump();
  assert.deepEqual(sent, []); // lights-first: everything waits for the stream
  interleaving = true;
  await q.pump();
  assert.deepEqual(sent, ["D1.fit"]); // the light still waits (one light stream at a time)
  q.stop();
});
