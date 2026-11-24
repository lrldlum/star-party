// Rig photo crop math (SPEC 1.3): cover fit, clamped pan/zoom, crop square in image pixels, 1024 px output.
import { test } from "node:test";
import assert from "node:assert/strict";
import { baseScale, clampCrop, cropRect, outputSize } from "../src/rigPhoto";

test("no zoom, no pan: the centred square of the short side", () => {
  assert.deepEqual(cropRect({ imgW: 4000, imgH: 3000, view: 300, scale: 1, tx: 0, ty: 0 }), { originX: 500, originY: 0, width: 3000, height: 3000 });
  assert.equal(baseScale(4000, 3000, 300), 0.1);
});

test("zoom 2 halves the square; panning right shows the left of the image", () => {
  assert.deepEqual(cropRect({ imgW: 4000, imgH: 3000, view: 300, scale: 2, tx: 0, ty: 0 }), { originX: 1250, originY: 750, width: 1500, height: 1500 });
  const r = cropRect({ imgW: 4000, imgH: 3000, view: 300, scale: 2, tx: 100, ty: 0 });
  assert.equal(r.originX, 750); // 100 pt / (0.1 * 2) = 500 px to the left
});

test("pan and zoom are clamped so the circle never shows an empty edge", () => {
  assert.deepEqual(clampCrop({ imgW: 4000, imgH: 3000, view: 300, scale: 1, tx: 500, ty: 50 }), { scale: 1, tx: 50, ty: 0 });
  assert.equal(clampCrop({ imgW: 4000, imgH: 3000, view: 300, scale: 9, tx: 0, ty: 0 }).scale, 4);
  assert.equal(clampCrop({ imgW: 4000, imgH: 3000, view: 300, scale: 0.2, tx: 0, ty: 0 }).scale, 1);
  const r = cropRect({ imgW: 4000, imgH: 3000, view: 300, scale: 1, tx: 9999, ty: -9999 });
  assert.deepEqual([r.originX, r.originY], [0, 0]);
});

test("output 1024 px, never upscaled", () => {
  assert.equal(outputSize(3000), 1024);
  assert.equal(outputSize(640), 640);
});
