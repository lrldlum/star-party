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

/** Calibration first (bias, dark, flat) so lights uploaded after it are calibrated by the engine. */
export function uploadOrder<T extends { frameType?: string }>(files: T[]): T[] {
  const rank = (t?: string) => (t === "bias" ? 0 : t === "dark" ? 1 : t === "flat" ? 2 : 3);
  return files.map((f, i) => [f, i] as const).sort((a, b) => rank(a[0].frameType) - rank(b[0].frameType) || a[1] - b[1]).map(([f]) => f);
}
