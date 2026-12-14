"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const MARKER = "live-layout-frames-fill-window";
const WEBAPP = path.resolve(__dirname, "../../../backend/app/static/webapp");

test("shipped web bundle fills the Frames tab instead of a 390 px column", () => {
  assert.equal(fs.existsSync(WEBAPP), true, WEBAPP);
  const hits = [];
  const walk = (dir) => {
    for (const name of fs.readdirSync(dir)) {
      const file = path.join(dir, name);
      if (fs.statSync(file).isDirectory()) walk(file);
      else if (name.endsWith(".js") && fs.readFileSync(file, "utf8").includes(MARKER)) hits.push(file);
    }
  };
  walk(WEBAPP);
  assert.ok(hits.length > 0, `shipped bundle is missing ${MARKER}`);
});
