import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { qrModules, qrSvg, qrSvgIsOffline } from "../src/qrSvg";
import { WALKUP_QR_HINT, WALKUP_QR_LABEL, walkupQrIsOffline, walkupQrPathLooksLocal, walkupQrSvg, walkupWatchUrl } from "../src/walkupQr";
import { NIGHT_KEY, memoryStore, readNightPref, writeNightPref } from "../src/nightTheme";

const HERE = path.dirname(new URL(import.meta.url).pathname);

test("offline QR SVG is generated locally with no third-party image URL", () => {
  const url = "https://party.example:8741/watch/sps_abcdefghijklmnopqrstuvwxyz123456";
  const svg = qrSvg(url);
  assert.match(svg, /^<svg /);
  assert.match(svg, /<rect /);
  assert.equal(svg.includes("qrserver"), false);
  assert.equal(svg.includes("chart.googleapis"), false);
  assert.equal(svg.includes("http://api"), false);
  assert.equal(qrSvgIsOffline(svg), true);
  assert.equal(walkupQrIsOffline(walkupQrSvg(url)), true);
  assert.equal(walkupQrPathLooksLocal(walkupQrSvg(url, true)), true);
  assert.ok(qrModules(url).length >= 21);
  assert.equal(WALKUP_QR_LABEL, "Walk-up QR");
  assert.equal(WALKUP_QR_HINT, "Scan to watch live — no login needed");
  assert.equal(walkupWatchUrl("https://party.example:8741/", { token: "sps_abc" }), "https://party.example:8741/watch/sps_abc");
});

test("QR modal markup supports open, close, fullscreen, and copy", () => {
  const modal = fs.readFileSync(path.join(HERE, "../src/WalkupQrModal.tsx"), "utf8");
  const live = fs.readFileSync(path.join(HERE, "../src/StarboardLive.tsx"), "utf8");
  const dash = fs.readFileSync(path.join(HERE, "../src/starboard/LiveDashboard.tsx"), "utf8");
  const room = fs.readFileSync(path.join(HERE, "../app/party/[id].tsx"), "utf8");
  const css = fs.readFileSync(path.join(HERE, "../../backend/app/static/starboard/starboard.css"), "utf8");
  assert.match(modal, /data-testid="walkup-qr-modal"/);
  assert.match(modal, /data-testid="walkup-qr-close"/);
  assert.match(modal, /data-testid="walkup-qr-fullscreen"/);
  assert.match(modal, /data-testid="walkup-qr-copy"/);
  assert.match(modal, /WALKUP_QR_HINT/);
  assert.match(fs.readFileSync(path.join(HERE, "../src/walkupQr.ts"), "utf8"), /Scan to watch live — no login needed/);
  assert.match(live, /walkup-qr-open/);
  assert.match(live, /walkup-qr-more/);
  assert.match(live, /WalkupQrModal/);
  assert.match(dash, /walkup-qr-open/);
  assert.match(live, /walkup-qr-more/);
  assert.match(room, /walkup-qr-open/);
  assert.match(css, /\.sb-walkup-layer \{[\s\S]*z-index: 40/);
  assert.match(css, /\.sb-live-more-panel \{[\s\S]*z-index: 30/);
  assert.match(css, /\.sb-close-layer \{[\s\S]*z-index: 40/);
});

test("spectator red-light toggle persists in localStorage with zero login", () => {
  const page = fs.readFileSync(path.join(HERE, "../../backend/app/templates/spectator.html"), "utf8");
  assert.match(page, /data-testid="spectator-red-light"/);
  assert.match(page, /Red-Light Mode/);
  assert.match(page, /localStorage\.setItem\("sp-night"/);
  assert.match(page, /credentials: "omit"/);
  assert.match(page, /data-testid="spectator-target-facts"/);
  assert.match(page, /No login needed/);
  assert.equal(page.includes("Sign in"), false);
  const store = memoryStore();
  writeNightPref(store, true);
  assert.equal(store.data[NIGHT_KEY], "1");
  assert.equal(readNightPref(store), true);
});
