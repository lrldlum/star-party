import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { browseBucket, browseCoverUrl, browseMetaLine, featuredBrowseParty, groupBrowseParties, hoursLabel, onlineRigCount, tileActionLabel } from "../src/browseParties";

const HERE = path.dirname(new URL(import.meta.url).pathname);
const ROOT = path.join(HERE, "../..");

test("browse grouping splits live, scheduled club nights, and past parties", () => {
  const now = new Date("2026-12-26T18:00:00Z");
  const grouped = groupBrowseParties([
    { id: 1, status: "live" },
    { id: 2, status: "live", session_starts_at: "2026-12-27T02:00:00Z" },
    { id: 3, status: "closed" },
    { id: 4, status: "voting" },
  ], now);
  assert.deepEqual(grouped.live.map((party) => party.id), [1, 4]);
  assert.deepEqual(grouped.scheduled.map((party) => party.id), [2]);
  assert.deepEqual(grouped.past.map((party) => party.id), [3]);
  assert.equal(browseBucket({ id: 2, status: "live", session_starts_at: "2026-12-27T02:00:00Z" }, now), "scheduled");
  assert.equal(featuredBrowseParty(grouped.live.concat(grouped.scheduled), now)?.id, 1);
  assert.equal(tileActionLabel({ id: 2, status: "live", session_starts_at: "2026-12-27T02:00:00Z" }, false, now), "Reserve");
  assert.equal(tileActionLabel({ id: 1, status: "live" }), "Join");
});

test("browse metadata uses host, subs, integration, bortle and distance in a single line", () => {
  const line = browseMetaLine({
    id: 9,
    host: { display_name: "Ada" },
    stack: { accepted_count: 12, total_exposure: 5400 },
    members: [{ shooting: true, bortle: { bortle: 4 } }, { shooting: false, bortle: { bortle: 5 } }],
    distance_band_miles: 50,
  });
  assert.equal(hoursLabel(5400), "1.5 hr");
  assert.equal(onlineRigCount({ id: 9, members: [{ shooting: true }, { shooting: false }] }), 1);
  assert.match(line, /Host Ada/);
  assert.match(line, /12 subs/);
  assert.match(line, /1\.5 hr/);
  assert.match(line, /Bortle 4/);
  assert.match(line, /Within 50 mi/);
});

test("album covers prefer a live preview, then catalog artwork", () => {
  assert.equal(browseCoverUrl({ id: 1, stack: { preview_url: "/preview.jpg" }, target: { name: "M42" } }), "/preview.jpg");
  assert.match(browseCoverUrl({ id: 2, target: { name: "M42 · Orion Nebula" } }), /M42/);
});

test("Available Star Parties browse screens use Template C album tiles, Join pills, and sections", () => {
  const join = fs.readFileSync(path.join(HERE, "../src/StarboardJoin.tsx"), "utf8");
  const parties = fs.readFileSync(path.join(HERE, "../src/StarboardPartyList.tsx"), "utf8");
  const tile = fs.readFileSync(path.join(HERE, "../src/AlbumPartyTile.tsx"), "utf8");
  const phoneJoin = fs.readFileSync(path.join(HERE, "../app/party/join.tsx"), "utf8");
  const phoneList = fs.readFileSync(path.join(HERE, "../app/party/index.tsx"), "utf8");
  const phoneCard = fs.readFileSync(path.join(HERE, "../src/PhonePartyCard.tsx"), "utf8");
  const css = fs.readFileSync(path.join(ROOT, "backend/app/static/starboard/starboard.css"), "utf8");

  for (const source of [join, parties]) {
    assert.match(source, /sb-browse/);
    assert.match(source, /Available Star Parties/);
    assert.match(source, /Live Now/);
    assert.match(source, /Starting Tonight/);
    assert.match(source, /AlbumPartyTile/);
    assert.match(source, /FeaturedPartyHero/);
    assert.match(source, /BrowseToolbar/);
  }
  assert.match(tile, /Party or target/);
  assert.match(join, /sb-distance-filter/);
  assert.match(join, /rsvpParty/);
  assert.match(join, /join-card-\$\{party.id\}/);
  assert.match(parties, /Past Parties/);
  assert.match(parties, /party-card-\$\{party.id\}/);
  assert.match(tile, /join acc/);
  assert.match(tile, /LIVE/);
  assert.match(tile, /bpill/);
  assert.match(tile, /See All/);
  assert.match(phoneJoin, /Live Now/);
  assert.match(phoneJoin, /joinDirect/);
  assert.match(phoneJoin, /Starting Tonight/);
  assert.match(phoneJoin, /PhoneBrowseHero/);
  assert.match(phoneList, /Past Parties/);
  assert.match(phoneList, /PhoneBrowseHero/);
  assert.match(phoneList, /Create|create-party|Mobile Host/);
  assert.match(phoneCard, /LIVE/);
  assert.match(phoneCard, /#F2A65E|phone\.amber|amber/);
  assert.match(phoneCard, /useNightMode/);
  assert.match(phoneCard, /PhoneBrowseHero/);
  const tabs = fs.readFileSync(path.join(HERE, "../src/PhoneTabBar.tsx"), "utf8");
  assert.match(tabs, /chrome\.tabBar|chromeColors/);
  assert.match(tabs, /blur\(40px\) saturate\(160%\)/);

  assert.match(css, /#101216/);
  assert.match(css, /SF Pro Display/);
  assert.match(css, /--sb-sidebar: 216px/);
  assert.match(css, /height: 52px/);
  assert.match(css, /backdrop-filter: blur\(40px\) saturate\(160%\)/);
  assert.match(css, /filter: blur\(90px\) saturate\(185%\) brightness\(1\.12\)/);
  assert.match(css, /width: 172px/);
  assert.match(css, /font-size: 34px/);
  assert.match(css, /repeat\(5, minmax\(0, 1fr\)\)/);
  assert.match(css, /\.join\.acc/);
  assert.match(css, /#FF453A/);
  assert.match(css, /html\.night \.join\.acc/);
  assert.match(css, /@media \(max-width: 480px\)/);
  assert.match(css, /repeat\(2, minmax\(0, 1fr\)\)/);
  assert.match(css, /width: 96px/);
});
