import { test } from "node:test";
import assert from "node:assert/strict";
import {
  livePreviewPath,
  pickTileZoom,
  shouldLoadTiles,
  swapPreview,
  tileLayout,
  tileUrl,
  visibleTiles,
  type TileMeta,
} from "../src/progressiveTiles";

const meta: TileMeta = {
  width: 1024,
  height: 768,
  tile_size: 256,
  min_zoom: 0,
  max_zoom: 2,
  revision: "rev-1",
  url_template: "/api/stacks/abcd1234ef56/tiles/{z}/{x}/{y}?v=3&t=tok",
};

test("progressive preview URL prefers the fast compressed preview over the legacy JPEG", () => {
  assert.equal(livePreviewPath({ preview_url: "/live/preview.jpg", progressive_preview_url: "/live/preview-fast.webp" }),
    "/live/preview-fast.webp");
  assert.equal(livePreviewPath({ preview_url: "/live/preview.jpg" }), "/live/preview.jpg");
  assert.equal(livePreviewPath({ display_preview_url: "/live/display.jpg", progressive_preview_url: "/live/preview-fast.webp" }),
    "/live/display.jpg");
  assert.equal(livePreviewPath(null), null);
});

test("preview swap keeps the previous image until the incoming preview has loaded", () => {
  assert.equal(swapPreview(null, "fast-v2", false), null);
  assert.equal(swapPreview("fast-v1", "fast-v2", false), "fast-v1");
  assert.equal(swapPreview("fast-v1", "fast-v2", true), "fast-v2");
  assert.equal(swapPreview("fast-v1", null, false), "fast-v1");
});

test("tiles load only after zooming past 1.5x", () => {
  assert.equal(shouldLoadTiles(1), false);
  assert.equal(shouldLoadTiles(1.5), false);
  assert.equal(shouldLoadTiles(1.51), true);
});

test("visible tiles cover the viewport and stay inside the grid", () => {
  const all = visibleTiles({ left: 0, top: 0, width: 1, height: 1 }, meta, 2);
  assert.equal(all.length, 4 * 3); // 1024/256 x 768/256
  assert.deepEqual(all[0], { z: 2, x: 0, y: 0 });
  const corner = visibleTiles({ left: 0.8, top: 0.8, width: 0.2, height: 0.2 }, meta, 2);
  assert.ok(corner.every((t) => t.x >= 3 && t.y >= 2 && t.x <= 3 && t.y <= 2));
  const mid = visibleTiles({ left: 0.25, top: 0.25, width: 0.25, height: 0.25 }, meta, 2);
  assert.ok(mid.length >= 1 && mid.length <= 4);
  assert.ok(mid.every((t) => t.z === 2 && t.x >= 0 && t.y >= 0));
});

test("tile zoom follows screen pixels and URLs fill the template", () => {
  assert.equal(pickTileZoom(meta, 1, 390, 2), 2); // 780 px needed, max level is 1024
  const url = tileUrl("https://host.example", meta, { z: 2, x: 1, y: 0 });
  assert.equal(url, "https://host.example/api/stacks/abcd1234ef56/tiles/2/1/0?v=3&t=tok");
  const box = tileLayout({ z: 2, x: 0, y: 0 }, meta, 400, 300);
  assert.equal(box.left, 0);
  assert.equal(box.top, 0);
  assert.ok(box.width > 90 && box.width < 110);
});
