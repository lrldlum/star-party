// Unit tests: calibration frame detection, wizard step rules, background job progress, frame_type on upload.
import { test } from "node:test";
import assert from "node:assert/strict";
import { calibrationKindOf, isLightPath } from "../src/asiair/names";
import { groupSubs, lightSources, type RemoteSub } from "../src/asiair/listing";
import { CALIBRATION_PER_KIND, canAdvance, emptyChoices, groupsInSources, subsInSources, summaryLines, WIZARD_STEPS } from "../src/asiair/wizard";
import { activityLines, jobProgress, uploadOrder, type UploadJob } from "../src/asiair/job";
import { httpSender, MemoryQueueStore, UploadQueue, type UploadItem } from "../src/asiair/uploadQueue";

const sub = (share: string, root: string, target: string, n: number, frameType?: any): RemoteSub => ({
  share, root, target, path: `${root}/${target}/Light_${target}_${n}.fit`, name: `Light_${target}_${n}.fit`, size: 2880 * 10, mtime: 1000 + n,
  capturedAt: Date.UTC(2026, 10, 21, 23, 0, n), night: "2026-11-21", meta: { exptime: 60 }, frameType,
});

test("calibration frames are recognised by name or folder, and never as lights", () => {
  assert.equal(calibrationKindOf("Autorun/Flat/Flat_1.0s_Bin1_gain100_0001.fit"), "flat");
  assert.equal(calibrationKindOf("Autorun/Dark/Dark_300.0s_Bin1_gain100_-10.0C_0001.fit"), "dark");
  assert.equal(calibrationKindOf("Autorun/Bias/Bias_0.0s_Bin1_gain100_0001.fit"), "bias");
  assert.equal(calibrationKindOf("Plan/Flats/frame_0001.fits"), "flat");
  assert.equal(calibrationKindOf("Autorun/Dark/notes.txt"), null);
  assert.equal(calibrationKindOf("Autorun/DarkFlat/DarkFlat_0001.fit"), "darkflat"); // was null: flat darks were dropped
  assert.equal(isLightPath("Autorun/Flat/Flat_0001.fit"), false);
});

test("location step: one or no source needs no pick; several need one", () => {
  const a = [sub("EMMC Images", "Autorun/Light", "M42", 1), sub("EMMC Images", "Autorun/Light", "M42", 2)];
  const b = [sub("Udisk Images", "Plan/Light", "M31", 1)];
  assert.equal(canAdvance("location", emptyChoices, { connected: true, sources: [] }), true);
  assert.equal(canAdvance("location", emptyChoices, { connected: true, sources: lightSources(a) }), true);
  const both = lightSources([...a, ...b]);
  assert.deepEqual(both.map((s) => [s.key, s.count]), [["EMMC Images|Autorun/Light", 2], ["Udisk Images|Plan/Light", 1]]);
  assert.equal(canAdvance("location", emptyChoices, { connected: true, sources: both }), false);
  const c = { ...emptyChoices, sourceKeys: ["Udisk Images|Plan/Light"] };
  assert.equal(canAdvance("location", c, { connected: true, sources: both }), true);
  assert.deepEqual(subsInSources([...a, ...b], c.sourceKeys).map((s) => s.target), ["M31"]);
  assert.deepEqual(groupsInSources(groupSubs([...a, ...b]), c.sourceKeys).map((g) => g.target), ["M31"]);
});

test("wizard order and gates: connect, yes/no answers, area pick", () => {
  assert.deepEqual(WIZARD_STEPS, ["connect", "location", "area", "subs", "flats", "darks", "confirm", "join"]);
  assert.equal(canAdvance("subs", emptyChoices, { connected: true, sources: [] }), true);
  const ctx = { connected: false, sources: [] };
  assert.equal(canAdvance("connect", emptyChoices, ctx), false);
  assert.equal(canAdvance("connect", emptyChoices, { ...ctx, connected: true }), true);
  assert.equal(canAdvance("flats", emptyChoices, ctx), false);
  assert.equal(canAdvance("flats", { ...emptyChoices, flats: false }, ctx), true);
  assert.equal(canAdvance("darks", { ...emptyChoices, darks: true }, ctx), true);
  assert.equal(canAdvance("area", emptyChoices, ctx), false);
  assert.equal(canAdvance("area", { ...emptyChoices, groupKeys: ["M42|2026-11-21"] }, ctx), true);
  const lines = summaryLines({ ...emptyChoices, flats: true, darks: false }, { sources: [], flatCount: 3, darkCount: 2, biasCount: 1 });
  assert.deepEqual(lines, ["Location: No light folders found yet", "Flats: yes (3)", "Darks and biases: no", "After joining: new subs the ASIAIR saves are uploaded as they appear."]);
});

test("lights go strictly first, then bias, dark, flat; order kept within a type", () => {
  const files = [{ n: "F1", frameType: "flat" }, { n: "L1" }, { n: "D1", frameType: "dark" }, { n: "L2", frameType: "light" }, { n: "B1", frameType: "bias" }, { n: "D2", frameType: "dark" }, { n: "L3" }];
  const out = uploadOrder(files).map((f) => f.n);
  assert.deepEqual(out, ["L1", "L2", "L3", "B1", "D1", "D2", "F1"]);
  const lastLight = Math.max(...out.map((n, i) => (n.startsWith("L") ? i : -1)));
  const firstCal = out.findIndex((n) => !n.startsWith("L"));
  assert.ok(lastLight < firstCal);
});

test("calibration default is 5 per type", () => {
  assert.equal(CALIBRATION_PER_KIND, 5);
  const darks = Array.from({ length: 12 }, (_, i) => sub("ASI", "Autorun", "Dark", i, "dark"));
  const bias = Array.from({ length: 12 }, (_, i) => sub("ASI", "Autorun", "Bias", i, "bias"));
  const out = pickCalibration({ flat: [], dark: darks, bias }, [sub("ASI", "Autorun/Light", "M42", 1)]);
  assert.equal(out.dark.length, 5);
  assert.equal(out.bias.length, 5);
});

test("activity lines show reading vs uploading with MB/s", () => {
  const lines = activityLines({ active: true, current: "Light_2.fit", bytes: 10e6, total: 52e6, mbps: 3.04 }, { name: "Light_1.fit", sent: 26e6, total: 52e6, mbps: 4.5 });
  assert.deepEqual(lines, ["Uploading Light_1.fit · 26/52 MB · 4.5 MB/s", "Reading Light_2.fit from ASIAIR · 10/52 MB · 3.0 MB/s"]);
  assert.deepEqual(activityLines(null, null), []);
  assert.deepEqual(activityLines(null, { name: "L.fit", sent: 52e6, total: 52e6, mbps: 9 }), ["Sent L.fit · the server is stacking it…"]);
});

test("job progress counts copy and upload halves, failures, and finishes", () => {
  const job: UploadJob = { id: "j", partyId: "1", stackId: "s", stackName: null, startedAt: 0, phase: "copying",
    files: ["a", "b", "c", "d"].map((k) => ({ key: k, name: k, frameType: "light" as const })), copied: [], copyFailed: [] };
  const item = (k: string, state: UploadItem["state"]): UploadItem => ({ id: k, sourceKey: k, localPath: k, filename: k, stackId: "s", rig: "asiair", state, attempts: 1, nextAt: 0, addedAt: 0 });
  assert.equal(jobProgress(null, []), null);
  let p = jobProgress(job, [])!;
  assert.equal(p.percent, 0);
  assert.match(p.label, /Copying 0 of 4/);
  p = jobProgress({ ...job, copied: ["a", "b"] }, [item("a", "done"), item("b", "uploading")])!;
  assert.equal(p.percent, 38); // (2 copied + 1 uploaded) / 8
  assert.equal(p.uploaded, 1);
  p = jobProgress({ ...job, phase: "uploading", copied: ["a", "b", "c"], copyFailed: [{ key: "d", detail: "error" }] },
    [item("a", "done"), item("b", "done"), item("c", "failed"), item("x", "done")])!;
  assert.equal(p.uploaded, 2);
  assert.equal(p.failed, 2);
  assert.equal(p.done, true);
  assert.equal(p.percent, 100);
  assert.equal(p.label, "2 of 4 uploaded · 2 failed");
  // Items for another stack never count.
  p = jobProgress({ ...job, phase: "uploading", copied: ["a"] }, [{ ...item("a", "done"), stackId: "other" }])!;
  assert.equal(p.uploaded, 0);
});

test("queue keeps frame type and the sender posts frame_type for calibration only", async () => {
  const forms: Record<string, string>[] = [];
  const fetchImpl = (async (_url: string, init: any) => {
    const f: Record<string, string> = {};
    for (const [k, v] of (init.body as FormData).entries()) if (typeof v === "string") f[k] = v;
    forms.push(f);
    return new Response(JSON.stringify({ sub: { id: "x", status: "accepted" } }), { status: 200 });
  }) as unknown as typeof fetch;
  const send = httpSender({ baseUrl: () => "http://api", filePart: () => new Blob([new Uint8Array(4)]), fetchImpl });
  const q = new UploadQueue(new MemoryQueueStore(), send);
  await q.init();
  await q.enqueue({ sourceKey: "bias1", localPath: "/p/b", filename: "Bias_1.fit", stackId: "s", frameType: "bias", jobId: "j" });
  await q.enqueue({ sourceKey: "light1", localPath: "/p/l", filename: "Light_1.fit", stackId: "s", frameType: "light" });
  assert.equal(q.items[0].frameType, "bias");
  assert.equal(q.items[0].jobId, "j");
  assert.equal(q.items[1].frameType, undefined);
  const r = await q.pump();
  assert.equal(r.uploaded, 2);
  // The light goes first even though the bias was queued first.
  assert.ok(forms.every((f) => typeof f.upload_id === "string" && f.upload_id.length > 0)); // idempotency key
  assert.deepEqual(forms.map(({ upload_id, ...f }) => f), [{ rig: "asiair" }, { rig: "asiair", frame_type: "bias", job_id: "j" }]); // job_id: the server refuses a cancelled job's files (P1-A)
});

import { pickCalibration, pickedSubs, pickerSubs } from "../src/asiair/wizard";
import { CLOCK_GRACE_MS, newSubs, startWatch } from "../src/asiair/watch";

test("sub picker: all offered until changed, then exactly the ticked ones", () => {
  const subs = [1, 2, 3, 4].map((n) => sub("EMMC Images", "Autorun/Light", "M42", n));
  const groups = groupSubs(subs);
  const c = { ...emptyChoices, groupKeys: groups.map((g) => g.key) };
  assert.equal(pickerSubs(groups, c).length, 4);
  assert.equal(pickedSubs(groups, c).length, 4); // null = all
  const two = [subs[0], subs[2]].map((x) => `${x.share}/${x.path}`);
  assert.deepEqual(pickedSubs(groups, { ...c, subKeys: two }).map((x) => x.name).sort(), [subs[0].name, subs[2].name].sort());
  assert.equal(pickedSubs(groups, { ...c, subKeys: [] }).length, 0);
});

test("calibration is capped per type, newest first, darks matching the lights' exposure", () => {
  const mk = (kind: string, n: number, exptime: number, mtime: number) => ({ ...sub("EMMC Images", `Autorun/${kind}`, kind, n, kind.toLowerCase()), meta: { exptime }, mtime, capturedAt: 0 });
  const darks = [...Array.from({ length: 30 }, (_, i) => mk("Dark", i, 300, 100 + i)), ...Array.from({ length: 5 }, (_, i) => mk("Dark", 100 + i, 60, 50 + i))];
  const bias = Array.from({ length: 40 }, (_, i) => mk("Bias", i, 0, i));
  const lights = [sub("EMMC Images", "Autorun/Light", "M42", 1)]; // 60 s
  const out = pickCalibration({ flat: [], dark: darks, bias }, lights, 10);
  assert.equal(out.dark.length, 5);
  assert.ok(out.dark.every((d) => d.meta.exptime === 60));
  assert.equal(out.bias.length, 10);
  assert.equal(out.bias[0].mtime, 39); // newest first
});

test("live watch: only unseen lights written after go-live, in watched folders", () => {
  const goLive = Date.UTC(2026, 10, 21, 22, 0, 0);
  const old = { ...sub("EMMC Images", "Autorun/Light", "M42", 1), mtime: goLive - 7 * 86400000 };
  const present = { ...sub("EMMC Images", "Autorun/Light", "M42", 2), mtime: goLive - 60000 };
  const w = startWatch([old, present], ["EMMC Images|Autorun/Light"], goLive);
  const fresh = { ...sub("EMMC Images", "Autorun/Light", "M42", 3), mtime: goLive + 30000 };
  const oldCopiedIn = { ...sub("EMMC Images", "Autorun/Light", "M42", 4), mtime: goLive - CLOCK_GRACE_MS - 1 };
  const otherFolder = { ...sub("EMMC Images", "Plan/Light", "M42", 5), mtime: goLive + 30000 };
  const flat = { ...sub("EMMC Images", "Autorun/Flat", "Flat", 6, "flat"), mtime: goLive + 30000 };
  assert.deepEqual(newSubs([old, present, fresh, oldCopiedIn, otherFolder, flat], w).map((x) => x.name), [fresh.name]);
  // Once copied it joins the seen-set and is never picked up again.
  assert.deepEqual(newSubs([fresh], { ...w, seen: [...w.seen, `${fresh.share}/${fresh.path}`] }), []);
});

import { calibrationPlan } from "../src/asiair/wizard";
import { frameTypeOfPath } from "../src/asiair/names";

test("wizard calibration counts equal what the job uploads (5 per type at most)", () => {
  const cal = (kind: "flat" | "dark" | "bias", n: number) => Array.from({ length: n }, (_, i) => ({
    ...sub("ASI", `Autorun/${kind[0].toUpperCase()}${kind.slice(1)}`, kind, i + 1, kind),
    name: `${kind}_${i}.fit`, path: `Autorun/${kind}/${kind}_${i}.fit`, meta: { exptime: kind === "dark" ? 60 : 0 },
  }));
  const all = { flat: cal("flat", 12), dark: cal("dark", 9), bias: cal("bias", 7) };
  const lights = [sub("ASI", "Autorun/Light", "M42", 1), sub("ASI", "Autorun/Light", "M42", 2)];
  const shown = calibrationPlan(all, lights, { flats: true, darks: true });
  assert.deepEqual(shown.counts, { flatCount: CALIBRATION_PER_KIND, darkFlatCount: 0, darkCount: CALIBRATION_PER_KIND, biasCount: CALIBRATION_PER_KIND });
  assert.equal(CALIBRATION_PER_KIND, 5);
  assert.equal(shown.files.length, shown.counts.flatCount + shown.counts.darkCount + shown.counts.biasCount);
  const noFlats = calibrationPlan(all, lights, { flats: false, darks: true });
  assert.equal(noFlats.files.length, 10);
  assert.equal(noFlats.files.filter((f) => f.frameType === "flat").length, 0);
  const few = calibrationPlan({ flat: cal("flat", 2), dark: [], bias: cal("bias", 3) }, lights, { flats: true, darks: true });
  assert.deepEqual(few.counts, { flatCount: 2, darkFlatCount: 0, darkCount: 0, biasCount: 3 });
  assert.equal(few.files.length, 5);
});

test("frame type of an already-copied file comes from its path (usePartyStack re-queue)", () => {
  assert.equal(frameTypeOfPath("Autorun/Light/M42/Light_M42_60.0s_0001.fit"), "light");
  assert.equal(frameTypeOfPath("Autorun/Flat/Flat_1.0s_0001.fit"), "flat");
  assert.equal(frameTypeOfPath("Autorun/Dark/Dark_60.0s_0001.fit"), "dark");
  assert.equal(frameTypeOfPath("Autorun/Bias/Bias_0001.fit"), "bias");
  assert.equal(frameTypeOfPath("Autorun/DarkFlat/DarkFlat_0001.fit"), "darkflat"); // was null: never uploaded
});
