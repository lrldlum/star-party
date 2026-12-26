import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const HERE = path.dirname(new URL(import.meta.url).pathname);

test("desktop Settings is a left-aligned Starboard page with the existing actions", () => {
  const settings = fs.readFileSync(path.join(HERE, "../src/StarboardSettings.tsx"), "utf8");
  const route = fs.readFileSync(path.join(HERE, "../app/settings.tsx"), "utf8");
  const css = fs.readFileSync(path.join(HERE, "../../backend/app/static/starboard/starboard.css"), "utf8");
  assert.match(settings, /data-testid="starboard-settings"/);
  assert.match(settings, /Account & Profile/);
  assert.match(settings, /Observing Location/);
  assert.match(settings, /Host dashboard/);
  assert.match(settings, /Red night mode/);
  assert.match(settings, /\/tonight/);
  assert.match(settings, /\/sky/);
  assert.match(settings, /bortle/);
  assert.match(settings, /\/fields/);
  assert.match(settings, /\/api\/me\/location/);
  assert.match(settings, /Sign Out/);
  assert.equal(settings.includes("sb-home"), false);
  assert.match(route, /StarboardSettings/);
  assert.match(route, /PhoneSettings/);
  assert.match(css, /\.sb-settings \{[^}]*max-width: none/);
  assert.match(css, /\.sb-settings \{[^}]*text-align: left/);
  assert.equal(/\.sb-settings \{[^}]*margin-inline:\s*auto/.test(css), false);
  assert.equal(css.split("{").length, css.split("}").length);
});

test("phone Settings replaces the Profile redirect and stays reachable from More", () => {
  const route = fs.readFileSync(path.join(HERE, "../app/settings.tsx"), "utf8");
  const phone = fs.readFileSync(path.join(HERE, "../src/PhoneSettings.tsx"), "utf8");
  const more = fs.readFileSync(path.join(HERE, "../src/PhoneTabBar.tsx"), "utf8");
  assert.equal(route.includes('Redirect href="/profile"'), false);
  assert.match(phone, /phone-settings/);
  assert.match(phone, /Save location/);
  assert.match(phone, /Sign Out/);
  assert.match(phone, /Advanced/);
  assert.match(more, /href: "\/settings"/);
  assert.match(more, /label: "Settings"/);
});
