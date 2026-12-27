import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {
  COMPARE_CSS, clampSplit, resolveCompareSources, splitFromDrag, splitFromKey, splitFromPointer,
} from "../src/liveCompare";

const ROOT = path.resolve(__dirname, "..");

test("split percentage clamps to 0–100", () => {
  assert.equal(clampSplit(-12), 0);
  assert.equal(clampSplit(0), 0);
  assert.equal(clampSplit(50), 50);
  assert.equal(clampSplit(100), 100);
  assert.equal(clampSplit(140), 100);
  assert.equal(clampSplit(Number.NaN), 50);
});

test("pointer and drag updates stay inside 0–100", () => {
  assert.equal(splitFromPointer(50, 0, 100), 50);
  assert.equal(splitFromPointer(-20, 0, 200), 0);
  assert.equal(splitFromPointer(400, 0, 200), 100);
  assert.equal(splitFromDrag(50, 40, 200), 70);
  assert.equal(splitFromDrag(10, -80, 200), 0);
  assert.equal(splitFromDrag(90, 80, 200), 100);
});

test("Left/Right arrows nudge the wipe and clamp at the ends", () => {
  assert.equal(splitFromKey(50, "ArrowLeft"), 48);
  assert.equal(splitFromKey(50, "ArrowRight"), 52);
  assert.equal(splitFromKey(1, "ArrowLeft"), 0);
  assert.equal(splitFromKey(99, "ArrowRight"), 100);
  assert.equal(splitFromKey(40, "Home"), 0);
  assert.equal(splitFromKey(40, "End"), 100);
  assert.equal(splitFromKey(40, "Enter"), 40);
});

test("first-sub sources win; Raw vs Processed is the fallback", () => {
  const first = resolveCompareSources({
    accepted_count: 7,
    first_sub_preview_available: true,
    first_sub_preview_url: "/api/stacks/abc/first-sub-preview?t=tok",
    raw_preview_url: "/api/stacks/abc/live/preview.jpg?v=7&t=tok",
    preview_url: "/api/stacks/abc/live/preview.jpg?v=7&t=tok",
  }, "https://example.test");
  assert.ok(first);
  assert.equal(first?.mode, "first-sub");
  assert.equal(first?.leftLabel, "Sub #1");
  assert.equal(first?.rightLabel, "Group Stack (7 subs)");
  assert.match(first!.leftUrl, /first-sub-preview/);
  assert.match(first!.rightUrl, /live\/preview\.jpg/);

  const raw = resolveCompareSources({
    accepted_count: 4,
    first_sub_preview_available: false,
    raw_preview_url: "/live/raw.jpg",
    processed_preview_url: "/live/processed.jpg",
  });
  assert.ok(raw);
  assert.equal(raw?.mode, "raw-processed");
  assert.equal(raw?.leftLabel, "Raw");
  assert.equal(raw?.rightLabel, "Processed");

  assert.equal(resolveCompareSources({ accepted_count: 2, preview_url: "/live.jpg" }), null);
});

test("compare tokens and Live View wiring stay isolated", () => {
  assert.match(COMPARE_CSS, /--sp-compare-handle-size/);
  assert.match(COMPARE_CSS, /html\.night/);
  assert.match(COMPARE_CSS, /backdrop-filter: blur\(24px\) saturate\(170%\)/);
  assert.match(COMPARE_CSS, /rgba\(16,18,24,\.58\)/);
  assert.match(COMPARE_CSS, /#F2A65E/);
  const css = fs.readFileSync(path.join(ROOT, "src/liveCompare.css"), "utf8");
  assert.match(css, /--sp-compare-line/);
  assert.match(css, /height: 26px/);
  assert.match(css, /border-radius: 13px/);
  const room = fs.readFileSync(path.join(ROOT, "app/party/[id].tsx"), "utf8");
  assert.match(room, /LiveCompareLayer/);
  const slider = fs.readFileSync(path.join(ROOT, "src/LiveCompareSlider.tsx"), "utf8");
  assert.match(slider, /ArrowLeft/);
  assert.match(slider, /live-stack-compare-toggle/);
  const more = fs.readFileSync(path.join(ROOT, "src/LiveMorePanel.tsx"), "utf8");
  assert.match(more, /zIndex: 30/);
  const layer = fs.readFileSync(path.join(ROOT, "src/LiveCompareLayer.tsx"), "utf8");
  assert.match(layer, /theaterLayer: \{ zIndex: 36 \}/);
  const theater = fs.readFileSync(path.join(ROOT, "src/TheaterLiveView.tsx"), "utf8");
  assert.match(theater, /compareOn \? \{\} : responder\.panHandlers/);
});
