import test from "node:test";
import assert from "node:assert/strict";
import {
  CUSTOM_TARGET_BLURB,
  LIVE_STACK_EXPLAINER,
  lookupCatalogObject,
  spectatorGuide,
  targetBlurb,
} from "../src/targetBlurb";

test("catalog blurb uses type, constellation, and distance for a known target", () => {
  const hit = lookupCatalogObject("M42");
  assert.ok(hit);
  assert.equal(hit?.constellation, "Ori");
  assert.equal(hit?.type, "cluster with nebulosity");
  assert.equal(hit?.distance_ly, 1344);
  const guide = targetBlurb("M42 · Orion Nebula");
  assert.equal(guide.matched, true);
  assert.match(guide.blurb, /Orion/);
  assert.match(guide.blurb, /star-forming cloud/);
  assert.match(guide.blurb, /light-years away/);
  assert.equal(guide.explainer, "The image gets clearer as more frames arrive.");
  assert.equal(LIVE_STACK_EXPLAINER, "The image gets clearer as more frames arrive.");
  assert.match(spectatorGuide("NGC 1976"), /The image gets clearer as more frames arrive\./);
});

test("Andromeda blurb names the galaxy and a million-light-year distance", () => {
  const guide = targetBlurb("Andromeda Galaxy");
  assert.equal(guide.matched, true);
  assert.match(guide.blurb, /galaxy/i);
  assert.match(guide.blurb, /Andromeda/);
  assert.match(guide.blurb, /million light-years/);
});

test("custom targets get a graceful generic fallback", () => {
  const guide = targetBlurb("Backyard comet 2026");
  assert.equal(guide.matched, false);
  assert.equal(guide.blurb, CUSTOM_TARGET_BLURB);
  assert.equal(guide.explainer, LIVE_STACK_EXPLAINER);
  const coords = targetBlurb("RA 83.820 Dec -5.390");
  assert.equal(coords.matched, false);
  assert.equal(coords.blurb, CUSTOM_TARGET_BLURB);
});

test("search-card facts can fill a blurb when the compact extract misses", () => {
  const guide = targetBlurb("IC 5146", { type: "emission nebula", constellation: "Cyg", common_name: "Cocoon Nebula" });
  assert.equal(guide.matched, true);
  assert.match(guide.blurb, /Cocoon Nebula/);
  assert.match(guide.blurb, /Cygnus/);
});
