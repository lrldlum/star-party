"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const ROOT = path.resolve(__dirname, "../../..");

test("Windows desktop sources list Seestar S50 and S30", () => {
  const welcome = fs.readFileSync(path.join(ROOT, "mobile/src/welcomeCopy.ts"), "utf8");
  const ecosystems = fs.readFileSync(path.join(ROOT, "mobile/src/ecosystems.ts"), "utf8");
  const onboarding = fs.readFileSync(path.join(ROOT, "mobile/app/onboarding.tsx"), "utf8");
  const equipment = fs.readFileSync(path.join(ROOT, "mobile/src/asiair/WindowsEquipment.tsx"), "utf8");
  assert.match(welcome, /Seestar S50\/S30/);
  assert.match(ecosystems, /id: "seestar"/);
  assert.match(ecosystems, /Seestar S50/);
  assert.match(ecosystems, /Seestar S30/);
  assert.match(onboarding, /"seestar"/);
  assert.match(onboarding, /rig-profile-/);
  assert.match(equipment, /equipment-setup-prompt/);
});
