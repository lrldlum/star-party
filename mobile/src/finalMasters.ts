// In-app final reprocess: host button after Close Party, and Library master labels.

export type FinalJobState = "idle" | "queued" | "running" | "completed" | "failed";

export type FinalJob = {
  state: FinalJobState | string;
  message?: string;
  error?: string | null;
  masters?: { kind?: string; layer?: string }[];
};

export const FINAL_MASTER_LABEL: Record<string, string> = {
  wide: "Wide master",
  detail: "Detail master",
  party: "Party master",
};

export const FINAL_DOWNLOADS = ["fits", "tiff", "png", "jpeg"] as const;

export function isFinalMasterKind(kind: string | undefined | null): boolean {
  return kind === "wide" || kind === "detail" || kind === "party";
}

export function masterTitle(kind: string, fallback?: string): string {
  return FINAL_MASTER_LABEL[kind] || fallback || kind;
}

export function canBuildFinalMasters(party: { status?: string; state?: string; is_host?: boolean } | null | undefined): boolean {
  if (!party?.is_host) return false;
  return party.status === "closed" || party.state === "ended";
}

export function jobBusy(state: string | undefined | null): boolean {
  return state === "queued" || state === "running";
}

export function jobStatusLabel(job: FinalJob | null | undefined): string {
  if (!job || !job.state || job.state === "idle") return "Final masters have not been built yet.";
  if (job.state === "queued") return job.message || "Queued";
  if (job.state === "running") return job.message || "Building final masters…";
  if (job.state === "completed") return job.message || "Final masters ready";
  if (job.state === "failed") return job.error || job.message || "Final reprocess failed";
  return job.message || String(job.state);
}

export function buildButtonLabel(job: FinalJob | null | undefined): string {
  if (jobBusy(job?.state)) return "Building final masters…";
  if (job?.state === "completed") return "Rebuild final masters";
  if (job?.state === "failed") return "Retry final masters";
  return "Build final masters";
}
