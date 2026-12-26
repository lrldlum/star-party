"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const WEBAPP = path.resolve(__dirname, "../../../backend/app/static/webapp");

const MARKERS = [
  "live-layout-frames-fill-window",
  "Real calibration",
  "Search the target catalog",
  "Create party on this target",
  "starboard-saved-picks",
  "coordinates-missing-warning",
  "No coordinates - not checked against the target",
  "close-party",
  "close-confirm",
  "party-closed-label",
  "reopen-party",
  "Close this party?",
  "showLivePill",
  "partyAfterLifecycle",
  "live-open-theater",
  "theater-live",
  "useTheaterMode",
  "stack-look-sliders",
  "stack-look-chip",
  "stack-look-reset",
];

function bundledJavaScript() {
  assert.equal(fs.existsSync(WEBAPP), true, WEBAPP);
  const chunks = [];
  const walk = (dir) => {
    for (const name of fs.readdirSync(dir)) {
      const file = path.join(dir, name);
      if (fs.statSync(file).isDirectory()) walk(file);
      else if (name.endsWith(".js")) chunks.push(fs.readFileSync(file, "utf8"));
    }
  };
  walk(WEBAPP);
  return chunks.join("\n");
}

test("shipped web bundle fills the Frames tab instead of a 390 px column", () => {
  const js = bundledJavaScript();
  for (const marker of MARKERS) {
    assert.ok(js.includes(marker), `shipped bundle is missing ${marker}`);
  }
});
