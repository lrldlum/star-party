// Pure forecast math and parsers. Kept free of React Native so unit tests can import it.

export function moonIlluminationPercent(when: Date = new Date()): number {
  const synodic = 29.530588853;
  const knownNewMoon = Date.UTC(2000, 0, 6, 18, 14, 0);
  const days = (when.getTime() - knownNewMoon) / 86400000;
  const phase = ((days % synodic) + synodic) % synodic / synodic;
  const illuminated = (1 - Math.cos(2 * Math.PI * phase)) / 2;
  return Math.max(0, Math.min(100, Math.round(illuminated * 100)));
}

const SEEING_ARCSEC = [0, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0];

export function seeingArcsec(index: number | null | undefined): string | null {
  if (index == null || !Number.isFinite(index)) return null;
  const slot = Math.max(1, Math.min(8, Math.round(index)));
  return `${SEEING_ARCSEC[slot].toFixed(1)}"`;
}

export function seeingFromWinds(surfaceMs: number | null, jetMs: number | null): string | null {
  if (surfaceMs == null && jetMs == null) return null;
  const shear = Math.abs((jetMs ?? 0) - (surfaceMs ?? 0));
  const arcsec = Math.max(0.5, Math.min(3.0, 0.6 + shear / 25));
  return `${arcsec.toFixed(1)}"`;
}

export function transparencyPercent(input: {
  index?: number | null;
  visibilityM?: number | null;
  humidity?: number | null;
  cloud?: number | null;
}): string | null {
  if (input.index != null && Number.isFinite(input.index)) {
    const slot = Math.max(1, Math.min(8, Math.round(input.index)));
    return `${Math.round(100 - (slot - 1) * (75 / 7))}%`;
  }
  if (input.visibilityM == null && input.humidity == null && input.cloud == null) return null;
  const vis = input.visibilityM == null ? 70 : Math.max(0, Math.min(100, (input.visibilityM / 24000) * 100));
  const humid = input.humidity == null ? 70 : Math.max(0, 100 - Math.max(0, input.humidity - 40));
  const cloud = input.cloud == null ? 80 : Math.max(0, 100 - input.cloud);
  return `${Math.round(vis * 0.5 + humid * 0.25 + cloud * 0.25)}%`;
}

function num(value: unknown): number | null {
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

export function parseOpenMeteo(body: any): { cloud: number | null; visibilityM: number | null; humidity: number | null; windMs: number | null; jetMs: number | null } {
  const current = body?.current || {};
  const hourly = body?.hourly || {};
  return {
    cloud: num(current.cloud_cover ?? hourly.cloud_cover?.[0]),
    visibilityM: num(current.visibility ?? hourly.visibility?.[0]),
    humidity: num(current.relative_humidity_2m ?? hourly.relative_humidity_2m?.[0]),
    windMs: num(current.wind_speed_10m ?? hourly.wind_speed_10m?.[0]),
    jetMs: num(hourly.wind_speed_250hPa?.[0] ?? hourly.wind_speed_300hPa?.[0]),
  };
}

export function parseSevenTimer(body: any): { cloud: number | null; seeing: number | null; transparency: number | null } {
  const row = (body?.dataseries || [])[0] || {};
  const cloudIndex = num(row.cloudcover);
  const bins = [0, 3, 12, 25, 37, 50, 62, 75, 87, 97];
  const cloud = cloudIndex == null ? null : bins[Math.max(1, Math.min(9, Math.round(cloudIndex)))];
  return { cloud, seeing: num(row.seeing), transparency: num(row.transparency) };
}

export function formatForecast(input: {
  cloud?: number | null;
  transparency?: string | null;
  seeing?: string | null;
  moon?: number | null;
  bortle?: number | null;
  locationLabel?: string;
  source?: "profile" | "gps" | "ip" | "none";
}) {
  return {
    cloud: input.cloud == null ? "—" : `${Math.round(input.cloud)}%`,
    transparency: input.transparency || "—",
    seeing: input.seeing || "—",
    moon: `${input.moon ?? moonIlluminationPercent()}%`,
    bortle: input.bortle == null ? "—" : String(input.bortle),
    locationLabel: input.locationLabel || "Location needed",
    source: input.source || "none",
  };
}
