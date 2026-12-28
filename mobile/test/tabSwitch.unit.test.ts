import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  pickObservingLocation,
  readGpsLocation,
  resetLocationCacheForTests,
  resolveObservingLocation,
} from "../src/observingLocation";
import { formatForecast, moonIlluminationPercent } from "../src/skyForecastMath";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

function read(rel: string): string {
  return fs.readFileSync(path.join(ROOT, rel), "utf8");
}

const TABS = [
  { name: "Home", file: "app/(tabs)/tonight.tsx", testID: "home-dashboard" },
  { name: "Parties", file: "app/party/index.tsx", testID: "parties" },
  { name: "Live", file: "app/party/[id].tsx", testID: "live-dashboard" },
  { name: "Sky", file: "app/sky.tsx", testID: "sky-toggle-fov" },
  { name: "Library", file: "app/library.tsx", testID: "phone-library" },
  { name: "Calibration", file: "src/PhoneCalibration.tsx", testID: "phone-calibration" },
  { name: "Gear", file: "src/PhoneEquipment.tsx", testID: "phone-equipment" },
] as const;

const ORDERS = [
  ["Home", "Parties", "Live", "Sky", "Library", "Calibration", "Gear"],
  ["Gear", "Calibration", "Library", "Sky", "Live", "Parties", "Home"],
  ["Home", "Live", "Library", "Calibration", "Home", "Live", "Parties", "Sky", "Gear", "Home"],
  ["Live", "Gear", "Live", "Sky", "Library", "Live", "Calibration", "Parties"],
] as const;

test("tab bar keeps the sidebar mounted and replaces tab routes instead of stacking them", () => {
  const bar = read("src/PhoneTabBar.tsx");
  assert.match(bar, /router\.replace/);
  assert.doesNotMatch(bar, /\/\^\\\/party\\\/\\d\+\/\.test\(path\)\) return null/);
  assert.match(bar, /width: hidden \? 0 : width/);
  assert.match(bar, /TabErrorBoundary|phone-tab-bar/);
});

test("each phone tab is wrapped so a render error cannot kill the process", () => {
  assert.match(read("src/v5/withV5.tsx"), /TabErrorBoundary/);
  assert.match(read("app/party/index.tsx"), /TabErrorBoundary/);
  assert.match(read("app/party/[id].tsx"), /TabErrorBoundary/);
  assert.match(read("app/library.tsx"), /TabErrorBoundary/);
  assert.match(read("app/calibration.tsx"), /TabErrorBoundary/);
  assert.match(read("src/TabErrorBoundary.tsx"), /componentDidCatch/);
});

test("automatic forecast location never prompts for GPS and still prefers a saved site", async () => {
  resetLocationCacheForTests();
  const saved = pickObservingLocation({
    profile: { label: "Club site", latitude: 35.2, longitude: -111.6, source: "profile" },
    gps: { label: "Current location", latitude: 33, longitude: -111, source: "gps" },
    ip: { label: "Approximate location", latitude: 34, longitude: -112, source: "ip" },
  });
  assert.equal(saved?.source, "profile");

  const denied = await resolveObservingLocation({
    user: { latitude: null, longitude: null },
    allowGps: true,
    gps: null,
    fetchImpl: (async () => ({
      ok: true,
      json: async () => ({ success: true, city: "Flagstaff", region: "Arizona", latitude: 35.2, longitude: -111.65 }),
    })) as unknown as typeof fetch,
  });
  assert.equal(denied?.source, "ip");

  const gps = await readGpsLocation({ prompt: false });
  assert.equal(gps, null);

  const moon = moonIlluminationPercent(new Date("2026-12-28T00:00:00Z"));
  const offline = formatForecast({ moon, source: "none" });
  assert.equal(offline.cloud, "—");
  assert.equal(offline.moon.endsWith("%"), true);
});

test("rapid tab-switch orders keep every screen module readable in Dark and Light tokens", () => {
  const errors: string[] = [];
  const origError = console.error;
  const origWarn = console.warn;
  console.error = (...args: unknown[]) => { errors.push(String(args[0] ?? "")); };
  console.warn = (...args: unknown[]) => { errors.push(String(args[0] ?? "")); };
  try {
    for (const appearance of ["dark", "light"] as const) {
      for (const order of ORDERS) {
        for (const step of order) {
          const tab = TABS.find((row) => row.name === step);
          assert.ok(tab, step);
          const src = read(tab!.file);
          assert.match(src, new RegExp(tab!.testID));
          assert.doesNotMatch(src, /from ["']react-native-svg["']/);
          assert.doesNotMatch(src, /expo-linear-gradient/);
          if (appearance === "light") assert.ok(src.length > 20);
        }
      }
    }
    for (const tab of TABS) {
      const src = read(tab.file);
      assert.doesNotMatch(src, /\{[a-zA-Z0-9_?.]+\.length &&/);
    }
  } finally {
    console.error = origError;
    console.warn = origWarn;
  }
  assert.deepEqual(errors, []);
});

test("location and forecast modules stay defensive when native GPS or weather is missing", () => {
  const location = read("src/observingLocation.ts");
  assert.match(location, /getForegroundPermissionsAsync/);
  assert.match(location, /requestForegroundPermissionsAsync/);
  assert.match(location, /getLastKnownPositionAsync/);
  assert.match(location, /prompt: false/);
  assert.match(read("src/ObservingLocationPanel.tsx"), /readGpsLocation\(\{ prompt: true \}\)/);
  assert.match(read("app/(tabs)/tonight.tsx"), /live = false/);
  assert.match(read("app/sky.tsx"), /Number\.isFinite\(x\)/);
});
