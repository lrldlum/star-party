import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const HERE = path.dirname(new URL(import.meta.url).pathname);

test("phone and desktop sky views expose FOV/Frames toggles and a survey fallback", () => {
  const phone = fs.readFileSync(path.join(HERE, "../app/sky.tsx"), "utf8");
  const desktop = fs.readFileSync(path.join(HERE, "../src/StarboardSky.tsx"), "utf8");
  const live = fs.readFileSync(path.join(HERE, "../src/StarboardLive.tsx"), "utf8");
  assert.match(phone, /sky-toggle-fov/);
  assert.match(phone, /sky-toggle-frames/);
  assert.match(phone, /fetchSurveyDataUrl/);
  assert.match(phone, /Common overlap/);
  assert.match(phone, /starfield/);
  assert.match(desktop, /sky-toggle-fov/);
  assert.match(desktop, /sky-toggle-frames/);
  assert.match(desktop, /fetchSurveyDataUrl/);
  assert.match(desktop, /overlapIntersection/);
  assert.match(live, /live-toggle-fov/);
  assert.match(live, /live-toggle-frames/);
  assert.match(live, /live-overlap/);
  assert.match(live, /fovFootprints/);
});
