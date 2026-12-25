import assert from "node:assert/strict";
import { test } from "node:test";
import { IMAGING_CATALOG } from "../src/imagingCatalog";
import { altitudeDegrees, tonightBest } from "../src/tonightTargets";

const WHEN = new Date("2026-12-25T04:00:00Z");
// Synthetic mid-northern site used only in tests. Not a real home location.
const LAT = 40;
const LON = -75;

test("Tonight's Best returns 10–20 observable catalog targets for a latitude, longitude and date", () => {
  const result = tonightBest({ latitude: LAT, longitude: LON, when: WHEN, limit: 18 });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.ok(result.targets.length >= 10 && result.targets.length <= 20, `got ${result.targets.length}`);
  assert.equal(new Set(result.targets.map((row) => row.id)).size, result.targets.length);
  for (const row of result.targets) {
    assert.ok(row.maxAltitude >= 15, `${row.id} max altitude ${row.maxAltitude}`);
    assert.ok(IMAGING_CATALOG.some((item) => item.id === row.id));
  }
  const scores = result.targets.map((row) => row.score);
  assert.deepEqual(scores, [...scores].sort((a, b) => b - a));
});

test("winter northern evening prefers Orion-season targets over far-southern objects", () => {
  const result = tonightBest({ latitude: LAT, longitude: LON, when: WHEN, limit: 18 });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const ids = result.targets.map((row) => row.id);
  assert.ok(ids.includes("M42") || ids.includes("M45") || ids.includes("M31"), ids.join(","));
  assert.ok(ids.includes("M45") || ids.includes("M42"), ids.join(","));
  const m42 = altitudeDegrees(83.8221, -5.3911, LAT, LON, WHEN);
  const sculptor = altitudeDegrees(11.888, -25.288, LAT, LON, WHEN);
  assert.ok(m42 > sculptor, `M42 ${m42} vs NGC 253 ${sculptor}`);
});

test("missing observing location is handled without ranking", () => {
  assert.deepEqual(tonightBest({ latitude: null, longitude: null, when: WHEN }), {
    ok: false, reason: "missing_location", targets: [],
  });
  assert.equal(tonightBest({ latitude: 40, longitude: undefined, when: WHEN }).ok, false);
  assert.equal(tonightBest({ when: WHEN }).reason, "missing_location");
});

test("southern and northern sites get different Tonight's Best lists", () => {
  const north = tonightBest({ latitude: 45, longitude: -75, when: WHEN, limit: 12 });
  const south = tonightBest({ latitude: -33, longitude: 151, when: WHEN, limit: 12 });
  assert.equal(north.ok && south.ok, true);
  if (!north.ok || !south.ok) return;
  assert.ok(north.targets.length >= 10 && south.targets.length >= 10);
  assert.notDeepEqual(north.targets.map((row) => row.id), south.targets.map((row) => row.id));
});
