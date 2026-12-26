import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { WELCOME_LEDE, WELCOME_WORKS_WITH } from "../src/welcomeCopy";

const HERE = path.dirname(new URL(import.meta.url).pathname);

test("Welcome copy lists supported gear instead of ASIAIR-only wording", () => {
  assert.equal(
    WELCOME_WORKS_WITH,
    "Works with: ASIAIR, Seestar S50/S30, N.I.N.A., APT, StellarMate, StellaVita, EAGLE/PLAY, and FITS/XISF/TIFF subs",
  );
  assert.match(WELCOME_WORKS_WITH, /Seestar S50\/S30/);
  assert.match(WELCOME_WORKS_WITH, /N\.I\.N\.A\./);
  assert.match(WELCOME_WORKS_WITH, /FITS\/XISF\/TIFF/);
  assert.doesNotMatch(WELCOME_LEDE, /ASIAIR/);
});

test("mobile Welcome and Windows login both render the Works with line", () => {
  const welcome = fs.readFileSync(path.join(HERE, "../app/index.tsx"), "utf8");
  const login = fs.readFileSync(path.join(HERE, "../src/Starboard.tsx"), "utf8");
  // #128 replaced the mobile welcome route with the epic Home + Login page.
  assert.match(welcome, /EpicHomeLogin/);
  assert.match(login, /WELCOME_WORKS_WITH/);
  assert.match(login, /welcome-works-with/);
});

test("spectator live screens wire the plain-language toggle and catalog blurb", () => {
  const phone = fs.readFileSync(path.join(HERE, "../src/DashboardPanel.tsx"), "utf8");
  const desktop = fs.readFileSync(path.join(HERE, "../src/starboard/LiveDashboard.tsx"), "utf8");
  const room = fs.readFileSync(path.join(HERE, "../app/party/[id].tsx"), "utf8");
  const live = fs.readFileSync(path.join(HERE, "../src/StarboardLive.tsx"), "utf8");
  assert.match(phone, /plain-language-toggle|SpectatorGuide/);
  assert.match(phone, /Total exposure so far|uiLabel\("totalIntegration"/);
  assert.match(desktop, /plain-language-toggle/);
  assert.match(desktop, /target-blurb/);
  assert.match(desktop, /live-stack-explainer/);
  assert.match(room, /usePlainLanguage/);
  assert.match(live, /usePlainLanguage/);
});
