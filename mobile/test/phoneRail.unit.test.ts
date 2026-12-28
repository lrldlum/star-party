// iPhone landscape sidebar stays compact, bleeds to the physical left edge, and pads past the Dynamic Island.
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

test("sidebar width grows by the left safe-area inset and pads inner content", () => {
  assert.equal(PHONE_SIDEBAR_CONTENT, 132);
  assert.equal(PHONE_SIDEBAR_ROW, 26);
  assert.equal(PHONE_SIDEBAR_PAD, 10);
  assert.equal(PHONE_CONTENT_PAD, 12);
  assert.equal(phoneSidebarWidth(0), 132);
  assert.equal(phoneSidebarWidth(59), 191);
  assert.equal(phoneSidebarPadLeft(0), 10);
  assert.equal(phoneSidebarPadLeft(59), 59);
  assert.equal(phoneSidebarContentWidth(phoneSidebarWidth(59), 59), 132);
  assert.equal(phoneHudPad(59), 59);
  assert.equal(phoneHudPad(0), 12);
});

test("landscape shell is edge-to-edge with no outer left gutter", () => {
  const layout = fs.readFileSync(path.join(MOBILE, "app/_layout.tsx"), "utf8");
  const tabs = fs.readFileSync(path.join(MOBILE, "src/PhoneTabBar.tsx"), "utf8");
  const bar = fs.readFileSync(path.join(MOBILE, "src/AppearanceStatusBar.tsx"), "utf8");
  const live = fs.readFileSync(path.join(MOBILE, "app/party/[id].tsx"), "utf8");
  assert.match(layout, /flexDirection: "row"/);
  assert.match(layout, /<PhoneTabBar \/>/);
  assert.match(layout, /testID="phone-main-content"/);
  assert.doesNotMatch(layout, /paddingLeft: railHidden \? ins\.left/);
  assert.match(layout, /paddingRight: live \|\| isDesktopHostShell\(\) \? 0 : ins\.right/);
  assert.doesNotMatch(layout, /paddingBottom: ins\.bottom/);
  assert.match(tabs, /phoneSidebarWidth\(ins\.left\)/);
  assert.match(tabs, /phoneSidebarPadLeft\(ins\.left\)/);
  assert.doesNotMatch(tabs, /paddingLeft: ins\.left/);
  assert.match(tabs, /flexShrink: 0/);
  assert.doesNotMatch(tabs, /width: 88/);
  assert.doesNotMatch(layout, /position:\s*["']absolute["']/);
  assert.match(bar, /<StatusBar hidden/);
  assert.match(live, /phoneHudPad\(ins\.left\)/);
  assert.match(live, /phoneHudPad\(ins\.right\)/);
  assert.match(live, /live-dashboard-canvas|live-hud/);
});
