// Planetarium math for the desktop sky. Equator-of-date spherical astronomy.
// Azimuth runs from north through east. East is left on the chart.

const RAD = Math.PI / 180;
const SIDEREAL_DAY_S = 86164.0905;

export function wrap360(angle: number): number {
  return ((angle % 360) + 360) % 360;
}

export function wrap180(angle: number): number {
  return wrap360(angle + 180) - 180;
}

export function julianDay(when: Date): number {
  const year0 = when.getUTCFullYear();
  const month0 = when.getUTCMonth() + 1;
  const day = when.getUTCDate() + (when.getUTCHours() + (when.getUTCMinutes() + (when.getUTCSeconds() + when.getUTCMilliseconds() / 1000) / 60) / 60) / 24;
  let year = year0;
  let month = month0;
  if (month <= 2) { year -= 1; month += 12; }
  const century = Math.floor(year / 100);
  const gregorian = 2 - century + Math.floor(century / 4);
  return Math.floor(365.25 * (year + 4716)) + Math.floor(30.6001 * (month + 1)) + day + gregorian - 1524.5;
}

export function gmstDeg(when: Date): number {
  const jd = julianDay(when);
  const century = (jd - 2451545.0) / 36525.0;
  const gst = 280.46061837 + 360.98564736629 * (jd - 2451545.0) + 0.000387933 * century * century - century * century * century / 38710000.0;
  return wrap360(gst);
}

export function lstDeg(when: Date, lonDeg: number): number {
  return wrap360(gmstDeg(when) + lonDeg);
}

export function hourAngleDeg(raDeg: number, when: Date, lonDeg: number): number {
  return wrap180(lstDeg(when, lonDeg) - raDeg);
}

export function altazFromHa(haDeg: number, decDeg: number, latDeg: number): { altitude: number; azimuth: number } {
  const ha = haDeg * RAD, dec = decDeg * RAD, lat = latDeg * RAD;
  const sinAlt = Math.sin(lat) * Math.sin(dec) + Math.cos(lat) * Math.cos(dec) * Math.cos(ha);
  const alt = Math.asin(Math.max(-1, Math.min(1, sinAlt)));
  const cosAlt = Math.cos(alt);
  if (Math.abs(cosAlt) < 1e-12) return { altitude: alt / RAD, azimuth: 0 };
  const sinAz = -Math.sin(ha) * Math.cos(dec) / cosAlt;
  const cosAz = (Math.sin(dec) - Math.sin(alt) * Math.sin(lat)) / (cosAlt * Math.cos(lat));
  return { altitude: alt / RAD, azimuth: wrap360(Math.atan2(sinAz, cosAz) / RAD) };
}

export function altaz(raDeg: number, decDeg: number, latDeg: number, lonDeg: number, when: Date) {
  const ha = hourAngleDeg(raDeg, when, lonDeg);
  return { ...altazFromHa(ha, decDeg, latDeg), hourAngle: ha };
}

function cosHourAngle(latDeg: number, decDeg: number, horizonDeg: number): number | null {
  const lat = latDeg * RAD, dec = decDeg * RAD, horizon = horizonDeg * RAD;
  const denom = Math.cos(lat) * Math.cos(dec);
  if (Math.abs(denom) < 1e-12) return null;
  return (Math.sin(horizon) - Math.sin(lat) * Math.sin(dec)) / denom;
}

function eventTime(when: Date, haNow: number, haTarget: number): Date {
  const delta = wrap360(haTarget - haNow);
  return new Date(when.getTime() + delta / 360 * SIDEREAL_DAY_S * 1000);
}

export type RiseSet = {
  altitude: number;
  azimuth: number;
  rise: string | null;
  transit: string | null;
  set: string | null;
  circumpolar: "always" | "never" | null;
};

export function riseTransitSet(raDeg: number, decDeg: number, latDeg: number, lonDeg: number, when: Date, horizonDeg = 0): RiseSet {
  const now = altaz(raDeg, decDeg, latDeg, lonDeg, when);
  const haNow = wrap360(lstDeg(when, lonDeg) - raDeg);
  const cosH = cosHourAngle(latDeg, decDeg, horizonDeg);
  const transit = eventTime(when, haNow, 0);
  const base = { altitude: now.altitude, azimuth: now.azimuth, transit: transit.toISOString() };
  if (cosH == null || cosH < -1 || cosH > 1) {
    const always = cosH == null ? Math.abs(decDeg - latDeg) < 90 : cosH < -1;
    return { ...base, rise: null, set: null, circumpolar: always ? "always" : "never" };
  }
  const h0 = Math.acos(Math.max(-1, Math.min(1, cosH))) / RAD;
  return {
    ...base,
    rise: eventTime(when, haNow, wrap360(360 - h0)).toISOString(),
    set: eventTime(when, haNow, h0).toISOString(),
    circumpolar: null,
  };
}

export function twilight(sunAltitude: number): "day" | "civil" | "nautical" | "astronomical" | "night" {
  if (sunAltitude >= 0) return "day";
  if (sunAltitude >= -6) return "civil";
  if (sunAltitude >= -12) return "nautical";
  if (sunAltitude >= -18) return "astronomical";
  return "night";
}

export function deproject(xi: number, eta: number, ra0: number, dec0: number): [number, number] {
  const x = xi * RAD, y = eta * RAD, a0 = ra0 * RAD, d0 = dec0 * RAD;
  const rho = Math.hypot(x, y);
  if (rho === 0) return [wrap360(ra0), dec0];
  const c = Math.atan(rho);
  const dec = Math.asin(Math.cos(c) * Math.sin(d0) + y * Math.sin(c) * Math.cos(d0) / rho);
  const ra = a0 + Math.atan2(x * Math.sin(c), rho * Math.cos(d0) * Math.cos(c) - y * Math.sin(d0) * Math.sin(c));
  return [wrap360(ra / RAD), dec / RAD];
}

export function corners(ra: number, dec: number, paDeg: number, wDeg: number, hDeg: number): [number, number][] {
  const t = paDeg * RAD;
  const up = [Math.sin(t), Math.cos(t)];
  const right = [-Math.cos(t), Math.sin(t)];
  const out: [number, number][] = [];
  for (const [sx, sy] of [[-1, 1], [1, 1], [1, -1], [-1, -1]] as const) {
    const xi = sx * wDeg / 2 * right[0] + sy * hDeg / 2 * up[0];
    const eta = sx * wDeg / 2 * right[1] + sy * hDeg / 2 * up[1];
    out.push(deproject(xi, eta, ra, dec));
  }
  return out;
}

/** Degrees east and north of a view center, azimuthal equidistant. */
export function offsetSphere(lat: number, lon: number, lat0: number, lon0: number): { east: number; north: number; sep: number } {
  const daz = wrap180(lon - lon0) * RAD;
  const a = lat * RAD, a0 = lat0 * RAD;
  const cosc = Math.sin(a) * Math.sin(a0) + Math.cos(a) * Math.cos(a0) * Math.cos(daz);
  const c = Math.acos(Math.max(-1, Math.min(1, cosc)));
  if (c < 1e-8) return { east: 0, north: 0, sep: 0 };
  const east = Math.cos(a) * Math.sin(daz);
  const north = Math.sin(a) * Math.cos(a0) - Math.cos(a) * Math.sin(a0) * Math.cos(daz);
  const hyp = Math.hypot(east, north) || 1;
  const deg = c / RAD;
  return { east: east / hyp * deg, north: north / hyp * deg, sep: deg };
}

export function screenPoint(east: number, north: number, width: number, height: number, fovDeg: number): { x: number; y: number } {
  const scale = Math.min(width, height) / Math.max(fovDeg, 0.5);
  return { x: width / 2 - east * scale, y: height / 2 - north * scale };
}

export function visible(sep: number, fovDeg: number): boolean {
  return sep <= fovDeg * 0.55;
}

export function radecFromAltaz(altitude: number, azimuth: number, latDeg: number, lst: number): { ra: number; dec: number } {
  const alt = altitude * RAD, az = azimuth * RAD, lat = latDeg * RAD;
  const sinDec = Math.sin(alt) * Math.sin(lat) + Math.cos(alt) * Math.cos(lat) * Math.cos(az);
  const dec = Math.asin(Math.max(-1, Math.min(1, sinDec)));
  const cosDec = Math.cos(dec) || 1e-12;
  const sinHa = -Math.sin(az) * Math.cos(alt) / cosDec;
  const cosHa = (Math.sin(alt) - Math.sin(dec) * Math.sin(lat)) / (cosDec * Math.cos(lat));
  const ha = Math.atan2(sinHa, cosHa) / RAD;
  return { ra: wrap360(lst - ha), dec: dec / RAD };
}
