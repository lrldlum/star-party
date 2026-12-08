// ASIAIR storage + folder for each frame type: lights, darks, flats, bias & dark flats.
// One setting per account on the server (GET/PUT /api/me/asiair-paths, backend/app/asiair_paths.py), shared by the
// iPhone app, the web site and the Windows Host app. The phone keeps a local copy because on the ASIAIR hotspot it
// has no internet. A frame type that is not set keeps the ASIAIR default folders (Autorun/…, Plan/…).
import { CALIBRATION_ROOTS, CalibrationKind, LIGHT_ROOTS } from "./names";
import { DRIVE_SHARES } from "./sessionPick";

export type FrameSlot = "light" | "dark" | "flat" | "bias";
export const FRAME_SLOTS: FrameSlot[] = ["light", "dark", "flat", "bias"];
export const SLOT_LABEL: Record<FrameSlot, string> = { light: "Lights", dark: "Darks", flat: "Flats", bias: "Bias & dark flats" };
export type DriveId = "emmc" | "usb" | "sd";
export const DRIVE_IDS: DriveId[] = ["emmc", "usb", "sd"];
export const DRIVE_LABEL: Record<DriveId, string> = { emmc: "Onboard (eMMC)", usb: "USB drive", sd: "SD card" };
export type FramePath = { drive: DriveId; folder: string };
export type FramePaths = Record<FrameSlot, FramePath | null>;

export const DEFAULT_FOLDERS: Record<FrameSlot, string[]> = {
  light: LIGHT_ROOTS,
  dark: CALIBRATION_ROOTS.dark,
  flat: CALIBRATION_ROOTS.flat,
  bias: [...CALIBRATION_ROOTS.bias, ...CALIBRATION_ROOTS.darkflat],
};
/** Calibration kinds each slot holds. Flat darks shot as Bias_ frames are re-tagged later by exposure. */
export const SLOT_KINDS: Record<Exclude<FrameSlot, "light">, CalibrationKind[]> = { dark: ["dark"], flat: ["flat"], bias: ["bias", "darkflat"] };

export const emptyPaths = (): FramePaths => ({ light: null, dark: null, flat: null, bias: null });

/** Share-relative, "/" separated, no "..". "" is the drive root. Throws on a bad folder. */
export function normFolder(raw: string | null | undefined): string {
  const s = String(raw ?? "");
  if (/[\u0000-\u001f]/.test(s)) throw new Error("The folder name has a control character.");
  const parts = s.replace(/\\/g, "/").split("/").map((p) => p.trim()).filter((p) => p && p !== ".");
  if (parts.includes("..")) throw new Error("The folder can't go above the drive.");
  const out = parts.join("/");
  if (out.length > 200) throw new Error("That folder path is too long.");
  return out;
}

function cleanSlot(v: any): FramePath | null {
  if (!v || typeof v !== "object") return null;
  const drive = String(v.drive ?? "").toLowerCase() === "onboard" ? "emmc" : String(v.drive ?? "").toLowerCase();
  if (!(DRIVE_IDS as string[]).includes(drive)) return null;
  try {
    return { drive: drive as DriveId, folder: normFolder(v.folder) };
  } catch {
    return null;
  }
}

/** Server or stored JSON (string or object) to the full shape. Anything unreadable is unset. */
export function parseFramePaths(raw: unknown): FramePaths {
  let data: any = raw;
  if (typeof raw === "string") {
    try { data = JSON.parse(raw); } catch { data = null; }
  }
  if (data && typeof data === "object" && data.paths && typeof data.paths === "object") data = data.paths;
  const out = emptyPaths();
  if (!data || typeof data !== "object") return out;
  for (const slot of FRAME_SLOTS) out[slot] = cleanSlot(data[slot]);
  return out;
}

export function withSlot(paths: FramePaths, slot: FrameSlot, value: FramePath | null): FramePaths {
  return { ...paths, [slot]: value ? { drive: value.drive, folder: normFolder(value.folder) } : null };
}

/** SMB share for a drive id, among the shares the ASIAIR exports right now. */
export function shareForDrive(drive: DriveId, shares: string[]): string | null {
  const id = drive === "emmc" ? "onboard" : drive;
  const entry = DRIVE_SHARES.find((d) => d.id === id);
  return entry?.shares.find((s) => shares.includes(s)) ?? null;
}

export function driveOfShare(share: string | null | undefined): DriveId | null {
  for (const d of DRIVE_SHARES) if (share && d.shares.includes(share)) return d.id === "onboard" ? "emmc" : (d.id as DriveId);
  return null;
}

/** What a row shows: drive and folder, and whether it is the default. */
export function describeSlot(paths: FramePaths, slot: FrameSlot, activeShare?: string | null): { drive: string; folder: string; isDefault: boolean } {
  const p = paths[slot];
  if (p) return { drive: DRIVE_LABEL[p.drive], folder: p.folder || "(drive root)", isDefault: false };
  const d = driveOfShare(activeShare ?? null);
  return { drive: d ? DRIVE_LABEL[d] : "Drive with the newest frames", folder: DEFAULT_FOLDERS[slot].slice(0, 2).join(" or "), isDefault: true };
}

export type ListStep =
  | { kind: "light"; share: string; roots?: string[]; chosen: boolean }
  | { kind: "cal"; share: string; kinds: CalibrationKind[]; roots?: string[]; chosen: boolean };

/**
 * What to list on the ASIAIR. A chosen slot lists only its drive + folder (and only if that drive is there now);
 * an unset slot keeps the old default walk on every share. Chosen slots whose drive is missing come back in `missing`.
 */
export function listPlan(paths: FramePaths, shares: string[]): { steps: ListStep[]; missing: FrameSlot[] } {
  const steps: ListStep[] = [];
  const missing: FrameSlot[] = [];
  const light = paths.light;
  if (light) {
    const share = shareForDrive(light.drive, shares);
    if (share) steps.push({ kind: "light", share, roots: [light.folder], chosen: true });
    else missing.push("light");
  } else {
    for (const share of shares) steps.push({ kind: "light", share, chosen: false });
  }
  const defaults: CalibrationKind[] = [];
  for (const slot of ["dark", "flat", "bias"] as const) {
    const p = paths[slot];
    if (!p) { defaults.push(...SLOT_KINDS[slot]); continue; }
    const share = shareForDrive(p.drive, shares);
    if (share) steps.push({ kind: "cal", share, kinds: SLOT_KINDS[slot], roots: [p.folder], chosen: true });
    else missing.push(slot);
  }
  if (defaults.length) for (const share of shares) steps.push({ kind: "cal", share, kinds: defaults, chosen: false });
  return { steps, missing };
}

/** Calibration kept for the wizard: chosen folders on any drive, defaults only on the lights drive. */
export function keepCalibration<T extends { share: string; path: string }>(files: T[], lightDrive: string | null, chosenKeys: ReadonlySet<string>): T[] {
  return files.filter((f) => chosenKeys.has(`${f.share}/${f.path}`) || !lightDrive || f.share === lightDrive);
}
