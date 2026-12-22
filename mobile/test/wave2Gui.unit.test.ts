import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const HERE = path.dirname(new URL(import.meta.url).pathname);

test("desktop party, library, timeline, and equipment screens are wired", () => {
  const parties = fs.readFileSync(path.join(HERE, "../app/party/index.tsx"), "utf8");
  const library = fs.readFileSync(path.join(HERE, "../app/library.tsx"), "utf8");
  const live = fs.readFileSync(path.join(HERE, "../src/StarboardLive.tsx"), "utf8");
  const equipment = fs.readFileSync(path.join(HERE, "../src/asiair/WindowsEquipment.tsx"), "utf8");
  const join = fs.readFileSync(path.join(HERE, "../src/StarboardJoin.tsx"), "utf8");
  assert.match(parties, /StarboardParties/);
  assert.match(library, /StarboardLibrary/);
  assert.match(live, /ContributorTimeline/);
  assert.match(live, /\/timeline/);
  assert.match(equipment, /Find ASIAIR/);
  assert.match(equipment, /Dark Flats/);
  assert.match(equipment, /calibration-card-\$\{item.kind\}/);
  assert.match(equipment, /darkflat/);
  assert.match(equipment, /Save Rig/);
  assert.match(join, /sb-party-card/);
  assert.equal(equipment.includes("synthetic flat"), false);
});

test("iPhone wave-2 screens use the phone cards, timeline, library, and equipment", () => {
  const parties = fs.readFileSync(path.join(HERE, "../app/party/index.tsx"), "utf8");
  const join = fs.readFileSync(path.join(HERE, "../app/party/join.tsx"), "utf8");
  const library = fs.readFileSync(path.join(HERE, "../app/library.tsx"), "utf8");
  const live = fs.readFileSync(path.join(HERE, "../app/party/[id].tsx"), "utf8");
  const equipment = fs.readFileSync(path.join(HERE, "../src/PhoneEquipment.tsx"), "utf8");
  const route = fs.readFileSync(path.join(HERE, "../app/asiair/index.tsx"), "utf8");
  const app = fs.readFileSync(path.join(HERE, "../app.json"), "utf8");
  assert.match(parties, /PhonePartyCard/);
  assert.match(parties, /isDesktopHostShell\(\)\) return <StarboardParties/);
  assert.match(join, /PhonePartyCard/);
  assert.match(join, /Discover & Join/);
  assert.match(library, /Stacks/);
  assert.match(library, /Export/);
  assert.match(library, /library-empty/);
  assert.match(live, /PhoneTimeline/);
  assert.match(live, /\/timeline/);
  assert.match(live, /PhoneImmersive/);
  assert.match(equipment, /Find ASIAIR/);
  assert.match(equipment, /Dark Flats/);
  assert.match(equipment, /calibration-card-\$\{item.kind\}/);
  assert.match(equipment, /Save Rig/);
  assert.equal(equipment.includes("synthetic flat"), false);
  assert.match(route, /PhoneEquipment/);
  assert.match(route, /WindowsEquipment/);
  assert.match(app, /"version": "1.0.3.4"/);
});
