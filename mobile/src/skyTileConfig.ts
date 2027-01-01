// One place for Home condition-tile thresholds, colors, and cloud / Bortle / moon mapping.
// Colors stay readable on both Light Mode white and Dark Mode navy.

export type QualityTier = "good" | "mediocre" | "poor" | "unknown";
export type CloudIconKind = "starry" | "few" | "partly" | "overcast";

export const QUALITY_COLOR = {
  good: "#15803D",
  mediocre: "#CA8A04",
  poor: "#DC2626",
  unknown: "#6E6E73",
} as const;

/** Bortle 1–9: dark green through yellow/orange to red. */
export const BORTLE_COLOR: Record<number, string> = {
  1: "#14532D",
  2: "#166534",
  3: "#15803D",
  4: "#65A30D",
  5: "#CA8A04",
  6: "#D97706",
  7: "#EA580C",
  8: "#DC2626",
  9: "#B91C1C",
};

export const TRANSPARENCY_GOOD_MIN = 70;
export const TRANSPARENCY_MEDIOCRE_MIN = 40;
export const SEEING_GOOD_MAX_ARCSEC = 1.5;
export const SEEING_MEDIOCRE_MAX_ARCSEC = 2.5;
export const CLOUD_STARRY_MAX = 10;
export const CLOUD_FEW_MAX = 40;
export const CLOUD_PARTLY_MAX = 70;

export function parsePercent(value: string | number | null | undefined): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (value == null) return null;
  const match = String(value).match(/-?\d+(\.\d+)?/);
  if (!match) return null;
  const n = Number(match[0]);
  return Number.isFinite(n) ? n : null;
}

export function parseArcsec(value: string | number | null | undefined): number | null {
  return parsePercent(value);
}

export function transparencyTier(value: string | number | null | undefined): QualityTier {
  const n = parsePercent(value);
  if (n == null) return "unknown";
  if (n >= TRANSPARENCY_GOOD_MIN) return "good";
  if (n >= TRANSPARENCY_MEDIOCRE_MIN) return "mediocre";
  return "poor";
}

export function seeingTier(value: string | number | null | undefined): QualityTier {
  const n = parseArcsec(value);
  if (n == null) return "unknown";
  if (n <= SEEING_GOOD_MAX_ARCSEC) return "good";
  if (n <= SEEING_MEDIOCRE_MAX_ARCSEC) return "mediocre";
  return "poor";
}

export function cloudIconKind(cloudPct: number | null | undefined): CloudIconKind {
  if (cloudPct == null || !Number.isFinite(cloudPct)) return "starry";
  if (cloudPct <= CLOUD_STARRY_MAX) return "starry";
  if (cloudPct <= CLOUD_FEW_MAX) return "few";
  if (cloudPct <= CLOUD_PARTLY_MAX) return "partly";
  return "overcast";
}

export function bortleColor(bortle: number | null | undefined): string {
  if (bortle == null || !Number.isFinite(bortle)) return QUALITY_COLOR.unknown;
  const slot = Math.max(1, Math.min(9, Math.round(bortle)));
  return BORTLE_COLOR[slot];
}

export function qualityColor(tier: QualityTier): string {
  return QUALITY_COLOR[tier];
}

export type DevForecastKey = "a" | "b" | "c";

export type DevForecastPreset = {
  key: DevForecastKey;
  cloud: number;
  transparency: string;
  seeing: string;
  moonPct: number;
  moonCycle: number;
  bortle: number;
};

/** Screenshot / QA presets: (a) clear night, (b) mixed, (c) poor. */
export const DEV_FORECAST_PRESETS: Record<DevForecastKey, DevForecastPreset> = {
  a: { key: "a", cloud: 4, transparency: "88%", seeing: '1.1"', moonPct: 2, moonCycle: 0.02, bortle: 3 },
  b: { key: "b", cloud: 40, transparency: "55%", seeing: '2.0"', moonPct: 50, moonCycle: 0.25, bortle: 5 },
  c: { key: "c", cloud: 92, transparency: "22%", seeing: '3.0"', moonPct: 99, moonCycle: 0.5, bortle: 9 },
};

export const DEV_FORECAST_KEY = "sp-dev-forecast";

export function parseDevForecastKey(raw: string | null | undefined): DevForecastKey | null {
  const value = String(raw || "").trim().toLowerCase();
  if (value === "a" || value === "b" || value === "c") return value;
  return null;
}

export function readDevForecastKey(search = "", stored: string | null = null): DevForecastKey | null {
  try {
    const params = new URLSearchParams(search.startsWith("?") ? search.slice(1) : search);
    const fromQuery = parseDevForecastKey(params.get("dev_forecast"));
    if (fromQuery) return fromQuery;
  } catch { /* no URLSearchParams */ }
  return parseDevForecastKey(stored);
}
