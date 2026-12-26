// Live catalog labels: toggle default, declutter, rendering hooks, red-light colors.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {
  annotationColors,
  annotationLabel,
  declutterLabels,
  LABELS_PREF_KEY,
  memoryPrefStore,
  nightColorsAreRedLight,
  readLabelsPref,
  stackIdFrom,
  visibleAnnotations,
  wcsStatusLabel,
  writeLabelsPref,
} from "../src/liveAnnotations";

const HERE = path.dirname(new URL(import.meta.url).pathname);
const ROOT = path.join(HERE, "..");

test("labels toggle defaults off and persists independently of night mode", () => {
  const store = memoryPrefStore();
  assert.equal(readLabelsPref(store), false);
  writeLabelsPref(store, true);
  assert.equal(store.data[LABELS_PREF_KEY], "1");
  assert.equal(readLabelsPref(store), true);
  writeLabelsPref(store, false);
  assert.equal(readLabelsPref(store), false);
  assert.equal(readLabelsPref(null), false);
});

test("annotation labels prefer catalog id plus common name", () => {
  assert.equal(annotationLabel({ id: "M31", catalog_id: "M31", x: 0.5, y: 0.5, common_name: "Andromeda Galaxy" }), "M31  Andromeda Galaxy");
  assert.equal(annotationLabel({ id: "M42", catalog_id: "M42", x: 0.4, y: 0.4, label: "M42  Orion Nebula" }), "M42  Orion Nebula");
});

test("declutter keeps the higher-ranked label and hides the neighbour", () => {
  const rows = declutterLabels([
    { id: "M31", catalog_id: "M31", x: 0.50, y: 0.50, rank: 1, prominence: 100, show_label: true },
    { id: "M32", catalog_id: "M32", x: 0.51, y: 0.50, rank: 2, prominence: 80, show_label: true },
    { id: "M110", catalog_id: "M110", x: 0.20, y: 0.20, rank: 3, prominence: 70, show_label: true },
  ], 1000, 800, 22);
  const shown = Object.fromEntries(rows.map((row) => [row.catalog_id, row.show_label]));
  assert.equal(shown.M31, true);
  assert.equal(shown.M32, false);
  assert.equal(shown.M110, true);
});

test("red-light annotation colors stay true red, day colors stay subtle", () => {
  const night = annotationColors(true);
  const day = annotationColors(false);
  assert.equal(nightColorsAreRedLight(night), true);
  assert.match(night.text, /#ff2414/i);
  assert.doesNotMatch(day.text, /#ff2414/i);
  assert.match(day.stroke, /186,\s*214,\s*255/);
});

test("overlay, Labels toggle, and live surfaces stay wired without the More panel", () => {
  const overlay = fs.readFileSync(path.join(ROOT, "src/LiveAnnotationsOverlay.tsx"), "utf8");
  const live = fs.readFileSync(path.join(ROOT, "src/StarboardLive.tsx"), "utf8");
  const stage = fs.readFileSync(path.join(ROOT, "src/ZoomableLiveImage.tsx"), "utf8");
  const full = fs.readFileSync(path.join(ROOT, "src/FullscreenLive.tsx"), "utf8");
  const preview = fs.readFileSync(path.join(ROOT, "src/LivePreview.tsx"), "utf8");
  const more = fs.readFileSync(path.join(ROOT, "src/LiveMorePanel.tsx"), "utf8");
  assert.match(overlay, /live-toggle-labels/);
  assert.match(overlay, /live-annotations-overlay/);
  assert.match(overlay, /live-annotation-label-/);
  assert.match(overlay, /\/annotations/);
  assert.match(live, /LiveAnnotationsOverlay/);
  assert.match(live, /LiveAnnotationsToggle/);
  assert.match(live, /useLiveLabels\(false\)/);
  assert.doesNotMatch(more, /LiveAnnotations|live-toggle-labels/);
  assert.match(stage, /LiveAnnotationsOverlay/);
  assert.match(stage, /live-toggle-labels|LiveAnnotationsToggle/);
  assert.match(full, /LiveAnnotationsOverlay/);
  assert.match(preview, /LiveAnnotationsToggle/);
  assert.equal(stackIdFrom({ engine_stack_id: "abc123" }), "abc123");
  assert.equal(wcsStatusLabel({ objects: [], wcs: { status: "approximate" } }), "Approximate");
  assert.equal(wcsStatusLabel({ objects: [], wcs: { status: "plate-solved" } }), "Plate-solved");
  assert.equal(visibleAnnotations([{ id: "x", catalog_id: "x", x: 0.2, y: 0.3 }]).length, 1);
});
