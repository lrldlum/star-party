import assert from "node:assert/strict";
import test from "node:test";
import { formatPartyTime } from "../src/partyTime";

test("a UTC party instant is shown in America/New_York, not as the UTC clock", () => {
  const shown = formatPartyTime("2026-12-13T03:30:00.000Z", "America/New_York");
  assert.match(shown, /10:30|22:30/);
  assert.doesNotMatch(shown, /03:30|3:30 AM/);
});
