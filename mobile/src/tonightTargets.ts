// Tonight's Best: rank catalog targets by altitude from the observer, darkness, brightness and size.
import { IMAGING_CATALOG, type ImagingTarget } from "./imagingCatalog";

export type ObserverLocation = { latitude: number; longitude: number };

export type TonightTarget = ImagingTarget & {
  altitudeNow: number;
  maxAltitude: number;
  hoursAbove30: number;
  score: number;
};

export type TonightBestResult =
  | { ok: false; reason: "missing_location"; targets: [] }
  | { ok: true; reason: null; targets: TonightTarget[] };

const DEG = Math.PI / 180;
const MIN_COUNT = 10;
const MAX_COUNT = 20;

export function hasObserverLocation(latitude: number | null | undefined, longitude: number | null | undefined): latitude is number {
  return latitude != null && longitude != null && Number.isFinite(latitude) && Number.isFinite(longitude)
    && latitude >= -90 && latitude <= 90 && longitude >= -180 && longitude <= 180;
}

export function julianDate(when: Date): number {
  return when.getTime() / 86400000 + 2440587.5;
}

/** Greenwich mean sidereal time in degrees. */
export function gmstDegrees(when: Date): number {
  const jd = julianDate(when);
  const t = (jd - 2451545.0) / 36525;
  const gmst = 280.46061837 + 360.98564736629 * (jd - 2451545.0) + 0.000387933 * t * t - (t * t * t) / 38710000;
  return ((gmst % 360) + 360) % 360;
}

export function altitudeDegrees(ra: number, dec: number, latitude: number, longitude: number, when: Date): number {
  const lst = (gmstDegrees(when) + longitude + 360) % 360;
  const ha = ((lst - ra) * DEG);
  const lat = latitude * DEG;
  const decR = dec * DEG;
  const sinAlt = Math.sin(lat) * Math.sin(decR) + Math.cos(lat) * Math.cos(decR) * Math.cos(ha);
  return Math.asin(Math.max(-1, Math.min(1, sinAlt))) / DEG;
}

function sunEquatorial(when: Date): { ra: number; dec: number } {
  const n = julianDate(when) - 2451545.0;
  const L = (280.460 + 0.9856474 * n) * DEG;
  const g = (357.528 + 0.9856003 * n) * DEG;
  const lambda = L + (1.915 * Math.sin(g) + 0.020 * Math.sin(2 * g)) * DEG;
  const eps = 23.439 * DEG;
  const ra = Math.atan2(Math.cos(eps) * Math.sin(lambda), Math.cos(lambda)) / DEG;
  const dec = Math.asin(Math.sin(eps) * Math.sin(lambda)) / DEG;
  return { ra: (ra + 360) % 360, dec };
}

export function sunAltitudeDegrees(latitude: number, longitude: number, when: Date): number {
  const sun = sunEquatorial(when);
  return altitudeDegrees(sun.ra, sun.dec, latitude, longitude, when);
}

function nightSamples(latitude: number, longitude: number, when: Date, hours = 14, stepHours = 0.5): Date[] {
  const samples: Date[] = [];
  const dark: Date[] = [];
  const steps = Math.round(hours / stepHours);
  for (let i = 0; i <= steps; i++) {
    const sample = new Date(when.getTime() + i * stepHours * 3600000);
    samples.push(sample);
    if (sunAltitudeDegrees(latitude, longitude, sample) < -6) dark.push(sample);
  }
  return dark.length ? dark : samples;
}

function brightnessScore(mag: number): number {
  return Math.max(0, 13 - mag) * 1.6;
}

function sizeScore(sizeArcmin: number): number {
  if (sizeArcmin >= 8 && sizeArcmin <= 120) return 4;
  if (sizeArcmin > 120) return 2.5;
  return 1.5;
}

export function scoreTonightTarget(target: ImagingTarget, latitude: number, longitude: number, when: Date): TonightTarget {
  const samples = nightSamples(latitude, longitude, when);
  const altitudes = samples.map((sample) => altitudeDegrees(target.ra, target.dec, latitude, longitude, sample));
  const maxAltitude = Math.max(...altitudes);
  const hoursAbove30 = altitudes.filter((alt) => alt >= 30).length * 0.5;
  const altitudeNow = altitudeDegrees(target.ra, target.dec, latitude, longitude, when);
  const score = Math.max(0, altitudeNow) * 1.15
    + hoursAbove30 * 6
    + Math.max(0, maxAltitude - 20) * 0.45
    + brightnessScore(target.mag)
    + sizeScore(target.sizeArcmin)
    + (altitudeNow >= 30 ? 8 : 0)
    - (altitudeNow < 15 ? 12 : 0);
  return {
    ...target,
    altitudeNow: Math.round(altitudeNow * 10) / 10,
    maxAltitude: Math.round(maxAltitude * 10) / 10,
    hoursAbove30: Math.round(hoursAbove30 * 10) / 10,
    score: Math.round(score * 10) / 10,
  };
}

export function tonightBest(options: {
  latitude?: number | null;
  longitude?: number | null;
  when?: Date;
  catalog?: ImagingTarget[];
  limit?: number;
}): TonightBestResult {
  const { latitude, longitude } = options;
  if (!hasObserverLocation(latitude, longitude) || longitude == null) {
    return { ok: false, reason: "missing_location", targets: [] };
  }
  const when = options.when ?? new Date();
  const catalog = options.catalog ?? IMAGING_CATALOG;
  const limit = Math.max(MIN_COUNT, Math.min(MAX_COUNT, options.limit ?? 18));
  const ranked = catalog
    .map((target) => scoreTonightTarget(target, latitude, longitude, when))
    .sort((a, b) => b.score - a.score || b.maxAltitude - a.maxAltitude);

  const pick = (floor: number) => ranked.filter((row) => row.maxAltitude >= floor);
  let chosen = pick(25);
  if (chosen.length < MIN_COUNT) chosen = pick(15);
  if (chosen.length < MIN_COUNT) chosen = pick(0);
  return { ok: true, reason: null, targets: chosen.slice(0, limit) };
}
