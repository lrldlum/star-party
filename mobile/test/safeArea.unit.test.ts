// CDS 75b2656 must-fixes 1 and 2: dock/sheet bottom padding and the header right inset.
import { test } from "node:test";
import assert from "node:assert/strict";
import { avatarRightEdge, bottomPad, HEADER_AVATAR, HEADER_RIGHT_INSET } from "../src/safeArea";

test("docks and sheets pad 16 + the bottom inset (34 on notch phones); web falls back to env()", () => {
  assert.equal(bottomPad(34, "ios"), 50);
  assert.equal(bottomPad(0, "android"), 16);
  assert.equal(bottomPad(0, "web"), "calc(16px + env(safe-area-inset-bottom, 0px))");
  assert.equal(bottomPad(20, "web"), 36);
});

test("header avatar: 36 pt in a 44 pt hit box, right edge at x = 378 on 390", () => {
  assert.equal(HEADER_RIGHT_INSET, 12);
  assert.equal(avatarRightEdge(390), 378);
  assert.equal((HEADER_AVATAR.hit - HEADER_AVATAR.size) / 2, 4);
});
