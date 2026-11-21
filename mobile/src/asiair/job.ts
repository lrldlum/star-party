// Background upload job: what the wizard started, and how far it got. Pure logic so it can be unit-tested;
// the controller owns the running job and feeds it copy results and queue items.
import type { CalibrationKind } from "./names";
import type { UploadItem } from "./uploadQueue";

export type JobFile = { key: string; name: string; frameType: "light" | CalibrationKind };
export type JobPhase = "copying" | "uploading" | "paused" | "done";
export type UploadJob = {
  id: string;
  partyId: string;
  stackId: string;
  stackName: string | null;
  files: JobFile[];
  copied: string[]; // sync keys copied to the phone
  copyFailed: { key: string; detail: string }[];
  phase: JobPhase;
  startedAt: number;
  pausedReason?: string | null;
};

export type JobProgress = {
  total: number;
  copied: number;
  uploaded: number;
  failed: number;
  pending: number;
  percent: number;
  label: string;
  done: boolean;
};

/** Progress of a job: half the weight is copying off the ASIAIR, half is uploading to the party. */
export function jobProgress(job: UploadJob | null, items: UploadItem[]): JobProgress | null {
  if (!job) return null;
  const keys = new Set(job.files.map((f) => f.key));
  const mine = items.filter((i) => keys.has(i.sourceKey) && i.stackId === job.stackId);
  const byKey = new Map<string, UploadItem>();
  for (const i of mine) if (!byKey.has(i.sourceKey) || i.state === "done") byKey.set(i.sourceKey, i);
  const total = job.files.length;
  const copyFailedKeys = new Set(job.copyFailed.map((f) => f.key));
  const copied = job.copied.filter((k) => keys.has(k)).length;
  let uploaded = 0;
  let failed = 0;
  for (const f of job.files) {
    const it = byKey.get(f.key);
    if (it?.state === "done") uploaded++;
    else if (it?.state === "failed" || (copyFailedKeys.has(f.key) && !it)) failed++;
  }
  const pending = Math.max(0, total - uploaded - failed);
  const done = pending === 0 && job.phase !== "copying";
  // A file whose copy failed is finished for the copy half too, so failures do not stall the bar.
  const copiedOrGaveUp = Math.min(total, copied + job.copyFailed.filter((f) => keys.has(f.key) && !job.copied.includes(f.key)).length);
  const percent = done || !total ? 100 : Math.round((100 * (copiedOrGaveUp + uploaded + failed)) / (2 * total));
  const label = done
    ? `${uploaded} of ${total} uploaded${failed ? ` · ${failed} failed` : ""}`
    : job.phase === "paused"
      ? `Paused · ${uploaded} of ${total} uploaded`
      : job.phase === "copying"
        ? `Copying ${copied} of ${total} · ${uploaded} uploaded`
        : `Uploading ${uploaded} of ${total}`;
  return { total, copied, uploaded, failed, pending, percent: Math.min(100, percent), label, done };
}

/**
 * Lights first, strictly: every light is copied off the ASIAIR and uploaded before any calibration frame is
 * even read, so Live view shows a stack within a minute or two. Calibration (bias, dark, flat) follows in
 * the background; the engine applies it to lights that arrive after the masters (the first lights stay uncalibrated).
 */
export function frameRank(t?: string) {
  return !t || t === "light" ? 0 : t === "bias" ? 1 : t === "dark" ? 2 : 3;
}
export function isLight(f: { frameType?: string }) {
  return frameRank(f.frameType) === 0;
}
export function uploadOrder<T extends { frameType?: string }>(files: T[]): T[] {
  const rank = frameRank;
  return files.map((f, i) => [f, i] as const).sort((a, b) => rank(a[0].frameType) - rank(b[0].frameType) || a[1] - b[1]).map(([f]) => f);
}

const mb = (n: number) => (n / 1e6).toFixed(n >= 1e7 ? 0 : 1);
const short = (name: string) => (name.length > 28 ? `…${name.slice(-27)}` : name);

/**
 * Honest per-file status lines: what is being read off the ASIAIR and what is being sent to the server
 * right now (both can be true at once: the next sub is read while this one uploads), with MB/s.
 */
export function activityLines(
  transfer: { active: boolean; current: string | null; bytes: number; total: number; mbps?: number | null } | null,
  upload: { name: string; sent: number; total: number; mbps: number | null } | null,
): string[] {
  const out: string[] = [];
  if (upload && upload.total && upload.sent >= upload.total) out.push(`Sent ${short(upload.name)} · the server is stacking it…`);
  else if (upload) out.push(`Uploading ${short(upload.name)} · ${mb(upload.sent)}/${mb(upload.total)} MB${upload.mbps ? ` · ${upload.mbps.toFixed(1)} MB/s` : ""}`);
  if (transfer?.active && transfer.current && transfer.total && transfer.bytes < transfer.total) {
    out.push(`Reading ${short(transfer.current)} from ASIAIR · ${mb(transfer.bytes)}/${mb(transfer.total)} MB${transfer.mbps ? ` · ${transfer.mbps.toFixed(1)} MB/s` : ""}`);
  }
  return out;
}
