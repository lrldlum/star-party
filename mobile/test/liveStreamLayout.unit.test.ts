import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { computeLiveStageLayout, formatLiveMeta, pinchCenterInBox } from "../src/liveLayout";

const ROOT = path.resolve(__dirname, "..");

test("portrait layout puts target image on top and chat underneath", () => {
  // iPhone 15/16 Pro portrait stage (~393 x 740)
  const p = computeLiveStageLayout(393, 740);
  assert.equal(p.isLandscape, false);
  assert.equal(p.direction, "column");
  assert.equal(p.imageWidth, 393);
  assert.equal(p.chatWidth, 393);
  assert.ok(p.imageHeight >= 200 && p.imageHeight <= 740 * 0.5, `portrait imageHeight=${p.imageHeight}`);
  assert.ok(740 - p.imageHeight >= 350, "portrait leaves ample vertical room for live chat");
});

test("landscape layout puts target image on left and live chat panel on right", () => {
  // iPhone 15/16 Pro landscape stage (~750 x 350 after safe-area & slim bar)
  const l = computeLiveStageLayout(750, 350);
  assert.equal(l.isLandscape, true);
  assert.equal(l.direction, "row");
  assert.equal(l.imageHeight, 350);
  assert.equal(l.imageWidth + l.chatWidth, 750);
  assert.ok(l.imageWidth >= 750 * 0.6, `landscape image should dominate width: ${l.imageWidth}/750`);
  assert.ok(l.chatWidth >= 240 && l.chatWidth <= 360, `landscape chat panel width=${l.chatWidth}`);

  // iPad landscape (~1180 x 760) caps chat panel at 360px
  const pad = computeLiveStageLayout(1180, 760);
  assert.equal(pad.isLandscape, true);
  assert.equal(pad.chatWidth, 360);
  assert.equal(pad.imageWidth, 820);
});

test("pinchCenterInBox maps page coordinates relative to the image container center", () => {
  // Portrait top box at (0, 90), size 390x280 -> center at (195, 230)
  assert.deepEqual(pinchCenterInBox(195, 230, 0, 90, 390, 280), { cx: 0, cy: 0 });
  assert.deepEqual(pinchCenterInBox(245, 190, 0, 90, 390, 280), { cx: 50, cy: -40 });
  // Landscape left box at (44, 42), size 500x340 -> center at (294, 212)
  assert.deepEqual(pinchCenterInBox(294, 212, 44, 42, 500, 340), { cx: 0, cy: 0 });
});

test("formatLiveMeta produces compact livestream header status", () => {
  assert.equal(
    formatLiveMeta({ status: "live", accepted: 15, totalExposureSec: 3600, memberCount: 1 }),
    "LIVE · 15 subs · 1.00 h · 1 viewer",
  );
  assert.equal(
    formatLiveMeta({ status: "live", accepted: 1, totalExposureSec: 240, memberCount: 3 }),
    "LIVE · 1 sub · 4m · 3 viewers",
  );
});

test("app.json unlocks portrait + landscape rotation and party/[id] renders zoomable stream + chat simultaneously", () => {
  const appJson = JSON.parse(fs.readFileSync(path.join(ROOT, "app.json"), "utf8"));
  assert.equal(appJson.expo.orientation, "default", "app.json must not lock orientation to portrait");

  const room = fs.readFileSync(path.join(ROOT, "app/party/[id].tsx"), "utf8");
  assert.match(room, /<ZoomableLiveImage\b/);
  assert.match(room, /<PartyChat\b[\s\S]*variant="stream"/);
  assert.match(room, /computeLiveStageLayout\(/);
  assert.doesNotMatch(room, /testID="tab-chat"/, "chat must sit alongside/below live image, not hidden behind a separate tab");
});
