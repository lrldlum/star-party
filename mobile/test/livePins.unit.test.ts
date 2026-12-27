import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {
  canDropPins, containedImageBox, dropPinRequested, mergePinEvent, normToStagePoint,
  pinPercent, PIN_CONFIRM_Z, PIN_MORE_Z, PIN_POPOVER_Z, pinsAreReadOnly, placePopover,
  sanitizePinNote, stagePointToNorm, stageTapFromEvent,
} from "../src/livePins";

const HERE = path.dirname(new URL(import.meta.url).pathname);

test("pin markers stay on normalized image coordinates across pan, zoom, and viewports", () => {
  for (const stage of [{ w: 393, h: 520 }, { w: 1536, h: 864 }]) {
    const image = containedImageBox(stage.w, stage.h, 1.5);
    const center = stagePointToNorm(image.left + image.width / 2, image.top + image.height / 2, image);
    assert.ok(center);
    assert.equal(Math.round(center!.x * 1000) / 1000, 0.5);
    assert.equal(Math.round(center!.y * 1000) / 1000, 0.5);
    const zoomed = { scale: 2, x: 24, y: -16 };
    const tap = normToStagePoint(0.25, 0.75, image, zoomed);
    const back = stagePointToNorm(tap.left, tap.top, image, zoomed);
    assert.ok(back);
    assert.ok(Math.abs(back!.x - 0.25) < 1e-9);
    assert.ok(Math.abs(back!.y - 0.75) < 1e-9);
    assert.deepEqual(pinPercent({ x: 0.25, y: 0.75 }), { left: "25%", top: "75%" });
  }
  assert.equal(stagePointToNorm(-20, 10, containedImageBox(393, 520, 1.5)), null);
});

test("web drop-pin taps use the stage box instead of a nested locationX", () => {
  const stage = { getBoundingClientRect: () => ({ left: 40, top: 80 }) };
  assert.deepEqual(stageTapFromEvent({ clientX: 140, clientY: 200, locationX: 2, locationY: 3 }, stage), { x: 100, y: 120 });
  assert.deepEqual(stageTapFromEvent({ offsetX: 18, offsetY: 22 }), { x: 18, y: 22 });
  const overlay = fs.readFileSync(path.join(HERE, "../src/LiveImagePinsOverlay.tsx"), "utf8");
  assert.match(overlay, /stageTapFromEvent/);
  assert.match(overlay, /live-pin-compose/);
});

test("drop-pin mode, long-press, and shift-click open a compose popover inside the viewport", () => {
  assert.equal(dropPinRequested({ dropMode: false }), false);
  assert.equal(dropPinRequested({ dropMode: true }), true);
  assert.equal(dropPinRequested({ dropMode: false, longPress: true }), true);
  assert.equal(dropPinRequested({ dropMode: false, shiftKey: true }), true);
  const placed = placePopover(380, 40, 220, 118, 393, 520);
  assert.ok(placed.left >= 8 && placed.left + 220 <= 393 - 8);
  assert.ok(placed.top >= 8 && placed.top + 118 <= 520 - 8);
  assert.equal(placed.zIndex, PIN_POPOVER_Z);
  assert.ok(PIN_POPOVER_Z < PIN_MORE_Z && PIN_MORE_Z < PIN_CONFIRM_Z);
  const wide = placePopover(1500, 800, 220, 118, 1536, 864);
  assert.ok(wide.left + 220 <= 1536 - 8);
  assert.ok(wide.top + 118 <= 864 - 8);
});

test("spectators stay read-only and incoming pins merge live", () => {
  assert.equal(pinsAreReadOnly("spectator"), true);
  assert.equal(pinsAreReadOnly("contributor", true), true);
  assert.equal(canDropPins("spectator"), false);
  assert.equal(canDropPins("contributor"), true);
  assert.equal(canDropPins("host"), true);
  assert.equal(canDropPins("co-host"), true);
  assert.equal(canDropPins("contributor", false, true), false);
  const first = mergePinEvent([], { type: "pin", pin: { id: 1, x: 0.2, y: 0.3, note: "Dust lane" } });
  assert.equal(first.length, 1);
  const gone = mergePinEvent(first, { type: "pin_delete", id: 1 });
  assert.equal(gone.length, 0);
  assert.equal(sanitizePinNote("<script>alert(1)</script>Faint galaxy"), "Faint galaxy");
});

test("live stack, dashboard, and spectator watch wire the pin overlay", () => {
  const overlay = fs.readFileSync(path.join(HERE, "../src/LiveImagePinsOverlay.tsx"), "utf8");
  const stage = fs.readFileSync(path.join(HERE, "../src/ZoomableLiveImage.tsx"), "utf8");
  const room = fs.readFileSync(path.join(HERE, "../app/party/[id].tsx"), "utf8");
  const live = fs.readFileSync(path.join(HERE, "../src/StarboardLive.tsx"), "utf8");
  const dash = fs.readFileSync(path.join(HERE, "../src/starboard/LiveDashboard.tsx"), "utf8");
  const page = fs.readFileSync(path.join(HERE, "../../backend/app/templates/spectator.html"), "utf8");
  assert.match(overlay, /live-pins-drop-toggle/);
  assert.match(overlay, /Drop Pin/);
  assert.match(overlay, /live-pins-readonly/);
  assert.match(overlay, /Hide pins/);
  assert.match(overlay, /PIN_POPOVER_Z/);
  assert.match(stage, /LiveImagePinsOverlay/);
  assert.match(room, /pinsEnabled=\{isMember\}/);
  assert.match(room, /pin_delete/);
  assert.match(live, /LiveImagePinsOverlay/);
  assert.match(dash, /LiveImagePinsOverlay/);
  assert.match(page, /Pins · read only/);
  assert.match(page, /\/pins/);
  assert.match(page, /read only/i);
  assert.equal(page.includes("Drop Pin"), false);
});
