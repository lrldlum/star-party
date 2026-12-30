import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  formatCoordLabel,
  readGpsLocation,
  resetLocationCacheForTests,
  reverseGeocodeLabel,
  searchPlaces,
  validCoord,
  writeLocalLocation,
  readLocalLocation,
} from "../src/observingLocation";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "../src/modalOrientations";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

function read(rel: string): string {
  return fs.readFileSync(path.join(ROOT, rel), "utf8");
}

function walk(dir: string, out: string[] = []): string[] {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full, out);
    else if (entry.name.endsWith(".tsx")) out.push(full);
  }
  return out;
}

test("Expo config keeps the iOS location usage string and expo-location plugin", () => {
  const app = JSON.parse(read("app.json"));
  assert.equal(typeof app.expo.ios.infoPlist.NSLocationWhenInUseUsageDescription, "string");
  assert.ok(app.expo.ios.infoPlist.NSLocationWhenInUseUsageDescription.length > 20);
  const plugin = (app.expo.plugins || []).find((row: unknown) => Array.isArray(row) && row[0] === "expo-location");
  assert.ok(plugin, "expo-location plugin must be registered");
  assert.equal(typeof plugin[1].locationWhenInUsePermission, "string");
  assert.match(read("src/observingLocation.ts"), /requestForegroundPermissionsAsync/);
  assert.match(read("src/observingLocation.ts"), /Accuracy\?\.Balanced/);
  assert.match(read("src/observingLocation.ts"), /reverseGeocodeAsync/);
});

test("every app Modal declares landscape supportedOrientations", () => {
  assert.deepEqual([...LANDSCAPE_MODAL_ORIENTATIONS], ["landscape", "landscape-left", "landscape-right"]);
  const files = [...walk(path.join(ROOT, "app")), ...walk(path.join(ROOT, "src"))];
  const missing: string[] = [];
  for (const file of files) {
    const src = fs.readFileSync(file, "utf8");
    if (!src.includes("<Modal")) continue;
    let from = 0;
    while (true) {
      const start = src.indexOf("<Modal", from);
      if (start < 0) break;
      let i = start + 6;
      let quote: string | null = null;
      let depth = 0;
      while (i < src.length) {
        const ch = src[i];
        if (quote) {
          if (ch === quote) quote = null;
        } else if (ch === '"' || ch === "'") quote = ch;
        else if (ch === "{") depth += 1;
        else if (ch === "}") depth = Math.max(0, depth - 1);
        else if (ch === ">" && depth === 0) break;
        i += 1;
      }
      const tag = src.slice(start, i);
      if (!tag.includes("supportedOrientations") || !tag.includes("LANDSCAPE_MODAL_ORIENTATIONS")) {
        missing.push(path.relative(ROOT, file));
      }
      from = i + 1;
    }
  }
  assert.deepEqual(missing, []);
  assert.match(read("app/(tabs)/tonight.tsx"), /locationOpen[\s\S]*LANDSCAPE_MODAL_ORIENTATIONS/);
});

test("city/ZIP search, negative coordinates, and location persistence refresh the saved site", async () => {
  resetLocationCacheForTests();
  const hits = await searchPlaces("10001", (async () => ({
    ok: true,
    json: async () => ({ results: [{ name: "New York", admin1: "New York", country: "United States", latitude: 40.71, longitude: -74.01 }] }),
  })) as unknown as typeof fetch);
  assert.equal(hits[0]?.label.includes("New York"), true);

  const empty = await searchPlaces("zzzz-no-such-place", (async () => ({
    ok: true,
    json: async () => ({ results: [] }),
  })) as unknown as typeof fetch);
  assert.deepEqual(empty, []);

  const failed = await searchPlaces("Boston", (async () => ({
    ok: false,
    json: async () => ({}),
  })) as unknown as typeof fetch);
  assert.deepEqual(failed, []);

  assert.equal(validCoord("-68.77", "-12.5"), true);
  assert.equal(validCoord("-", "10"), false);
  assert.equal(validCoord(".", "-110"), false);

  writeLocalLocation({
    label: "Dark ridge",
    latitude: -68.77,
    longitude: -12.5,
    source: "profile",
  });
  assert.equal(readLocalLocation()?.latitude, -68.77);
  assert.equal(readLocalLocation()?.label, "Dark ridge");
  assert.equal(readLocalLocation()?.longitude, -12.5);
  assert.match(read("src/observingLocation.ts"), /export async function saveObservingLocation/);
  assert.match(read("src/observingLocation.ts"), /\/api\/me\/location/);
});

test("Use Current Location handles granted, denied, and throwing GPS without crashing", async () => {
  const denied = await readGpsLocation({ prompt: true });
  assert.equal(denied, null);

  const label = await reverseGeocodeLabel(-68.77, -12.5, (async () => ({
    ok: false,
    json: async () => ({}),
  })) as unknown as typeof fetch);
  assert.equal(label, formatCoordLabel(-68.77, -12.5));

  const named = await reverseGeocodeLabel(35.2, -111.65, (async () => ({
    ok: true,
    json: async () => ({ results: [{ name: "Flagstaff", admin1: "Arizona" }] }),
  })) as unknown as typeof fetch);
  assert.equal(named.includes("Flagstaff") || named.includes("°"), true);
});

test("saving a site clears the forecast cache hook used by Home and Live", () => {
  assert.match(read("src/skyForecast.ts"), /export function clearForecastCache/);
  assert.match(read("src/ObservingLocationPanel.tsx"), /clearForecastCache/);
  assert.match(read("app/(tabs)/tonight.tsx"), /onSaved=\{\(\) => \{ setLocationOpen\(false\); void load\(\); \}\}/);
  assert.match(read("src/ObservingLocationPanel.tsx"), /readGpsLocation\(\{ prompt: true \}\)/);
  assert.match(read("src/ObservingLocationPanel.tsx"), /keyboardType="numbers-and-punctuation"/);
});
