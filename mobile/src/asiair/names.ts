// ASIAIR folder and file-name rules.

export const ASIAIR_SHARES = ["EMMC Images", "Udisk Images", "Images", "Samba"];
export const LIGHT_ROOTS = ["Autorun/Light", "Plan/Light"];

export type FrameType = "light" | "flat" | "dark" | "bias" | "darkflat";
export type CalibrationKind = Exclude<FrameType, "light">;
/**
 * ASIAIR keeps calibration frames beside the lights: Autorun/Flat, Autorun/Dark, Autorun/Bias (and Plan/... for plans).
 * The ASIAIR app has no "Dark Flat" frame type (checked against ASIAIR 2.5, Nov 2026): flat darks are shot as Bias
 * (or Dark) frames at the flats' exposure, so they land in Autorun/Bias as Bias_<flat exposure>_… files. Those are
 * found by exposure (tagFlatDarks). The DarkFlat folders below are only for frames a member sorted or named
 * themselves (or another capture app's DarkFlat_ / FlatDark_ prefix); a missing folder is skipped.
 */
export const CALIBRATION_ROOTS: Record<CalibrationKind, string[]> = {
  flat: ["Autorun/Flat", "Plan/Flat"],
  dark: ["Autorun/Dark", "Plan/Dark"],
  bias: ["Autorun/Bias", "Plan/Bias"],
  darkflat: ["Autorun/DarkFlat", "Plan/DarkFlat", "Autorun/FlatDark", "Plan/FlatDark"],
};

/** DarkFlat_…, Dark_Flat_…, FlatDark_…, Flat-Dark… (file) or DarkFlat(s) / Dark Flats / FlatDarks (folder). */
const DARKFLAT_NAME = /^(dark[ _-]?flats?|flat[ _-]?darks?)([_ .-]|$)/i;
const DARKFLAT_DIR = /^(dark[ _-]?flats?|flat[ _-]?darks?)$/i;

/** Frame type from an ASIAIR file name (Flat_…, Dark_…, Bias_…, DarkFlat_…), else from the folder. */
export function calibrationKindOf(path: string): CalibrationKind | null {
  const parts = path.split("/").filter(Boolean);
  const name = parts[parts.length - 1] ?? "";
  if (!FITS_EXT.test(name) || name.startsWith(".")) return null;
  if (DARKFLAT_NAME.test(name) || parts.slice(0, -1).some((p) => DARKFLAT_DIR.test(p))) return "darkflat";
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
export const isFitsName = (name: string) => FITS_EXT.test(name) && !name.startsWith(".");
const SKIP_SEGMENTS = new Set(["dark", "darks", "flat", "flats", "bias", "biases", "preview", "previews", "master", "masters", "stack", "stacked", "darkflat", "darkflats", "flatdark", "flatdarks", "dark flats", "flat darks"]);
const SKIP_PREFIX = /^(dark|flat|bias|preview|stacked|stack_|master|darkflat|flatdark)/i;

/** True for a light sub we should pull. Paths are share-relative with "/". */
export function isLightPath(path: string): boolean {
  const parts = path.split("/").filter(Boolean);
  const name = parts[parts.length - 1] ?? "";
  if (!FITS_EXT.test(name) || SKIP_PREFIX.test(name) || name.startsWith(".")) return false;
  for (const seg of parts.slice(0, -1)) if (SKIP_SEGMENTS.has(seg.toLowerCase())) return false;
  return true;
}

/**
 * Frame type of a copied ASIAIR file from its path: calibration folder/prefix, a light, or null (skip).
 * `flatDarks` (from tagFlatDarks) holds the paths of Bias_/Dark_ frames that are really flat darks.
 */
export function frameTypeOfPath(path: string, flatDarks?: ReadonlySet<string>): "light" | CalibrationKind | null {
  const kind = calibrationKindOf(path);
  if (kind && kind !== "darkflat" && flatDarks?.has(path)) return "darkflat";
  if (kind) return kind;
  return isLightPath(path) ? "light" : null;
}

/** Flat exposure ~ flat dark exposure: within 0.5 % or 0.5 ms (ASIAIR auto flats are often tens of ms). */
export function sameExposure(a?: number, b?: number): boolean {
  if (!a || !b) return false;
  return Math.abs(a - b) <= Math.max(0.0005, 0.005 * Math.max(a, b));
}

/** Longest exposure treated as a flat dark: ASIAIR auto flats stop at 15 s. */
export const FLAT_DARK_MAX_S = 20;
/** Same-night window between a flat and its flat darks; 7 days when both names show sensor temps within 2 C (cooled, QA P3-B). */
export const FLAT_DARK_WINDOW_MS = 18 * 3600 * 1000;
export const FLAT_DARK_COOLED_WINDOW_MS = 7 * 24 * 3600 * 1000;
/** Flats over 1 s: flat darks need sensor temps within 5 C when both are known (uncooled dark current, QA P3-C). */
export const FLAT_DARK_LONG_FLAT_S = 1;
export const FLAT_DARK_TEMP_TOL_C = 5;
const COOLED_TOL_C = 2;

type CalFile = { path: string; frameType?: string; meta: NameMeta; capturedAt?: number };

/** Why a Bias_/Dark_ frame is not a flat dark for this flat, or null when it is. */
export function flatDarkMismatch(flat: CalFile, f: CalFile): string | null {
  const e = f.meta.exptime;
  if (!sameExposure(flat.meta.exptime, e)) return "different exposure";
  if (flat.meta.gain !== undefined && f.meta.gain !== undefined && flat.meta.gain !== f.meta.gain) return "different gain";
  if ((flat.meta.bin ?? 1) !== (f.meta.bin ?? 1)) return "different binning";
  const t1 = flat.meta.ccdTemp, t2 = f.meta.ccdTemp;
  const bothT = t1 !== undefined && t2 !== undefined;
  const dT = bothT ? Math.abs(t1! - t2!) : 0;
  if ((flat.meta.exptime ?? 0) > FLAT_DARK_LONG_FLAT_S && bothT && dT > FLAT_DARK_TEMP_TOL_C) return `sensor ${t2} C vs ${t1} C`;
  const window = bothT && dT <= COOLED_TOL_C ? FLAT_DARK_COOLED_WINDOW_MS : FLAT_DARK_WINDOW_MS;
  if (flat.capturedAt !== undefined && f.capturedAt !== undefined && Math.abs(flat.capturedAt - f.capturedAt) > window) return "shot on another day";
  return null;
}

/**
 * Real ASIAIR flat darks: a Bias_ or Dark_ frame shot at the exposure of a flat (same gain and binning when the
 * names say; within 18 h, or 7 days when both names show sensor temps within 2 C; flats over 1 s need temps
 * within 5 C) is a flat dark. A Bias_ under 1 ms stays a bias (QA P3-A). Whether a Dark_ frame that also matches
 * the PICKED lights' exposure stays a dark is decided later, in pickCalibration, against the selected lights only
 * (QA P3-D): listing tags every candidate. The second argument is kept for callers and is not used.
 */
export function tagFlatDarks<T extends CalFile>(files: T[], _unused: number[] = []): { files: T[]; flatDarks: Set<string> } {
  const flats = files.filter((f) => f.frameType === "flat" && f.meta.exptime);
  const flatDarks = new Set<string>();
  const out = files.map((f) => {
    if (f.frameType !== "bias" && f.frameType !== "dark") return f;
    const e = f.meta.exptime;
    if (!e || e > FLAT_DARK_MAX_S) return f;
    if (f.frameType === "bias" && e < 0.001) return f; // a real minimum-exposure bias (it can still calibrate the flats)
    if (!flats.some((fl) => flatDarkMismatch(fl, f) === null)) return f;
    flatDarks.add(f.path);
    return { ...f, frameType: "darkflat" as const };
  });
  return { files: out, flatDarks };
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
