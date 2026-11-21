// ASIAIR folder and file-name rules.

export const ASIAIR_SHARES = ["EMMC Images", "Udisk Images", "Images", "Samba"];
export const LIGHT_ROOTS = ["Autorun/Light", "Plan/Light"];

export type FrameType = "light" | "flat" | "dark" | "bias";
export type CalibrationKind = Exclude<FrameType, "light">;
/** ASIAIR keeps calibration frames beside the lights: Autorun/Flat, Autorun/Dark, Autorun/Bias (and Plan/... for plans). */
export const CALIBRATION_ROOTS: Record<CalibrationKind, string[]> = {
  flat: ["Autorun/Flat", "Plan/Flat"],
  dark: ["Autorun/Dark", "Plan/Dark"],
  bias: ["Autorun/Bias", "Plan/Bias"],
};

/** Frame type from an ASIAIR file name (Flat_…, Dark_…, Bias_…), else from the folder. */
export function calibrationKindOf(path: string): CalibrationKind | null {
  const parts = path.split("/").filter(Boolean);
  const name = parts[parts.length - 1] ?? "";
  if (!FITS_EXT.test(name) || name.startsWith(".")) return null;
  if (/^darkflat/i.test(name) || parts.some((p) => /^darkflats?$/i.test(p))) return null;
  for (const kind of ["flat", "dark", "bias"] as CalibrationKind[]) {
    if (new RegExp(`^${kind}`, "i").test(name)) return kind;
  }
  for (const seg of parts.slice(0, -1)) {
    const k = seg.toLowerCase().replace(/s$/, "");
    if (k === "flat" || k === "dark" || k === "bias") return k as CalibrationKind;
  }
  return null;
}
const FITS_EXT = /\.(fit|fits|fts)$/i;
const SKIP_SEGMENTS = new Set(["dark", "darks", "flat", "flats", "bias", "biases", "preview", "previews", "master", "masters", "stack", "stacked", "darkflat", "darkflats"]);
const SKIP_PREFIX = /^(dark|flat|bias|preview|stacked|stack_|master|darkflat)/i;

/** True for a light sub we should pull. Paths are share-relative with "/". */
export function isLightPath(path: string): boolean {
  const parts = path.split("/").filter(Boolean);
  const name = parts[parts.length - 1] ?? "";
  if (!FITS_EXT.test(name) || SKIP_PREFIX.test(name) || name.startsWith(".")) return false;
  for (const seg of parts.slice(0, -1)) if (SKIP_SEGMENTS.has(seg.toLowerCase())) return false;
  return true;
}

/** Frame type of a copied ASIAIR file from its path: calibration folder/prefix, a light, or null (skip, e.g. darkflat). */
export function frameTypeOfPath(path: string): "light" | CalibrationKind | null {
  const kind = calibrationKindOf(path);
  if (kind) return kind;
  return isLightPath(path) ? "light" : null;
}

export type NameMeta = { exptime?: number; gain?: number; filter?: string; ccdTemp?: number; capturedAt?: number; bin?: number };

/**
 * ASIAIR names look like
 *   Light_M42_120.0s_Bin1_2600MC_gain100_20261113-221501_-10.0C_0001.fit
 *   Light_M31_300.0s_Bin1_L_gain100_20261113-221501_-10.0C_0001.fit
 * Used before (or instead of) reading the FITS header.
 */
export function parseAsiairName(name: string): NameMeta {
  const m: NameMeta = {};
  const exp = name.match(/_(\d+(?:\.\d+)?)(ms|s)_/);
  if (exp) m.exptime = Number(exp[1]) / (exp[2] === "ms" ? 1000 : 1);
  const gain = name.match(/_gain(\d+)/i);
  if (gain) m.gain = Number(gain[1]);
  const bin = name.match(/_Bin(\d)/i);
  if (bin) m.bin = Number(bin[1]);
  const temp = name.match(/_(-?\d+(?:\.\d+)?)C_/);
  if (temp) m.ccdTemp = Number(temp[1]);
  const ts = name.match(/_(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})/);
  if (ts) {
    const [, y, mo, d, h, mi, s] = ts.map(Number);
    m.capturedAt = new Date(y, mo - 1, d, h, mi, s).getTime();
  }
  const filt = name.match(/_Bin\d_(?:[^_]+_)?([A-Za-z]{1,6}|Ha|OIII|SII)_gain/);
  if (filt && !/^\d/.test(filt[1]) && !/MC$|MM$/.test(filt[1])) m.filter = filt[1];
  return m;
}

/** Night a sub belongs to: local date of (time − 12 h), so 01:00 counts as the previous evening. */
export function nightOf(ms: number): string {
  const d = new Date(ms - 12 * 3600 * 1000);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

export function joinPath(...parts: string[]): string {
  return parts.join("/").replace(/\/+/g, "/").replace(/^\/|\/$/g, "");
}
