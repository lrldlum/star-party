import { test } from "node:test";
import assert from "node:assert/strict";
import { chatAfterResize, chatDefaultOpen, dashboardLayout } from "../src/dashboardLayout";

test("dashboard chat docks wide and becomes a drawer under 1200", () => {
  const wide = dashboardLayout(1920, true);
  assert.equal(wide.chat, "dock");
  assert.equal(wide.stacked, false);
  assert.ok(wide.chatWidth >= 280 && wide.chatWidth <= 340);
  const laptop = dashboardLayout(1280, true);
  assert.equal(laptop.chat, "dock");
  assert.equal(laptop.chatWidth, 280);
  const narrow = dashboardLayout(1024, true);
  assert.equal(narrow.chat, "dock");
  assert.equal(narrow.stacked, false);
  assert.equal(dashboardLayout(720, true).chat, "drawer");
  assert.equal(dashboardLayout(720, true).stacked, true);
  assert.equal(dashboardLayout(1920, false).chat, "hidden");
});

test("chat defaults closed on narrow layouts and open on wide ones", () => {
  assert.equal(chatDefaultOpen(393), false);
  assert.equal(chatDefaultOpen(768), false);
  assert.equal(chatDefaultOpen(799), false);
  assert.equal(chatDefaultOpen(800), true);
  assert.equal(chatDefaultOpen(1536), true);
});

test("shrinking a wide live view to 393 closes chat so the drawer cannot cover the banner", () => {
  const shrunk = chatAfterResize(1280, 393, true, false);
  assert.deepEqual(shrunk, { chatOpen: false, autoClosed: true });
  // Widening again restores the desktop chat that narrowing auto-closed.
  assert.deepEqual(chatAfterResize(393, 1536, false, shrunk.autoClosed), { chatOpen: true, autoClosed: false });
  // User opened chat while narrow: stays open when wide.
  assert.equal(chatAfterResize(393, 1536, true, true).chatOpen, true);
  // Resizes that stay narrow keep the user's choice.
  assert.equal(chatAfterResize(393, 420, true, true).chatOpen, true);
  assert.equal(chatAfterResize(420, 393, false, true).chatOpen, false);
  // Desktop chat the user closed stays closed after a narrow detour.
  const detour = chatAfterResize(1536, 393, false, false);
  assert.equal(detour.chatOpen, false);
  assert.equal(chatAfterResize(393, 1536, false, detour.autoClosed).chatOpen, false);
  // Wide-to-wide resize leaves chat alone.
  assert.equal(chatAfterResize(1536, 1024, false, false).chatOpen, false);
  assert.equal(chatAfterResize(1024, 1536, true, false).chatOpen, true);
});
