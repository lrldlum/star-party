// iPhone landscape sidebar stays compact and bleeds to the physical left edge.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {
  PHONE_CONTENT_PAD,
  PHONE_SIDEBAR_CONTENT,
  PHONE_SIDEBAR_PAD,
  PHONE_SIDEBAR_ROW,
  phoneHudPad,
  phoneSidebarContentWidth,
  phoneSidebarPadLeft,
  phoneSidebarWidth,
} from "../src/phoneRail";

const HERE = path.dirname(new URL(import.meta.url).pathname);
const MOBILE = path.join(HERE, "..");

test("sidebar width stays compact and never grows by the left safe-area inset", () => {
  assert.equal(PHONE_SIDEBAR_CONTENT, 140);
  assert.equal(PHONE_SIDEBAR_ROW, 28);
  assert.equal(PHONE_SIDEBAR_PAD, 18);
  assert.equal(PHONE_CONTENT_PAD, 12);
  assert.equal(phoneSidebarWidth(0), 140);
  assert.equal(phoneSidebarWidth(59), 140);
  assert.equal(phoneSidebarPadLeft(59), 18);
  assert.ok(phoneSidebarPadLeft(59) <= 22);
  assert.equal(phoneSidebarContentWidth(phoneSidebarWidth(59), 59), 140);
  assert.equal(phoneHudPad(59), 24);
  assert.equal(phoneHudPad(0), 12);
});

test("landscape shell is edge-to-edge with no outer left gutter", () => {
  const layout = fs.readFileSync(path.join(MOBILE, "app/_layout.tsx"), "utf8");
  const tabs = fs.readFileSync(path.join(MOBILE, "src/PhoneTabBar.tsx"), "utf8");
  const bar = fs.readFileSync(path.join(MOBILE, "src/AppearanceStatusBar.tsx"), "utf8");
  assert.match(layout, /flexDirection: "row"/);
  assert.match(layout, /<PhoneTabBar \/>/);
  assert.match(layout, /testID="phone-main-content"/);
  assert.doesNotMatch(layout, /paddingLeft: railHidden \? ins\.left/);
  assert.doesNotMatch(layout, /paddingRight: ins\.right/);
  assert.doesNotMatch(layout, /paddingBottom: ins\.bottom/);
  assert.match(tabs, /phoneSidebarWidth\(\)/);
  assert.match(tabs, /phoneSidebarPadLeft\(\)/);
  assert.doesNotMatch(tabs, /paddingLeft: ins\.left/);
  assert.match(tabs, /flexShrink: 0/);
  assert.doesNotMatch(tabs, /width: 88/);
  assert.doesNotMatch(layout, /position:\s*["']absolute["']/);
  assert.match(bar, /<StatusBar hidden/);
});
