// Screens 11-25 view models (SPEC rig_avatars §2-4, CDS clarifications). None of this existed on e8b75fe.
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  applyView, byFilter, compareRows, downloadAllQuery, excludeLines, fmtMin, groupCalibrationWord, podium, progressSteps,
  scoreTierRows, sharpLine, subPointsLine, tierChips, tierSegments, uncalibratedBanner, zipName, type CalPlan, type MemberRow,
} from "../src/partyFeatures";

const plan: CalPlan = {
  kind: "flat", subs: 24, matches: 18, frames: 24, checks: [{ field: "Sensor size", ok: true, detail: "6248×4176" }],
  skipped: [], skipped_by_reason: { "different filter (UV/IR)": 6 },
};

test("13: all my subs here, the filter banner and the CTA count only matching subs", () => {
  const v = applyView(plan, "existing", 24);
  assert.equal(v.title, "Apply 24 flats to…");
  assert.equal(v.allLabel, "All my subs here · 24");
  assert.equal(v.cta, "Upload & re-calibrate 18 subs");
  assert.deepEqual(v.banners[0].title, "6 subs used a different filter");
  assert.match(v.banners[0].body, /UV\/IR/);
  assert.equal(applyView(plan, "future", 24).cta, "Upload 24 flats · from now on");
});

test("13: raw frames no longer available never offers re-calibration", () => {
  const v = applyView({ ...plan, matches: 0, frames_cleared: true, skipped_by_reason: { "raw frame no longer available": 24 } }, "existing", 24);
  assert.equal(v.canExisting, false);
  assert.equal(v.applyTo, "future");
  assert.match(v.rawLine!, /^Raw frames no longer available/);
  assert.doesNotMatch(v.cta, /re-calibrate/);
  const some = applyView({ ...plan, skipped_by_reason: { "raw frame no longer available": 3 } }, "existing", 24);
  assert.equal(some.rawLine, "3 subs can't be re-calibrated: raw frame no longer available.");
});

test("14: four steps follow the calib_progress events", () => {
  const up = progressSteps({ kind: "flat", uploaded: 24, total: 24, events: [], version: 98, applyTo: "existing" });
  assert.equal(up.steps.length, 4);
  assert.deepEqual(up.steps.map((s) => s.state), ["done", "active", "todo", "todo"]);
  assert.equal(up.headline, "Calibrating · Building master flat");
  assert.equal(up.step, "step 2 of 4");
  assert.equal(up.steps[2].title, "Re-calibrating your subs");
  assert.equal(progressSteps({ kind: "flat", uploaded: 24, total: 24, events: [], applyTo: "existing", count: 18 }).steps[2].title, "Re-calibrating 18 of your subs");
  const re = progressSteps({ kind: "flat", uploaded: 24, total: 24, version: 98, applyTo: "existing",
    events: [{ kind: "calib_progress", phase: "recalibrate", done: 5, total: 18 }] });
  assert.deepEqual(re.steps.map((s) => s.state), ["done", "done", "active", "todo"]);
  assert.equal(re.steps[2].title, "Re-calibrating 18 of your subs");
  assert.equal(re.steps[3].sub, "v98 → v99");
  const done = progressSteps({ kind: "flat", uploaded: 24, total: 24, applyTo: "existing",
    events: [{ kind: "calib_progress", phase: "restack" }, { kind: "calib_progress", phase: "done", done: 18, total: 18 }] });
  assert.ok(done.done && done.pct === 100);
  assert.equal(progressSteps({ kind: "dark", uploaded: 3, total: 20, events: [], applyTo: "future" }).steps.length, 2);
});

const members: MemberRow[] = [
  { member: "4", name: "Justin", subs: 24, minutes: 96, calibration: { flat: true, darkflat: true } },
  { member: "7", name: "Marco", subs: 14, minutes: 70, calibration: { dark: true } },
  { member: "9", name: "Jenna", subs: 180, minutes: 30, calibration: { dark: true } },
  { member: "10", name: "Dev", subs: 10, minutes: 20, calibration: {} },
];

test("18: compare table rows, falloff in %, noise relative to the group", () => {
  const rows = compareRows({ name: "Marco", subs: 14, minutes: 70, calibration: "No flats", metrics: { fwhm_as: 2.94, corner_falloff: -0.31, noise: 0.024 } },
    { name: "Group", subs: 290, minutes: 412, calibration: "All but 2", metrics: { fwhm_as: 2.3, corner_falloff: -0.06, noise: 0.01 } }, 0.01);
  assert.deepEqual(rows.map((r) => [r.k, r.a, r.b]), [
    ["Subs · minutes", "14 · 70", "290 · 412"], ["Calibration", "No flats", "All but 2"], ["Star size (FWHM)", "2.9″", "2.3″"],
    ["Corner falloff", "−31%", "−6%"], ["Noise (relative)", "2.4×", "1.0×"]]);
  assert.ok(rows[1].aWarn && rows[3].aWarn && !rows[3].bWarn);
  assert.equal(groupCalibrationWord(members), "All but 3");
});

test("19: the banner names the biggest uncalibrated contributor", () => {
  const b = uncalibratedBanner(members)!;
  assert.equal(b.title, "Marco's 14 subs have no flats");
  assert.match(b.body, /2 more members are uncalibrated\.$/);
  assert.equal(uncalibratedBanner([members[0]]), null);
  assert.equal(uncalibratedBanner(members.map((m) => (m.name === "Justin" ? m : { ...m, excluded: true }))), null);
});

test("20a: exclude confirm", () => {
  const e = excludeLines(members[1], { subs: 290, minutes: 412, rigs: 7 });
  assert.equal(e.title, "Exclude Marco from the group master?");
  assert.deepEqual(e.lines.slice(0, 2), ["−14 subs · −70 min from the group", "Group: 276 subs · 342 min · 6 rigs"]);
});

test("21: Download all query, Q6 zip name and filter grouping", () => {
  assert.equal(downloadAllQuery({ group: true, members: ["4", "7"] }, ["4", "7"], "fits"), "format=fits&include=group,members");
  assert.equal(downloadAllQuery({ group: false, members: ["7"] }, ["4", "7"], "tiff"), "format=tiff&include=members&members=7");
  assert.equal(zipName("IC 342", "2026-11-24"), "IC342_2026-11-24_StarParty.zip");
  const g = byFilter([{ id: "member-4-color", kind: "member", label: "", channel: "color", available: true }, { id: "member-7-L", kind: "member", label: "", channel: "L", available: true }]);
  assert.deepEqual(Object.keys(g), ["color", "L"]);
});

test("22-25: podium order, tier bars, score rows and lines", () => {
  const rows = [1, 2, 3, 4].map((i) => ({ member: String(i), name: `M${i}`, points: 400 - i, minutes: 60, avg_stars: 4, tiers: { "5": 30, "4": 30 }, subs: 1, rank: i }));
  assert.deepEqual(podium(rows).map((r) => r.rank), [2, 1, 3]);
  assert.deepEqual(tierSegments({ tiers: { "5": 32, "4": 40, "3": 24, "2": 0, "1": 0 }, minutes: 96 }).map((s) => s.k), ["5", "4", "3"]);
  assert.deepEqual(tierChips({ tiers: { "4": 15, "3": 30, "2": 25 }, minutes: 70 }), ["★4 15m", "★3 30m", "★2 25m"]);
  assert.deepEqual(scoreTierRows({ tiers: { "5": 32, "4": 40, "3": 24 } }).map((r) => [r.line, r.pts]), [["32 min × 5", 160], ["40 min × 4", 160], ["24 min × 3", 72]]);
  assert.equal(subPointsLine({ minutes: 4, stars: 4, points: 16 }), "4 min × ★★★★☆ = 16 pts");
  assert.equal(subPointsLine({ minutes: 4, stars: null, points: 0 }), "4 min · unrated = 0 pts");
  assert.match(sharpLine({ fwhm_px: 1.9, fwhm_as: 5.89, scale: 3.1, hfr_px: 1.1, round_pct: 92 })!, /^Stars are 1\.9 px wide \(FWHM 5\.9″\) · about as tight as 3\.10″\/px/);
  assert.equal(fmtMin(70), "70m");
});
