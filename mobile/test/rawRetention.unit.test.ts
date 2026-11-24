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
  assert.match(r.text, /^Raw subs were deleted on Nov 2[56], 1 day after the party ended\. Masters are kept\.$/);
});

test("nothing to say", () => {
  assert.equal(rawLine(null), null);
  assert.equal(rawLine({ ...base, state: "none", kept: 0, accepted: 0 }), null);
});
