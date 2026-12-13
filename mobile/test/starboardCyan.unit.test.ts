import test from "node:test";
import assert from "node:assert/strict";
import { isDesktopStarboard, STARBOARD_CYAN } from "../src/theme";

test("desktop Starboard shell is detected from the desktop meta tag only", () => {
  assert.equal(isDesktopStarboard({ querySelector: (s: string) => (s.includes("starparty-desktop") ? {} : null) }), true);
  assert.equal(isDesktopStarboard({ querySelector: () => null }), false);
  assert.equal(isDesktopStarboard(undefined), false);
  assert.equal(STARBOARD_CYAN.toLowerCase(), "#21dce8");
});
