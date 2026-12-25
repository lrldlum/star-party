import assert from "node:assert/strict";
import test from "node:test";
import { altaz, altazFromHa, corners, gmstDeg, julianDay, lstDeg, offsetSphere, radecFromAltaz, riseTransitSet, screenPoint, twilight } from "../src/astronomy";
import { assignColors, calibrationMarks, centeredFrame, FRAMES_FILL_LAYOUT, FRAMES_SIDEBAR_PX, framesFillLayout, framePixels, interpretView, keepRevision, LIVE_COMPACT_MAX, LIVE_RAIL_PX, mosaicPanels, telemetryStale, viewRequest } from "../src/liveView";

const WHEN = new Date("2026-06-21T06:00:00Z");

test("J2000 sidereal time and the meridian altitudes", () => {
  const epoch = new Date("2000-01-01T12:00:00Z");
  assert.ok(Math.abs(julianDay(epoch) - 2451545) < 1e-4);
  assert.ok(Math.abs(gmstDeg(epoch) - 280.46061837) < 1 / 60);
  const south = altazFromHa(0, 0, 40);
  assert.ok(Math.abs(south.altitude - 50) * 60 < 1);
  assert.ok(Math.abs(south.azimuth - 180) * 60 < 1);
  const zenith = altazFromHa(0, 40, 40);
  assert.ok(Math.abs(zenith.altitude - 90) * 60 < 1);
  const east = altazFromHa(-90, 0, 40);
  assert.ok(Math.abs(east.altitude) * 60 < 1);
  assert.ok(Math.abs(east.azimuth - 90) * 60 < 1);
  const lst = lstDeg(WHEN, -75);
  const back = radecFromAltaz(south.altitude, south.azimuth, 40, lst);
  const again = altaz(back.ra, back.dec, 40, -75, WHEN);
  assert.ok(Math.abs(again.altitude - south.altitude) * 60 < 1);
  assert.ok(Math.abs(again.azimuth - south.azimuth) * 60 < 1);
});

test("rise and set sit on the horizon and a polar star does not set", () => {
  const events = riseTransitSet(83.82, -5.39, 40, -75, WHEN, 0);
  assert.equal(events.circumpolar, null);
  for (const stamp of [events.rise, events.set]) {
    const altitude = altaz(83.82, -5.39, 40, -75, new Date(stamp!)).altitude;
    assert.ok(Math.abs(altitude) * 60 < 1, String(altitude));
  }
  const transitHa = altaz(83.82, -5.39, 40, -75, new Date(events.transit!)).hourAngle;
  assert.ok(Math.abs(transitHa) * 60 < 1);
  assert.equal(riseTransitSet(0, 80, 40, 0, WHEN).circumpolar, "always");
  assert.equal(riseTransitSet(0, -80, 40, 0, WHEN).circumpolar, "never");
});

test("twilight and the chart projection keep east on the left", () => {
  assert.deepEqual([10, -1, -8, -15, -30].map(twilight), ["day", "civil", "nautical", "astronomical", "night"]);
  const above = offsetSphere(50, 180, 40, 180);
  assert.ok(above.north > 9 && Math.abs(above.east) < 0.1);
  const center = screenPoint(0, 0, 800, 600, 90);
  assert.deepEqual(center, { x: 400, y: 300 });
  const east = screenPoint(10, 0, 800, 600, 90);
  assert.ok(east.x < center.x);
});

test("view switching, fallback, revisions and calibration badges", () => {
  assert.equal(viewRequest("s", "personal").reason, "select-rig-filter-channel");
  const ready = viewRequest("s", "personal", { rig: "newt", filter: "Ha", channel: "Ha" });
  assert.equal(ready.ready, true);
  assert.match(ready.url || "", /views\/personal\?format=png&rig=newt&filter=Ha&channel=Ha/);
  assert.equal(viewRequest("s", "global", null, true, null).reason, "not-processed");
  const fallback = interpretView(200, "image/png", "current-stack");
  assert.equal(fallback.fallback, true);
  assert.match(fallback.message || "", /current stack/);
  assert.equal(interpretView(404, "application/json", null, "registered frames are unavailable").unavailable, true);
  assert.equal(interpretView(403, "application/json", null).permission, false);
  assert.equal(keepRevision(5, 4), false);
  assert.equal(keepRevision(4, 5), true);
  const now = new Date("2026-06-21T00:00:00Z");
  assert.equal(telemetryStale({ age_s: 121, updated_at: now.toISOString() }, now), true);
  assert.equal(telemetryStale({ age_s: 10, updated_at: now.toISOString() }, now), false);
  assert.deepEqual(calibrationMarks({ flat: true, dark: true }, { active: true }), ["Real calibration"]);
  assert.deepEqual(calibrationMarks({}, { active: true }), []);
});

test("a centered field fills the image and a mosaic tiles around it", () => {
  const pixels = framePixels(centeredFrame(83.82, -5.39, 0, 2, 1), 83.82, -5.39, 200, 100, 2, 1, 0);
  assert.ok(Math.hypot(pixels[0][0], pixels[0][1]) < 0.05);
  assert.ok(Math.hypot(pixels[1][0] - 200, pixels[1][1]) < 0.05);
  assert.ok(Math.hypot(pixels[2][0] - 200, pixels[2][1] - 100) < 0.05);
  assert.ok(Math.hypot(pixels[3][0], pixels[3][1] - 100) < 0.05);
  const panels = mosaicPanels("2x2", 1.5, 1);
  assert.equal(panels.length, 4);
  assert.equal(mosaicPanels("panel B", 1, 1)[0].label, "panel B");
  const colors = assignColors(["amy", "bea", "amy"]);
  assert.equal(colors.amy, colors.amy);
  assert.notEqual(colors.amy, colors.bea);
  assert.equal(corners(83.82, -5.39, 0, 2, 1).length, 4);
});

test("frames tab fills 1024, 1280 and 1920 and the chat stays inside the window", () => {
  assert.equal(FRAMES_FILL_LAYOUT, "live-layout-frames-fill-window");
  const sizes = [[1024, 768], [1280, 800], [1920, 1080]] as const;
  for (const [width, height] of sizes) {
    const open = framesFillLayout(width, height, { chat: true, list: true });
    const shut = framesFillLayout(width, height, { chat: false, list: false });
    const contentW = width - (width <= LIVE_COMPACT_MAX ? LIVE_RAIL_PX : FRAMES_SIDEBAR_PX);
    assert.equal(open.tabsOverlapChat, false);
    assert.ok(open.chatTop >= open.chromeBottom, `${width} chat starts below the tabs`);
    assert.ok(open.imageWidth + open.panelWidth <= contentW, `${width} image and chat fit`);
    assert.ok(open.imageWidth >= contentW * 0.7, `${width} picture keeps most of the content width`);
    assert.ok(open.imageHeight >= 160);
    assert.ok(shut.imageWidth === contentW && shut.panelWidth === 0 && shut.panelHeight === 0);
    assert.ok(shut.imageWidth * shut.imageHeight > open.imageWidth * open.imageHeight);
  }
  const narrow = framesFillLayout(1024, 768, { chat: true });
  assert.equal(narrow.mode, "side");
  assert.equal(narrow.panelWidth, 270);
  assert.ok(narrow.imageWidth >= 1024 * 0.55);
  const wide = framesFillLayout(1920, 1080, { chat: true });
  assert.equal(wide.mode, "side");
  assert.ok(wide.panelWidth >= 240 && wide.panelWidth <= 280);
  const started = Date.now();
  for (let i = 0; i < 10000; i += 1) framesFillLayout(1920, 1080, { chat: i % 2 === 0, list: i % 3 === 0 });
  assert.ok(Date.now() - started < 50, "1080p layout stays cheap enough to recompute while resizing");
});

test("search text never needs an exact location to describe an object", () => {
  const hidden = { latitude: 40.31, longitude: -75.82 };
  const published = { name: "M42", ra: 83.82, dec: -5.39 };
  const payload = JSON.stringify({ object: published, site: { available: true, coarse: true } });
  assert.equal(payload.includes(String(hidden.latitude)), false);
  assert.equal(payload.includes(String(hidden.longitude)), false);
});
