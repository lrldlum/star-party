// Plan step 12: the app says what happens to raw light subs (kept until 1 day after the party ends, partial when
// the server's disk guard skipped some, deleted after) and that masters are kept.
import { test } from "node:test";
import assert from "node:assert/strict";
import { rawLine, type RawSummary } from "../src/downloads";

const base: RawSummary = { state: "kept", accepted: 120, kept: 120, skipped_disk_low: 0, purge_at: null, purged_at: null, disk_low: false };

test("kept: until 1 day after the party ends, or the date once it ended", () => {
  assert.deepEqual(rawLine(base), { text: "Raw subs: 120 kept until 1 day after the party ends, then deleted. Masters are kept.", tone: "muted" });
  const r = rawLine({ ...base, purge_at: "2026-11-26T04:00:00+00:00" })!;
  assert.match(r.text, /^Raw subs: 120 kept until Nov 2[56], then deleted\. Masters are kept\.$/);
});

test("partial (disk guard): says how many are missing, warns, masters include every sub", () => {
  const r = rawLine({ ...base, state: "partial", kept: 100, skipped_disk_low: 20, disk_low: true })!;
  assert.equal(r.tone, "warn");
  assert.equal(r.text, "Raw subs are partial: 20 of 120 weren't saved because the server disk was nearly full. New raw subs aren't being saved right now. Masters include every sub.");
  assert.doesNotMatch(rawLine({ ...base, state: "partial", skipped_disk_low: 20, disk_low: false })!.text, /right now/);
});

test("deleted: masters are kept", () => {
  const r = rawLine({ ...base, state: "deleted", kept: 0, purged_at: "2026-11-26T04:10:00+00:00" })!;
  assert.match(r.text, /^Raw subs and calibration frames were deleted on Nov 2[56], 1 day after the party ended\. Masters are kept\.$/);
});

test("nothing to say", () => {
  assert.equal(rawLine(null), null);
  assert.equal(rawLine({ ...base, state: "none", kept: 0, accepted: 0 }), null);
});

// Gaps closed (Nov 24 22:44 UTC): solo stacks follow the same rule from their last upload; calibration frames go too;
// the app never offers a re-calibration it can't do.
import { recalibrationOffer } from "../src/calibrationStatus";

test("solo stacks: kept until 1 day after the last upload; deleted says the session", () => {
  assert.equal(rawLine({ ...base, solo: true })!.text, "Raw subs: 120 kept until 1 day after your last upload, then deleted. Masters are kept.");
  assert.match(rawLine({ ...base, solo: true, state: "deleted", purged_at: "2026-11-26T04:10:00+00:00" })!.text, /1 day after the session ended/);
});

test("recalibration offer: only subs with a raw frame; otherwise 'raw frames no longer available'", () => {
  assert.deepEqual(recalibrationOffer({ raw: { "4": { available: 18, deleted: 0, disk_low: 0 } } }, 4),
    { canRecalibrate: true, count: 18, unavailable: 0, text: null });
  const part = recalibrationOffer({ raw: { "4": { available: 10, deleted: 0, disk_low: 8 } } }, "4");
  assert.equal(part.canRecalibrate, true);
  assert.equal(part.count, 10);
  assert.match(part.text!, /8 of your subs can't be re-calibrated: raw frames no longer available/);
  const none = recalibrationOffer({ raw: { "4": { available: 0, deleted: 0, disk_low: 6 } } }, 4);
  assert.equal(none.canRecalibrate, false);
  assert.match(none.text!, /^Raw frames no longer available for your 6 subs \(not saved while the server disk was nearly full\)/);
  const cleared = recalibrationOffer({ frames_cleared: true, raw: { "4": { available: 0, deleted: 24, disk_low: 0 } } }, 4);
  assert.equal(cleared.canRecalibrate, false);
  assert.match(cleared.text!, /^Raw frames no longer available: they were deleted 1 day after this session ended/);
  assert.equal(recalibrationOffer(null, 4).canRecalibrate, false);
});
