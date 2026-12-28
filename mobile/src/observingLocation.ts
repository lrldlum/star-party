// Observing site for sky forecast. Saved profile location wins over GPS, then coarse IP.
// Never hardcodes a home coordinate.

import { webStore } from "./nightTheme";

export const LOCATION_STORE_KEY = "sp-observing-location";

export type ObservingLocation = {
  label: string;
  latitude: number;
  longitude: number;
  source: "profile" | "gps" | "ip";
};

export type GeocodeHit = {
  label: string;
  latitude: number;
  longitude: number;
};

export type ProfileSkyUser = {
  latitude?: number | null;
  longitude?: number | null;
  location_label?: string | null;
  location_name?: string | null;
  place_name?: string | null;
};

type Store = { getItem(key: string): string | null; setItem(key: string, value: string): void };

let nativeRaw: string | null = null;
let hydrated = false;

function memoryStore(): Store {
  return {
    getItem: () => nativeRaw,
    setItem: (_key, value) => { nativeRaw = value; },
  };
}

function store(): Store | null {
  return webStore() || memoryStore();
}

export function validCoord(lat: unknown, lon: unknown): boolean {
  if (lat == null || lon == null || lat === "" || lon === "") return false;
  const latitude = Number(lat);
  const longitude = Number(lon);
  return Number.isFinite(latitude) && Number.isFinite(longitude)
    && latitude >= -90 && latitude <= 90 && longitude >= -180 && longitude <= 180;
}

function parseStored(raw: string | null | undefined): ObservingLocation | null {
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as Partial<ObservingLocation>;
    if (!validCoord(parsed.latitude, parsed.longitude)) return null;
    return {
      label: String(parsed.label || "Saved site"),
      latitude: Number(parsed.latitude),
      longitude: Number(parsed.longitude),
      source: "profile",
    };
  } catch {
    return null;
  }
}

export function readLocalLocation(kv: Store | null = store()): ObservingLocation | null {
  try {
    return parseStored(kv?.getItem(LOCATION_STORE_KEY) ?? nativeRaw);
  } catch {
    return parseStored(nativeRaw);
  }
}

export function writeLocalLocation(location: ObservingLocation, kv?: Store | null): void {
  const payload = JSON.stringify({
    label: location.label,
    latitude: location.latitude,
    longitude: location.longitude,
    source: "profile",
  });
  const persistDefault = kv === undefined;
  const target = persistDefault ? store() : kv;
  if (persistDefault) nativeRaw = payload;
  try { target?.setItem(LOCATION_STORE_KEY, payload); } catch { /* private mode */ }
  if (persistDefault) void writeNative(payload);
}

export function resetLocationCacheForTests(): void {
  nativeRaw = null;
  hydrated = false;
  try { webStore()?.setItem(LOCATION_STORE_KEY, ""); } catch { /* private mode */ }
}

async function writeNative(payload: string): Promise<void> {
  try {
    const SecureStore = require("expo-secure-store") as { setItemAsync(k: string, v: string): Promise<void> };
    await SecureStore.setItemAsync(LOCATION_STORE_KEY, payload);
  } catch { /* native store optional in tests and web */ }
}

export async function hydrateLocalLocation(): Promise<ObservingLocation | null> {
  const existing = readLocalLocation();
  if (existing) {
    hydrated = true;
    return existing;
  }
  if (hydrated) return readLocalLocation();
  hydrated = true;
  try {
    const SecureStore = require("expo-secure-store") as { getItemAsync(k: string): Promise<string | null> };
    nativeRaw = await SecureStore.getItemAsync(LOCATION_STORE_KEY);
  } catch { /* web / tests */ }
  return readLocalLocation();
}

function placeLabel(user: ProfileSkyUser | null | undefined): string | null {
  if (!user) return null;
  for (const value of [user.location_label, user.location_name, user.place_name]) {
    if (typeof value === "string" && value.trim()) return value.trim();
  }
  return null;
}

export function profileLocation(user: ProfileSkyUser | null | undefined): ObservingLocation | null {
  if (!user || !validCoord(user.latitude, user.longitude)) return null;
  const local = readLocalLocation();
  const sameSite = local
    && Math.abs(local.latitude - Number(user.latitude)) < 0.0001
    && Math.abs(local.longitude - Number(user.longitude)) < 0.0001;
  return {
    label: (sameSite && local?.label) || placeLabel(user) || local?.label || "Saved site",
    latitude: Number(user.latitude),
    longitude: Number(user.longitude),
    source: "profile",
  };
}

export function savedObservingLocation(user?: ProfileSkyUser | null): ObservingLocation | null {
  return profileLocation(user) || readLocalLocation();
}

export function displayLocationLabel(user?: ProfileSkyUser | null): string {
  return savedObservingLocation(user)?.label || "Set observing location";
}

/** Saved profile / local site beats GPS, and GPS beats IP. */
export function pickObservingLocation(input: {
  profile?: ObservingLocation | null;
  local?: ObservingLocation | null;
  gps?: ObservingLocation | null;
  ip?: ObservingLocation | null;
}): ObservingLocation | null {
  return input.profile || input.local || input.gps || input.ip || null;
}

export async function searchPlaces(query: string, fetchImpl: typeof fetch = fetch): Promise<GeocodeHit[]> {
  const name = query.trim();
  if (!name) return [];
  const url = `https://geocoding-api.open-meteo.com/v1/search?name=${encodeURIComponent(name)}&count=5&language=en&format=json`;
  const response = await fetchImpl(url);
  if (!response.ok) return [];
  const body = await response.json() as { results?: Array<{ name?: string; admin1?: string; country?: string; latitude?: number; longitude?: number }> };
  return (body.results || []).flatMap((row) => {
    if (!validCoord(row.latitude, row.longitude)) return [];
    const label = [row.name, row.admin1, row.country].filter(Boolean).join(", ");
    return [{ label: label || name, latitude: Number(row.latitude), longitude: Number(row.longitude) }];
  });
}

type LocationModule = {
  requestForegroundPermissionsAsync(): Promise<{ status: string }>;
  getForegroundPermissionsAsync(): Promise<{ status: string }>;
  getCurrentPositionAsync(opts?: { accuracy?: number }): Promise<{ coords: { latitude: number; longitude: number } }>;
  getLastKnownPositionAsync?(opts?: { maxAge?: number }): Promise<{ coords: { latitude: number; longitude: number } } | null>;
};

function loadLocationModule(): LocationModule | null {
  try {
    const Location = require("expo-location") as LocationModule | null;
    if (!Location || typeof Location.getCurrentPositionAsync !== "function") return null;
    return Location;
  } catch {
    return null;
  }
}

function fromCoords(latitude: unknown, longitude: unknown): ObservingLocation | null {
  if (!validCoord(latitude, longitude)) return null;
  return { label: "Current location", latitude: Number(latitude), longitude: Number(longitude), source: "gps" };
}

/** GPS lookup. Automatic forecast fallback never prompts; the Profile button may prompt. */
export async function readGpsLocation(opts: { prompt?: boolean } = {}): Promise<ObservingLocation | null> {
  const prompt = opts.prompt === true;
  const web = typeof (globalThis as { document?: unknown }).document !== "undefined";
  if (web) {
    try {
      const geo = (globalThis as { navigator?: { geolocation?: Geolocation } }).navigator?.geolocation;
      if (geo) {
        const position = await new Promise<GeolocationPosition>((resolve, reject) => {
          geo.getCurrentPosition(resolve, reject, { enableHighAccuracy: false, timeout: 8000, maximumAge: 300000 });
        });
        return fromCoords(position.coords.latitude, position.coords.longitude);
      }
    } catch { /* permission denied or unavailable */ }
    if (!prompt) return null;
  }
  try {
    const Location = loadLocationModule();
    if (!Location) return null;
    const permission = prompt
      ? await Location.requestForegroundPermissionsAsync()
      : await Location.getForegroundPermissionsAsync();
    if (permission?.status !== "granted") return null;
    try {
      const last = Location.getLastKnownPositionAsync ? await Location.getLastKnownPositionAsync({ maxAge: 300000 }) : null;
      const cached = last ? fromCoords(last.coords.latitude, last.coords.longitude) : null;
      if (cached) return cached;
    } catch { /* last known is optional */ }
    const position = await Location.getCurrentPositionAsync({});
    return fromCoords(position?.coords?.latitude, position?.coords?.longitude);
  } catch {
    return null;
  }
}

export async function readIpLocation(fetchImpl: typeof fetch = fetch): Promise<ObservingLocation | null> {
  const urls = ["https://ipwho.is/", "https://get.geojs.io/v1/ip/geo.json"];
  for (const url of urls) {
    try {
      const response = await fetchImpl(url);
      if (!response.ok) continue;
      const body = await response.json() as { success?: boolean; city?: string; region?: string; latitude?: number | string; longitude?: number | string };
      if (body.success === false) continue;
      if (!validCoord(body.latitude, body.longitude)) continue;
      const label = [body.city, body.region].filter(Boolean).join(", ") || "Approximate location";
      return { label, latitude: Number(body.latitude), longitude: Number(body.longitude), source: "ip" };
    } catch { /* try the next coarse lookup */ }
  }
  return null;
}

export async function resolveObservingLocation(opts: {
  user?: ProfileSkyUser | null;
  allowGps?: boolean;
  gps?: ObservingLocation | null;
  fetchImpl?: typeof fetch;
} = {}): Promise<ObservingLocation | null> {
  await hydrateLocalLocation();
  const saved = pickObservingLocation({
    profile: profileLocation(opts.user),
    local: readLocalLocation(),
  });
  if (saved) return saved;
  const gps = opts.allowGps === false
    ? null
    : (opts.gps !== undefined ? opts.gps : await readGpsLocation({ prompt: false }));
  if (gps) return gps;
  return readIpLocation(opts.fetchImpl);
}

export async function saveObservingLocation(location: ObservingLocation): Promise<ObservingLocation> {
  const saved: ObservingLocation = {
    label: String(location.label || "Saved site").trim() || "Saved site",
    latitude: location.latitude,
    longitude: location.longitude,
    source: "profile",
  };
  writeLocalLocation(saved);
  try {
    const { api } = await import("./api");
    await api("/api/me/location", {
      method: "PUT",
      body: JSON.stringify({ latitude: saved.latitude, longitude: saved.longitude }),
    });
  } catch { /* local profile storage still drives the forecast if the API is offline */ }
  return saved;
}
