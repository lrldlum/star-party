import assert from "node:assert/strict";
import test from "node:test";
import fs from "node:fs";
import path from "node:path";

const HERE = path.dirname(new URL(import.meta.url).pathname);

test("Night Emergence export control is on recap, library, and the live More panel", () => {
  const recap = fs.readFileSync(path.join(HERE, "../src/StarboardRecap.tsx"), "utf8");
  const card = fs.readFileSync(path.join(HERE, "../src/PartyRecapCard.tsx"), "utf8");
  const library = fs.readFileSync(path.join(HERE, "../src/StarboardLibrary.tsx"), "utf8");
  const phoneLib = fs.readFileSync(path.join(HERE, "../app/library.tsx"), "utf8");
  const live = fs.readFileSync(path.join(HERE, "../src/StarboardLive.tsx"), "utf8");
  const control = fs.readFileSync(path.join(HERE, "../src/NightEmergenceExport.tsx"), "utf8");
  const more = fs.readFileSync(path.join(HERE, "../src/LiveMorePanel.tsx"), "utf8");
  assert.match(recap, /NightEmergenceExport/);
  assert.match(card, /NightEmergenceExport/);
  assert.match(library, /NightEmergenceExport/);
  assert.match(phoneLib, /NightEmergenceExport/);
  assert.match(live, /NightEmergenceExport/);
  assert.match(live, /LiveMorePanel/);
  assert.match(control, /night-emergence-export/);
  assert.match(control, /Export Night Emergence/);
  assert.match(control, /Rendering/);
  assert.match(control, /Download \/ Share/);
  assert.match(more, /zIndex: 30/);
});

test("Night Emergence paths and filenames stay party- or stack-scoped", () => {
  const api = fs.readFileSync(path.join(HERE, "../src/nightEmergence.ts"), "utf8");
  assert.match(api, /\/api\/parties\/\$\{encodeURIComponent\(String\(opts\.partyId\)\)\}\/timelapse/);
  assert.match(api, /\/api\/stacks\/\$\{encodeURIComponent\(String\(opts\.stackId\)\)\}\/timelapse/);
  assert.match(api, /night-emergence/);
});

test("export control reports rendering, ready, and error states", () => {
  const control = fs.readFileSync(path.join(HERE, "../src/NightEmergenceExport.tsx"), "utf8");
  const api = fs.readFileSync(path.join(HERE, "../src/nightEmergence.ts"), "utf8");
  assert.match(control, /startNightEmergence/);
  assert.match(control, /waitForNightEmergence/);
  assert.match(control, /saveOrShareNightEmergence/);
  assert.match(control, /night-emergence-error/);
  assert.match(control, /fetchNightEmergenceStatus/);
  assert.match(api, /\/timelapse/);
  assert.match(api, /download_url/);
});
