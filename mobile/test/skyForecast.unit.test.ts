import test from "node:test";
import assert from "node:assert/strict";
import {
  formatForecast,
  moonIlluminationPercent,
  parseOpenMeteo,
  parseSevenTimer,
  seeingArcsec,
  seeingFromWinds,
  transparencyPercent,
} from "../src/skyForecastMath";
import {
  displayLocationLabel,
  pickObservingLocation,
  profileLocation,
  readLocalLocation,
  resetLocationCacheForTests,
  resolveObservingLocation,
  searchPlaces,
  validCoord,
  writeLocalLocation,
  type ObservingLocation,
} from "../src/observingLocation";

function memoryStore() {
  const memory = new Map<string, string>();
  return {
    getItem: (key: string) => memory.get(key) ?? null,
    setItem: (key: string, value: string) => { memory.set(key, value); },
  };
}

test("moon illumination stays within 0-100 and changes across the month", () => {
  const a = moonIlluminationPercent(new Date("2026-12-27T00:00:00Z"));
  const b = moonIlluminationPercent(new Date("2026-12-20T00:00:00Z"));
  assert.ok(a >= 0 && a <= 100);
  assert.ok(b >= 0 && b <= 100);
  assert.notEqual(a, b);
});

test("Open-Meteo and 7Timer parsers read live cloud, seeing, and transparency", () => {
  const meteo = parseOpenMeteo({
    current: { cloud_cover: 42, visibility: 18000, relative_humidity_2m: 55, wind_speed_10m: 3 },
    hourly: { wind_speed_250hPa: [28] },
  });
  assert.equal(meteo.cloud, 42);
  assert.equal(meteo.visibilityM, 18000);
  const timer = parseSevenTimer({ dataseries: [{ cloudcover: 3, seeing: 3, transparency: 2 }] });
  assert.equal(timer.cloud, 25);
  assert.equal(seeingArcsec(timer.seeing), "1.0\"");
  assert.equal(transparencyPercent({ index: timer.transparency }), "89%");
  assert.equal(seeingFromWinds(3, 28)?.endsWith("\""), true);
});

test("forecast formatting keeps moon available when weather is offline", () => {
  const row = formatForecast({ moon: 80 });
  assert.equal(row.cloud, "—");
  assert.equal(row.moon, "80%");
  assert.equal(row.bortle, "—");
});

test("saved profile location wins over GPS and IP fallbacks", () => {
  const profile: ObservingLocation = { label: "Observatory", latitude: 32.2, longitude: -110.9, source: "profile" };
  const gps: ObservingLocation = { label: "Current location", latitude: 33, longitude: -111, source: "gps" };
  const ip: ObservingLocation = { label: "Approximate location", latitude: 34, longitude: -112, source: "ip" };
  assert.equal(pickObservingLocation({ profile, gps, ip })?.label, "Observatory");
  assert.equal(pickObservingLocation({ gps, ip })?.source, "gps");
  assert.equal(pickObservingLocation({ ip })?.source, "ip");
  assert.equal(profileLocation({ latitude: 32.2, longitude: -110.9 })?.source, "profile");
  assert.equal(validCoord(91, 0), false);
  assert.equal(validCoord(null, null), false);
  assert.equal(profileLocation({ latitude: null, longitude: null }), null);
});

test("local observing location persists and city search maps geocoder hits", async () => {
  const kv = memoryStore();
  writeLocalLocation({ label: "Dark site", latitude: 31.9, longitude: -109.2, source: "profile" }, kv);
  assert.equal(readLocalLocation(kv)?.label, "Dark site");
  const hits = await searchPlaces("10001", (async () => ({
    ok: true,
    json: async () => ({ results: [{ name: "New York", admin1: "New York", country: "United States", latitude: 40.71, longitude: -74.01 }] }),
  })) as unknown as typeof fetch);
  assert.equal(hits[0]?.label.includes("New York"), true);
  assert.equal(hits[0]?.latitude, 40.71);
});

test("saved profile location is used before GPS or IP lookups", async () => {
  resetLocationCacheForTests();
  let lookups = 0;
  const fetchImpl = (async () => {
    lookups += 1;
    return { ok: true, json: async () => ({ city: "Fallback", latitude: 10, longitude: 10 }) };
  }) as unknown as typeof fetch;
  const resolved = await resolveObservingLocation({
    user: { latitude: 32.2, longitude: -110.9, location_label: "Club site" },
    gps: { label: "Current location", latitude: 33, longitude: -111, source: "gps" },
    fetchImpl,
  });
  assert.equal(resolved?.source, "profile");
  assert.equal(resolved?.label, "Club site");
  assert.equal(lookups, 0);
  assert.equal(displayLocationLabel({ latitude: 32.2, longitude: -110.9, location_label: "Club site" }), "Club site");
});

test("locally persisted profile location beats GPS fallback", async () => {
  resetLocationCacheForTests();
  writeLocalLocation({ label: "Backyard pad", latitude: 31.9, longitude: -109.2, source: "profile" });
  const resolved = await resolveObservingLocation({
    user: { latitude: null, longitude: null },
    gps: { label: "Current location", latitude: 33, longitude: -111, source: "gps" },
    fetchImpl: (async () => ({ ok: true, json: async () => ({ city: "Nope", latitude: 1, longitude: 1 }) })) as unknown as typeof fetch,
  });
  assert.equal(resolved?.source, "profile");
  assert.equal(resolved?.label, "Backyard pad");
  resetLocationCacheForTests();
});

test("unset profile falls back to GPS, then coarse IP", async () => {
  resetLocationCacheForTests();
  const gps = await resolveObservingLocation({
    user: { latitude: null, longitude: null },
    gps: { label: "Current location", latitude: 33, longitude: -111, source: "gps" },
    fetchImpl: (async () => ({ ok: true, json: async () => ({ city: "Nope", latitude: 1, longitude: 1 }) })) as unknown as typeof fetch,
  });
  assert.equal(gps?.source, "gps");
  const ip = await resolveObservingLocation({
    allowGps: false,
    fetchImpl: (async (url: string) => ({
      ok: true,
      json: async () => url.includes("ipwho")
        ? { success: true, city: "Tucson", region: "Arizona", latitude: 32.22, longitude: -110.97 }
        : { latitude: 0, longitude: 0 },
    })) as unknown as typeof fetch,
  });
  assert.equal(ip?.source, "ip");
  assert.equal(ip?.label.includes("Tucson"), true);
});
