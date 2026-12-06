// Shared by the iPhone app and the web bundle the Windows client loads.
// Drives are SMB shares. The party target picks a folder. Frames before the party started stay put.
// A phone uses this only when a member uploads from their own ASIAIR. The computer hosts the party.

import { ASIAIR_SHARES } from "./names";

export type ShareSnap = { name: string; newest: number };

export type FrameLike = {
  name: string;
  size: number;
  mtime?: number;
  capturedAt?: number;
  dateObs?: string | null;
  meta?: { dateObs?: string | null };
  share?: string;
  target?: string;
};

export const DRIVE_SHARES = [
  { id: "onboard" as const, label: "Onboard", shares: ["EMMC Images"] },
  { id: "usb" as const, label: "USB", shares: ["Udisk Images", "USB Images"] },
  { id: "sd" as const, label: "SD", shares: ["SD Images", "TF Images"] },
];

/** Onboard, USB, and SD, and only the shares that are actually there. */
export function presentDrives(shareNames: string[]): { id: string; label: string; share: string }[] {
  const have = new Set(shareNames);
  const out: { id: string; label: string; share: string }[] = [];
  for (const drive of DRIVE_SHARES) {
    const share = drive.shares.find((name) => have.has(name));
    if (share) out.push({ id: drive.id, label: drive.label, share });
  }
  return out;
}

/** ASIAIR share probe, plus USB and SD names that are not in the original four. */
export function probeShareNames(): string[] {
  const names = [...ASIAIR_SHARES];
  for (const drive of DRIVE_SHARES) {
    for (const share of drive.shares) if (!names.includes(share)) names.push(share);
  }
  return names;
}

const ALIASES: string[][] = [
  ["ic342", "caldwell5", "c5"],
  ["m31", "ngc224", "andromeda", "andromedagalaxy"],
  ["m42", "ngc1976", "orion", "orionnebula"],
  ["m45", "pleiades"],
  ["m51", "ngc5194", "whirlpool"],
  ["ngc7000", "caldwell20", "c20", "northamericainebula"],
];

export function normName(raw: string): string {
  return String(raw || "").toLowerCase().replace(/[^a-z0-9]/g, "");
}

export function sameTarget(a: string, b: string): boolean {
  const na = normName(a);
  const nb = normName(b);
  if (!na || !nb) return false;
  if (na === nb || na.includes(nb) || nb.includes(na)) return true;
  return ALIASES.some((group) => group.includes(na) && group.includes(nb));
}

export function shareSnapshots(subs: { share?: string; mtime?: number; capturedAt?: number }[], shareNames: string[]): ShareSnap[] {
  const newest = new Map<string, number>();
  for (const name of shareNames) newest.set(name, 0);
  for (const sub of subs) {
    if (!sub.share) continue;
    const t = Math.max(sub.mtime || 0, sub.capturedAt || 0);
    newest.set(sub.share, Math.max(newest.get(sub.share) || 0, t));
  }
  return [...newest.entries()].map(([name, n]) => ({ name, newest: n }));
}

/** Saved drive if it is still there, otherwise the share whose newest frame is latest. */
export function pickDrive(shares: ShareSnap[], saved: string | null): string | null {
  const names = new Set(shares.map((s) => s.name));
  if (saved && names.has(saved)) return saved;
  let best: ShareSnap | null = null;
  for (const share of shares) {
    if (!best || share.newest > best.newest) best = share;
  }
  return best?.name ?? null;
}

export function matchTargets(folders: string[], target: string): string[] {
  return [...new Set(folders.filter((folder) => sameTarget(folder, target)))];
}

export function whenCaptured(frame: FrameLike): number {
  const obs = frame.dateObs || frame.meta?.dateObs;
  if (obs) {
    const parsed = Date.parse(obs);
    if (Number.isFinite(parsed)) return parsed;
  }
  const ts = String(frame.name || "").match(/_(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})/);
  if (ts) {
    const n = ts.slice(1).map(Number);
    return new Date(n[0], n[1] - 1, n[2], n[3], n[4], n[5]).getTime();
  }
  if (frame.capturedAt) return frame.capturedAt;
  return frame.mtime || 0;
}

export function frameKey(frame: FrameLike, when = whenCaptured(frame)): string {
  return `${frame.name}|${frame.size}|${when}`;
}

/** Frames strictly after the party started, skipping keys already pulled. Does not mutate `seen`. */
export function framesAfterStart<T extends FrameLike>(frames: T[], partyStart: number, seen: ReadonlySet<string>): T[] {
  const out: T[] = [];
  for (const frame of frames) {
    const when = whenCaptured(frame);
    if (!(when > partyStart)) continue;
    if (seen.has(frameKey(frame, when))) continue;
    out.push(frame);
  }
  return out;
}

export function applySession<T extends FrameLike>(
  subs: T[],
  shareNames: string[],
  opts: { savedDrive: string | null; savedFolder: string | null; target: string | null; partyStart: number | null; seen: ReadonlySet<string> },
): { drive: string | null; subs: T[]; folderChoice: string[] | null } {
  const drive = pickDrive(shareSnapshots(subs, shareNames), opts.savedDrive);
  let onDrive = drive ? subs.filter((s) => s.share === drive) : subs.slice();
  let folderChoice: string[] | null = null;
  if (opts.savedFolder) {
    onDrive = onDrive.filter((s) => s.target === opts.savedFolder);
  } else if (opts.target) {
    const folders = [...new Set(onDrive.map((s) => s.target).filter((t): t is string => !!t))];
    const matched = matchTargets(folders, opts.target);
    if (matched.length) onDrive = onDrive.filter((s) => s.target && matched.includes(s.target));
    else {
      folderChoice = folders;
      onDrive = [];
    }
  }
  if (opts.partyStart != null) onDrive = framesAfterStart(onDrive, opts.partyStart, opts.seen);
  return { drive, subs: onDrive, folderChoice };
}
