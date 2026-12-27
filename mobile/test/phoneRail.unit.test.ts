// iPhone landscape sidebar must widen by insets.left instead of clipping its labels.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {
  PHONE_SIDEBAR_CONTENT,
  PHONE_SIDEBAR_ROW,
  phoneSidebarContentWidth,
  phoneSidebarWidth,
} from "../src/phoneRail";

const HERE = path.dirname(new URL(import.meta.url).pathname);
const MOBILE = path.join(HERE, "..");

test("sidebar width grows by the left safe-area inset and keeps the full content column", () => {
  assert.equal(PHONE_SIDEBAR_CONTENT, 130);
  assert.equal(PHONE_SIDEBAR_ROW, 28);
  assert.equal(phoneSidebarWidth(0), 130);
  assert.equal(phoneSidebarWidth(59), 189);
  assert.equal(phoneSidebarContentWidth(phoneSidebarWidth(59), 59), 130);
  assert.ok(phoneSidebarContentWidth(phoneSidebarWidth(59), 59) >= 124);
});

test("landscape shell keeps the sidebar as a non-overlapping flex sibling of the main content", () => {
  const layout = fs.readFileSync(path.join(MOBILE, "app/_layout.tsx"), "utf8");
  const tabs = fs.readFileSync(path.join(MOBILE, "src/PhoneTabBar.tsx"), "utf8");
  assert.match(layout, /flexDirection: "row"/);
  assert.match(layout, /<PhoneTabBar \/>/);
  assert.match(layout, /testID="phone-main-content"/);
  assert.match(layout, /paddingRight: ins\.right/);
  assert.match(layout, /paddingBottom: ins\.bottom/);
  assert.match(tabs, /phoneSidebarWidth\(ins\.left\)/);
  assert.match(tabs, /paddingLeft: ins\.left/);
  assert.match(tabs, /flexShrink: 0/);
  assert.doesNotMatch(tabs, /width: 88/);
  assert.doesNotMatch(layout, /position:\s*["']absolute["']/);
});
