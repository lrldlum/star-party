import { test } from "node:test";
import assert from "node:assert/strict";
import {
  coverageText, edges, frameKey, frameTag, solvedText, fitView, frameAt, inside, memberColors, project, sourceText, toScreen,
  fovFromOptics, fovFromSensorMm, fovArcmin, rigFov, corners, overlapIntersection, overlayFrames, fovFootprints,
  surveyRequest, polygonArea, clipPolygon, type SkyData, type SkyFrame,
} from "../src/sky";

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

test("a member with two rigs gets two frames: keys, tags and the solved count use rigs", () => {
  const osc: SkyFrame = { member: "dana", key: "dana:4", rig_count: 2, name: "Dana", source: "solved", rig: { name: "RedCat 71" } };
  const mono: SkyFrame = { member: "dana", key: "dana:5", rig_count: 2, name: "Dana", source: "pending", rig: { name: "Esprit 100 mono" } };
  const amy: SkyFrame = { member: "amy", name: "Amy", source: "solved", rig: { name: "80 mm refractor" } };
  assert.deepEqual([osc, mono, amy].map(frameKey), ["dana:4", "dana:5", "amy"]);
  assert.equal(frameTag(osc), "Dana · RedCat 71");
  assert.equal(frameTag(mono), "Dana · Esprit 100 mono · pending");
  assert.equal(frameTag(amy), "Amy");
  assert.equal(solvedText({ target: "M42", center: M42, frames: [osc, amy], pending: [mono], version: 1 }), "2 of 3 frames solved · 2 members, 3 rigs");
  assert.equal(solvedText({ target: "M42", center: M42, frames: [amy], pending: [], version: 1 }), "1 of 1 frame solved");
});

test("FOV width/height from focal length and sensor size, in degrees and arcmin", () => {
  const [w, h] = fovFromSensorMm(23.5, 15.7, 600);
  const [aw, ah] = fovArcmin(w, h);
  assert.ok(Math.abs(aw - 134.6) < 0.4 && Math.abs(ah - 90.0) < 0.4);
  const optics = fovFromOptics(3.76, 6248, 4176, 600);
  assert.ok(Math.abs(optics[0] - w) / w < 0.01);
  const reduced = fovFromSensorMm(23.5, 15.7, 600, 0.8);
  assert.ok(reduced[0] > w);
  const fromRig = rigFov({ sensor_w_mm: 23.5, sensor_h_mm: 15.7, effective_focal_mm: 600 });
  assert.ok(fromRig && Math.abs(fromRig[0] - w) < 1e-9);
  const fromPixels = rigFov({ pixel_um: 3.76, width_px: 6248, height_px: 4176, focal_mm: 600 });
  assert.ok(fromPixels && Math.abs(fromPixels[0] * 60 - 134.6) < 0.6);
});

test("footprint projection and rotation: PA 0 is north-up, PA 90 turns the frame", () => {
  const north = corners(M42.ra, M42.dec, 0, 2, 1);
  assert.ok(north[0][1] > north[3][1]);
  assert.ok(north[0][0] > north[1][0]);
  const turned = corners(M42.ra, M42.dec, 90, 2, 1);
  const xs = turned.map((c) => project(c[0], c[1], M42.ra, M42.dec));
  assert.ok(xs[0][0] > 0 && xs[0][1] < 0 && xs[1][1] > 0);
  assert.ok(Math.abs(polygonArea(xs) - 2) < 0.01);
});

test("multi-member overlap is the common intersection of the footprints", () => {
  const a = { ...rect("a", M42.ra, M42.dec, 1, 1), corners: corners(M42.ra, M42.dec, 0, 1, 1) };
  const b = { ...rect("b", M42.ra, M42.dec, 1, 1), corners: corners(M42.ra, M42.dec, 0, 1, 1) };
  const small = { ...rect("c", M42.ra, M42.dec, 0.5, 0.5), corners: corners(M42.ra, M42.dec, 0, 0.5, 0.5) };
  const hit = overlapIntersection([a, b, small], M42.ra, M42.dec);
  assert.ok(Math.abs(hit.sq_deg - 0.25) < 0.02);
  const far = { ...rect("d", M42.ra + 8, M42.dec, 1, 1), corners: corners(M42.ra + 8, M42.dec, 0, 1, 1) };
  assert.equal(overlapIntersection([a, far], M42.ra, M42.dec).sq_deg, 0);
  const square: [number, number][] = [[0, 0], [1, 0], [1, 1], [0, 1]];
  const clip = clipPolygon(square, [[0.5, 0], [1.5, 0], [1.5, 1], [0.5, 1]]);
  assert.ok(Math.abs(polygonArea(clip) - 0.5) < 1e-6);
});

test("FOV overlay uses rig footprints; survey request stays on the party API", () => {
  const rig = { name: "Newt", sensor_w_mm: 23.5, sensor_h_mm: 15.7, effective_focal_mm: 600 };
  const pending: SkyFrame = { member: "amy", name: "Amy", source: "pending", rig, ra: M42.ra, dec: M42.dec, pa_deg: 12 };
  const data: SkyData = { target: "M42", center: M42, frames: [], pending: [pending], version: 1 };
  const fov = fovFootprints(data);
  assert.equal(fov.length, 1);
  assert.ok(fov[0].width_deg && Math.abs(fov[0].width_deg * 60 - 134.6) < 0.5);
  assert.equal(fov[0].pa_deg, 12);
  const both = overlayFrames({ ...data, fov }, { fov: true, frames: true });
  assert.ok(both.length >= 1);
  const url = surveyRequest(M42.ra, M42.dec, 2.4, 360, 320);
  assert.match(url, /^\/api\/sky\/survey\?/);
  assert.match(url, /ra=83.82000/);
});
