import { test } from "node:test";
import assert from "node:assert/strict";
import { dashboardLayout } from "../src/dashboardLayout";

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
