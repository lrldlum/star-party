// CDS Nov 24 2026: only a missing flat warns; flats + flat darks reads as fully calibrated; Library badge order;
// the quiet offset row in sub details; the wizard's flat-dark lines fit one line at iPhone SE width.
import { test } from "node:test";
import assert from "node:assert/strict";
import { calibrationBadge, calibrationStatus, MASTER_KIND_CHIP, MASTER_KIND_LABEL, offsetRow, offsetText, sortMasters, warnsNoFlats } from "../src/calibrationStatus";
import { flatDarkLines, CALIBRATION_PER_KIND } from "../src/asiair/wizard";
import { calibrationLine } from "../src/asiair/job";

test("only a missing flat warns; Justin's flats + flat darks is fully calibrated", () => {
  assert.equal(calibrationStatus({ flat: true, darkflat: true }), "calibrated");
  assert.equal(warnsNoFlats({ flat: true, darkflat: true, dark: false, bias: false }), false);
  assert.deepEqual(calibrationBadge({ flat: true, darkflat: true }), { label: "Calibrated", tone: "ok" });
  assert.equal(warnsNoFlats({ flat: true }), false); // partial, never a warning
  assert.deepEqual(calibrationBadge({ flat: true }), { label: "Flats", tone: "muted" });
  assert.equal(warnsNoFlats({ dark: true, bias: true }), true);
  assert.deepEqual(calibrationBadge({ dark: true, bias: true }), { label: "No flats", tone: "warn" });
  assert.equal(warnsNoFlats(null), true);
  assert.equal(calibrationStatus({ flat: true, dark: true, bias: true }), "calibrated");
});

test("banner for Justin's workflow reads calibrated, with nothing 'coming' for darks or bias", () => {
  assert.equal(calibrationLine({ planned: { flat: 5, darkflat: 5 }, done: { flat: 5, darkflat: 5 } }), "Calibrated with 5 flats + 5 flat darks");
});

test("Library: 'Master flat dark', same chip style, order Flats · Flat darks · Darks · Bias", () => {
  assert.equal(MASTER_KIND_LABEL.darkflat, "Master flat dark");
  assert.deepEqual(Object.values(MASTER_KIND_CHIP).map((c) => c.length <= 2), [true, true, true, true]);
  const rows = [{ kind: "bias", stack_id: "s1", rig: "a" }, { kind: "dark", stack_id: "s1", rig: "a" },
    { kind: "darkflat", stack_id: "s1", rig: "a" }, { kind: "flat", stack_id: "s1", rig: "a" }];
  assert.deepEqual(sortMasters(rows).map((r) => r.kind), ["flat", "darkflat", "dark", "bias"]);
});

test("sub details: one quiet offset row, wording per path", () => {
  assert.equal(offsetText({ source: "master flat dark (same gain and offset)", adu: 500.6 }), "Offset removed · master flat dark · 501 ADU");
  assert.equal(offsetText({ source: "fitted", adu: 501.55, ok: true }), "Offset estimated · estimated · 502 ADU");
  assert.deepEqual(offsetRow({ source: "fitted", adu: 502 }), { label: "Offset estimated", value: "estimated · 502 ADU" });
  assert.equal(offsetText({ source: "library master bias (abc123)", adu: 499 }), "Offset removed · library master bias · 499 ADU");
  assert.equal(offsetText({ source: "none" }), null);
  assert.equal(offsetText(undefined), null);
});

test("wizard flat-dark lines: CDS wording, main line short enough for one line on iPhone SE", () => {
  assert.deepEqual(flatDarkLines(5), { main: "5 flat darks go up with them", secondary: "Bias frames shot at your flats' exposure" });
  assert.equal(flatDarkLines(1)!.main, "1 flat dark goes up with them");
  assert.equal(flatDarkLines(0), null);
  // SE: 375 pt - 2 x 16 pt padding = 343 pt; Inter SemiBold 15 pt averages < 8.6 pt per char -> 39 chars fit.
  for (let n = 1; n <= CALIBRATION_PER_KIND; n++) assert.ok(flatDarkLines(n)!.main.length <= 32, flatDarkLines(n)!.main);
});

test("sub details list: offset is the last, quiet row; estimated path reads 'Offset estimated · 502 ADU'", async () => {
  const { subDetailRows } = await import("../src/SubDetails.rows");
  const a = subDetailRows({ exptime_s: 240, filter: null, calibrated: ["flat", "darkflat"], offset: { source: "master flat dark", adu: 501 } });
  assert.deepEqual(a.at(-1), { label: "Offset removed", value: "master flat dark · 501 ADU", quiet: true });
  assert.equal(a.find((r) => r.label === "Calibration")!.value, "Flats · Flat darks");
  const c = subDetailRows({ offset: { source: "fitted", adu: 501.6 } });
  assert.deepEqual(c, [{ label: "Offset estimated", value: "502 ADU", quiet: true }]);
  assert.equal(subDetailRows({ offset: { source: "none" } }).length, 0);
});

test("QA P2-B: flat darks the server left out are shown, only for the caller", async () => {
  const { skippedCalibrationLines } = await import("../src/calibrationStatus");
  const st = { masters: { "4": { r1: { skipped: { darkflat: { note: "2 flat darks not used: different gain from the flats" } } } }, "5": { r: { skipped: { darkflat: { note: "x" } } } } } };
  assert.deepEqual(skippedCalibrationLines(st, "4"), ["2 flat darks not used: different gain from the flats"]);
  assert.deepEqual(skippedCalibrationLines({ masters: { "4": { r1: {} } } }, "4"), []);
  assert.deepEqual(skippedCalibrationLines(null, "4"), []);
});

test("saved picks replace the Uncalibrated badge and list the saved types", async () => {
  const { savedPickBadges } = await import("../src/calibrationStatus");
  assert.deepEqual(savedPickBadges([]), [{ label: "Uncalibrated", tone: "warn" }]);
  assert.deepEqual(savedPickBadges(["bias"]), [{ label: "Bias", tone: "ok" }]);
  assert.deepEqual(savedPickBadges(["dark", "flat", "bias"]), [
    { label: "Flats", tone: "ok" }, { label: "Darks", tone: "ok" }, { label: "Bias", tone: "ok" },
  ]);
  assert.ok(savedPickBadges(["dark"]).every((badge) => badge.label !== "Uncalibrated"));
});

test("rig-sheet badges: Justin's flats + flat darks read as calibrated; only a missing flat warns", async () => {
  const { calibrationBadges } = await import("../src/calibrationStatus");
  assert.deepEqual(calibrationBadges({ flat: true, darkflat: true }), [{ label: "Flats ✓", tone: "ok" }, { label: "Flat darks ✓", tone: "ok" }]);
  assert.deepEqual(calibrationBadges({ flat: true, dark: true, bias: true }), [{ label: "Flats ✓", tone: "ok" }, { label: "Darks ✓", tone: "ok" }]);
  assert.deepEqual(calibrationBadges({ flat: true }), [{ label: "Flats ✓", tone: "ok" }, { label: "Darks —", tone: "muted" }]);
  assert.deepEqual(calibrationBadges({ dark: true }), [{ label: "No flats", tone: "warn" }, { label: "Darks ✓", tone: "ok" }]);
  assert.deepEqual(calibrationBadges({}), [{ label: "Uncalibrated", tone: "warn" }]);
  assert.ok(calibrationBadges({ flat: true, darkflat: true }).every((b) => b.tone !== "warn"));
});
