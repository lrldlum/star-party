import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const HERE = path.dirname(new URL(import.meta.url).pathname);

test("desktop party, library, timeline, and equipment screens are wired", () => {
  const partyRoute = fs.readFileSync(path.join(HERE, "../app/party/index.tsx"), "utf8");
  const library = fs.readFileSync(path.join(HERE, "../app/library.tsx"), "utf8");
  const live = fs.readFileSync(path.join(HERE, "../src/StarboardLive.tsx"), "utf8");
  const equipment = fs.readFileSync(path.join(HERE, "../src/asiair/WindowsEquipment.tsx"), "utf8");
  const join = fs.readFileSync(path.join(HERE, "../src/StarboardJoin.tsx"), "utf8");
  assert.match(partyRoute, /StarboardParties/);
  assert.match(library, /StarboardLibrary/);
  assert.match(live, /ContributorTimeline/);
  assert.match(live, /\/timeline/);
  assert.match(equipment, /Find ASIAIR/);
  assert.match(equipment, /Dark Flats/);
  assert.match(equipment, /calibration-card-\$\{item.kind\}/);
  assert.match(equipment, /darkflat/);
  assert.match(equipment, /Save Rig/);
  assert.match(join, /sb-party-card/);
  assert.match(join, /hostText/);
  const parties = fs.readFileSync(path.join(HERE, "../src/StarboardPartyList.tsx"), "utf8");
  assert.match(parties, /hostLine/);
  const timeline = fs.readFileSync(path.join(HERE, "../src/starboard/ContributorTimeline.tsx"), "utf8");
  assert.match(timeline, /=== 1 \? "rig" : "rigs"/);
  assert.equal(equipment.includes("synthetic flat"), false);
  const css = fs.readFileSync(path.join(HERE, "../../backend/app/static/starboard/starboard.css"), "utf8");
  assert.match(css, /\.sb-party-card-art \.sb-target-art figcaption/);
  assert.match(css, /\.sb-party-card-art, \.sb-library-thumb \{[^}]*overflow: hidden/);
});
