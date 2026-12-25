"use strict";

// Desktop shell serves the Expo web export. These checks keep the Star Party
// contribute CTA, warning copy, and host GPU readiness strings in the source
// the window loads after a web rebuild.

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const ROOT = path.resolve(__dirname, "../../..");

function read(rel) {
  return fs.readFileSync(path.join(ROOT, rel), "utf8");
}

test("party room warns when subs or the rig are missing and uses Collect images from rig", () => {
  const room = read("mobile/app/party/[id].tsx");
  const copy = read("mobile/src/partyContribute.ts");
  assert.match(copy, /Collect images from rig/);
  assert.match(copy, /Start imaging on your rig first, then collect images from your rig/);
  assert.match(copy, /No subs loaded in this Star Party yet/);
  assert.doesNotMatch(copy, /No subs loaded under your profile/);
  assert.match(copy, /Not connected to your rig/);
  assert.match(room, /ContributeBanner/);
  assert.match(room, /COLLECT_IMAGES_LABEL/);
  assert.doesNotMatch(room, /Start imaging session/);
  assert.doesNotMatch(room, /Upload from ASIAIR/);
});

test("create and host pages surface GPU ready, CPU-only, and incapable warnings", () => {
  const create = read("mobile/app/party/create.tsx");
  const parties = read("mobile/app/party/index.tsx");
  const hostPage = read("host/web/static/index.html");
  const hostStatus = read("host/web/static/js/status.js");
  const py = read("backend/app/stacking_readiness.py");
  assert.match(create, /api\/host\/stacking/);
  assert.match(create, /HostReadinessCallout/);
  assert.match(parties, /HostReadinessBanner/);
  assert.match(hostPage, /host-readiness-warning/);
  assert.match(hostStatus, /readiness/);
  assert.match(py, /gpu_ready/);
  assert.match(py, /cpu_only/);
  assert.match(py, /incapable/);
  assert.match(py, /blocks_hosting/);
});
