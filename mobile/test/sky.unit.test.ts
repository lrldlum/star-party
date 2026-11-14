import { test } from "node:test";
import assert from "node:assert/strict";
import { coverageText, edges, fitView, frameAt, inside, memberColors, project, sourceText, toScreen, type SkyData, type SkyFrame } from "../src/sky";

const M42 = { ra: 83.82, dec: -5.39 };

function rect(member: string, ra: number, dec: number, w: number, h: number, extra: Partial<SkyFrame> = {}): SkyFrame {
  const c = Math.cos((dec * Math.PI) / 180);
  return { member, source: "solved", ra, dec, width_deg: w, height_deg: h, pa_deg: 0,
    corners: [[ra + w / 2 / c, dec + h / 2], [ra - w / 2 / c, dec + h / 2], [ra - w / 2 / c, dec - h / 2], [ra + w / 2 / c, dec - h / 2]], ...extra };
}

test("projection: east is +xi, north is +eta, center is 0", () => {
  assert.deepEqual(project(M42.ra, M42.dec, M42.ra, M42.dec).map((v) => +v.toFixed(9)), [0, 0]);
  const [x] = project(M42.ra + 1, M42.dec, M42.ra, M42.dec);
  assert.ok(x > 0.99 && x < 1.0);
  assert.ok(project(M42.ra, M42.dec + 1, M42.ra, M42.dec)[1] > 0.99);
});

test("screen: north up, east left; every frame fits", () => {
  const d: SkyData = { target: "M42", center: M42, frames: [rect("a", 83.82, -5.39, 2.24, 1.5), rect("b", 84.3, -5.0, 1, 0.8)], pending: [], version: 1 };
  const v = fitView(d, 360, 300)!;
  const [ex] = toScreen(v, M42.ra + 0.5, M42.dec);
  const [, ny] = toScreen(v, M42.ra, M42.dec + 0.5);
  assert.ok(ex < v.cx && ny < v.cy);
  for (const f of d.frames) for (const c of f.corners!) {
    const [x, y] = toScreen(v, c[0], c[1]);
    assert.ok(x >= 0 && x <= 360 && y >= 0 && y <= 300, `${x},${y}`);
  }
});

test("edges, hit-testing and the smallest frame wins a tap", () => {
  const e = edges([[0, 0], [10, 0], [10, 10], [0, 10]]);
  assert.equal(e[0].len, 10);
  assert.equal(e[1].angle, 90);
  assert.ok(inside([5, 5], [[0, 0], [10, 0], [10, 10], [0, 10]]) && !inside([15, 5], [[0, 0], [10, 0], [10, 10], [0, 10]]));
  const big = rect("big", 83.82, -5.39, 2, 2), small = rect("small", 83.82, -5.39, 0.5, 0.5);
  const d: SkyData = { target: "M42", center: M42, frames: [big, small], pending: [], version: 1 };
  const v = fitView(d, 300, 300)!;
  assert.equal(frameAt(v, d.frames, [v.cx, v.cy])?.member, "small");
  assert.equal(frameAt(v, d.frames, [v.cx + v.k * 0.8, v.cy])?.member, "big");
  assert.equal(frameAt(v, d.frames, [2, 2]), null);
});

test("colors are stable per member; labels", () => {
  const c = memberColors(["justin", "amy", "bea"]);
  assert.equal(c.justin, "#f2a541");
  assert.notEqual(c.amy, c.bea);
  assert.match(sourceText({ member: "x", source: "estimated" }), /pending plate solve/);
  assert.match(sourceText({ member: "x", source: "pending" }), /no subs or rig/);
  assert.equal(coverageText({ target: "M42", center: M42, frames: [], pending: [], version: 0 }), "No frames yet");
  const d: SkyData = { target: "M42", center: M42, frames: [rect("a", 83.8, -5.4, 1, 1), rect("b", 83.9, -5.4, 1, 1)], pending: [], version: 2,
    analysis: { pairs: [], coverage: { union_sq_deg: 1.1, all_members_sq_deg: 0.25, by_count: {} } } };
  assert.equal(coverageText(d), "Covered 1.10 deg² · all 2 overlap on 900 arcmin²");
});
