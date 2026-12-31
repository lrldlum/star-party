// Live tonight metrics: Open-Meteo / Star Party forecast, 7Timer seeing, offline moon math, Bortle lookup.
import { api } from "./api";
import { hydrateLocalLocation, resolveObservingLocation, type ObservingLocation } from "./observingLocation";
import {
  formatForecast,
  moonIlluminationPercent,
  moonPhaseCycle,
  parseOpenMeteo,
  parseSevenTimer,
  seeingArcsec,
  seeingFromWinds,
  transparencyPercent,
  type MoonPhaseName,
} from "./skyForecastMath";
import { DEV_FORECAST_KEY, DEV_FORECAST_PRESETS, readDevForecastKey } from "./skyTileConfig";

export {
  formatForecast,
  moonIlluminationPercent,
  moonPhaseCycle,
  parseOpenMeteo,
  parseSevenTimer,
  seeingArcsec,
  seeingFromWinds,
  transparencyPercent,
} from "./skyForecastMath";
export type { MoonPhaseName } from "./skyForecastMath";

export const FORECAST_CACHE_MS = 15 * 60 * 1000;

export type LiveForecast = {
  cloud: string;
  transparency: string;
  seeing: string;
  moon: string;
  bortle: string;
  locationLabel: string;
  source: ObservingLocation["source"] | "none";
  cloudPct: number | null;
  moonPct: number;
  moonCycle: number;
  moonPhase: MoonPhaseName;
  bortleNum: number | null;
};

function readStoredDevForecast(): string | null {
  try {
    return (globalThis as { localStorage?: { getItem(key: string): string | null } }).localStorage?.getItem(DEV_FORECAST_KEY) ?? null;
  } catch {
    return null;
  }
}

export function applyDevForecast(base: LiveForecast, search = "", stored: string | null = readStoredDevForecast()): LiveForecast {
  const href = search || (typeof location !== "undefined" ? location.search : "");
  const key = readDevForecastKey(href, stored);
  if (!key) return base;
  const preset = DEV_FORECAST_PRESETS[key];
  return {
    ...base,
    ...formatForecast({
      cloud: preset.cloud,
      transparency: preset.transparency,
      seeing: preset.seeing,
      moon: preset.moonPct,
      moonCycle: preset.moonCycle,
      bortle: preset.bortle,
      locationLabel: base.locationLabel,
      source: base.source,
    }),
  };
}

type CacheRow = { at: number; key: string; value: LiveForecast };
let cache: CacheRow | null = null;

function num(value: unknown): number | null {
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

function cacheKey(location: ObservingLocation): string {
  return `${location.latitude.toFixed(2)},${location.longitude.toFixed(2)}`;
}

async function fetchJson(url: string, fetchImpl: typeof fetch): Promise<any | null> {
  try {
    const response = await fetchImpl(url);
    if (!response.ok) return null;
    return await response.json();
  } catch {
    return null;
  }
}

export async function loadLiveForecast(opts: {
  user?: { latitude?: number | null; longitude?: number | null; bortle?: number | null; estimated_bortle?: number | null; bortle_location?: string | null } | null;
  force?: boolean;
  fetchImpl?: typeof fetch;
  now?: Date;
} = {}): Promise<LiveForecast> {
  const fetchImpl = opts.fetchImpl || fetch;
  const now = opts.now || new Date();
  const moon = moonIlluminationPercent(now);
  const moonCycle = moonPhaseCycle(now);
  await hydrateLocalLocation();
  const location = await resolveObservingLocation({ user: opts.user, fetchImpl });
  if (!location) return applyDevForecast(formatForecast({ moon, moonCycle, source: "none" }));
  const key = cacheKey(location);
  if (!opts.force && cache && cache.key === key && Date.now() - cache.at < FORECAST_CACHE_MS) return applyDevForecast(cache.value);

  let cloud: number | null = null;
  let transparency: string | null = null;
  let seeing: string | null = null;
  let bortle: number | null = opts.user?.bortle ?? opts.user?.estimated_bortle ?? null;

  try {
    const body = await api(`/api/sky/forecast?lat=${encodeURIComponent(String(location.latitude))}&lon=${encodeURIComponent(String(location.longitude))}&nights=1`);
    const hour = (body?.hours || [])[0] || {};
    cloud = num(hour.cloud_cover);
    seeing = seeingArcsec(hour.seeing);
    transparency = transparencyPercent({ index: hour.transparency, visibilityM: hour.visibility_m, humidity: hour.relative_humidity_2m, cloud });
    if (body?.moon?.illumination != null) {
      // Prefer the offline moon math so the percent stays available even if the payload is stale.
    }
  } catch { /* fall through to public weather APIs */ }

  if (cloud == null || !seeing || !transparency) {
    const meteo = parseOpenMeteo(await fetchJson(
      `https://api.open-meteo.com/v1/forecast?latitude=${location.latitude}&longitude=${location.longitude}&current=cloud_cover,visibility,wind_speed_10m,relative_humidity_2m&hourly=cloud_cover,visibility,wind_speed_10m,relative_humidity_2m,wind_speed_250hPa,wind_speed_300hPa&forecast_days=1&wind_speed_unit=ms`,
      fetchImpl,
    ));
    const timer = parseSevenTimer(await fetchJson(
      `https://www.7timer.info/bin/api.pl?lon=${location.longitude}&lat=${location.latitude}&product=astro&output=json`,
      fetchImpl,
    ));
    if (cloud == null) cloud = meteo.cloud ?? timer.cloud;
    if (!seeing) seeing = seeingArcsec(timer.seeing) || seeingFromWinds(meteo.windMs, meteo.jetMs);
    if (!transparency) transparency = transparencyPercent({ index: timer.transparency, visibilityM: meteo.visibilityM, humidity: meteo.humidity, cloud });
  }

  if (bortle == null || location.source !== "profile") {
    try {
      const sky = await api(`/api/sky/bortle?lat=${encodeURIComponent(String(location.latitude))}&lon=${encodeURIComponent(String(location.longitude))}`);
      if (sky?.bortle != null) bortle = Number(sky.bortle);
    } catch { /* keep profile bortle if the lookup is down */ }
  }

  const value = formatForecast({ cloud, transparency, seeing, moon, moonCycle, bortle, locationLabel: location.label, source: location.source });
  cache = { at: Date.now(), key, value };
  return applyDevForecast(value);
}

export function clearForecastCache(): void {
  cache = null;
}
