import assert from "node:assert/strict";
import test from "node:test";
import { DEC6_LOOK, LOOK_SLIDERS, chipText, cloneLook, createDebounce, withSlider } from "../src/stackLook";

test("Dec 6 defaults are the reset point", () => {
  assert.equal(DEC6_LOOK.stretch.saturation, 1.15);
  assert.equal(DEC6_LOOK.stretch.black_point, 0);
  assert.equal(DEC6_LOOK.stretch.midtone, 0.5);
  assert.equal(DEC6_LOOK.gradient.strength, 1);
  assert.equal(DEC6_LOOK.gradient.order, 2);
  assert.equal(DEC6_LOOK.colorcal.strength, 1);
  assert.equal(DEC6_LOOK.colorcal.fallback, "star-average");
  assert.equal(DEC6_LOOK.deconv.strength, 0.6);
  assert.equal(DEC6_LOOK.deconv.iterations, 6);
  assert.equal(DEC6_LOOK.deconv.psf_px, 15);
  assert.equal(DEC6_LOOK.star_reduction.strength, 0.45);
  assert.equal(DEC6_LOOK.noise.strength, 0.25);
  assert.equal(LOOK_SLIDERS.length, 10);
});

test("the participant chip names the settings in use", () => {
  const text = chipText(DEC6_LOOK);
  assert.match(text, /^Stretch set by host/);
  assert.match(text, /1\.15×/);
  assert.match(text, /deconv 0\.60\/6/);
  assert.match(text, /stars 0\.45/);
  assert.match(text, /noise 0\.25/);
});

test("a slider edit does not mutate the stored look", () => {
  const spec = LOOK_SLIDERS.find((row) => row.key === "saturation")!;
  const next = withSlider(DEC6_LOOK, spec, 1.4);
  assert.equal(next.stretch.saturation, 1.4);
  assert.equal(DEC6_LOOK.stretch.saturation, 1.15);
  assert.equal(cloneLook(next).noise.strength, 0.25);
});

test("debounce runs once after the quiet period", async () => {
  const gate = createDebounce(30);
  const seen: number[] = [];
  gate.push(() => seen.push(1));
  gate.push(() => seen.push(2));
  await new Promise((resolve) => setTimeout(resolve, 80));
  assert.deepEqual(seen, [2]);
  gate.flush(() => seen.push(3));
  assert.deepEqual(seen, [2, 3]);
});
