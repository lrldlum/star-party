// Pure model for the v5 UploadStrip (GDL A5), node-tested. The strip is one line + a 3 pt bar, docked in flow.
export type StripTone = "pri" | "warn" | "err" | "acc";
export type StripModel = {
  state: "uploading" | "paused" | "failed" | "watching" | "finished";
  lead: string;      // "Uploading 17/20 · "
  percent: string;   // "93%"
  sub: string;
  watching: boolean; // show " · ● Watching" (only when width > 375)
  tone: StripTone;
  retry: boolean;
  height: 50 | 40;
};

export function uploadStripModel(
  job: { phase?: string } | null,
  p: { percent: number; label: string; done: boolean; failed: number; uploaded?: number; total?: number; calibration?: string | null } | null,
  watch: { status?: string; lastCheckAt?: number | string | null; found?: number } | null,
  width: number,
  fmtTime: (t: any) => string = (t) => (t ? new Date(t).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "—"),
): StripModel | null {
  if (!job || !p) return null;
  const watching = watch?.status === "watching";
  if (p.done && watching) {
    return { state: "watching", lead: "● Watching for new subs", percent: "", sub: `last check ${fmtTime(watch?.lastCheckAt)} · ${watch?.found ?? 0} found`,
      watching: false, tone: "acc", retry: false, height: 40 };
  }
  if (p.done) return { state: "finished", lead: "Upload finished", percent: "", sub: p.label, watching: false, tone: "acc", retry: false, height: 50 };
  const counts = typeof p.uploaded === "number" && typeof p.total === "number" && p.total > 0 ? ` ${p.uploaded}/${p.total}` : "";
  if (p.failed && job.phase !== "uploading" && job.phase !== "copying") {
    return { state: "failed", lead: `Upload failed${counts} · `, percent: `${p.percent}%`, sub: p.calibration ?? p.label, watching: false, tone: "err", retry: true, height: 50 };
  }
  if (job.phase === "paused") {
    return { state: "paused", lead: `Upload paused${counts} · `, percent: `${p.percent}%`, sub: p.calibration ?? p.label, watching: watching && width > 375, tone: "warn", retry: true, height: 50 };
  }
  return { state: "uploading", lead: `Uploading${counts} · `, percent: `${p.percent}%`, sub: p.calibration ?? p.label, watching: watching && width > 375, tone: "pri", retry: false, height: 50 };
}

/** The root dock hides on the job's own party route (the party screen renders the strip in its chat pane). */
export function rootStripHidden(path: string, jobPartyId: string | null | undefined): boolean {
  if (path.startsWith("/asiair/transfer")) return true;
  return !!jobPartyId && path === `/party/${jobPartyId}`;
}
