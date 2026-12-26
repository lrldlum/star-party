import assert from "node:assert/strict";
import test from "node:test";
import fs from "node:fs";
import path from "node:path";

const HERE = path.dirname(new URL(import.meta.url).pathname);

test("close-party screens show the recap card and a Save / Share button", () => {
  const lifecycle = fs.readFileSync(path.join(HERE, "../src/PartyLifecycle.tsx"), "utf8");
  const live = fs.readFileSync(path.join(HERE, "../src/StarboardLive.tsx"), "utf8");
  const card = fs.readFileSync(path.join(HERE, "../src/PartyRecapCard.tsx"), "utf8");
  const starboard = fs.readFileSync(path.join(HERE, "../src/StarboardRecap.tsx"), "utf8");
  const share = fs.readFileSync(path.join(HERE, "../src/recapShare.ts"), "utf8");
  assert.match(lifecycle, /PartyRecapCard/);
  assert.match(live, /StarboardRecap/);
  assert.match(card, /party-recap-share/);
  assert.match(card, /Save \/ Share/);
  assert.match(starboard, /party-recap-share/);
  assert.match(starboard, /Save \/ Share/);
  assert.match(share, /\/recap\.png/);
});
