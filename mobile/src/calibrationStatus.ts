// Calibration status of a member/rig (CDS, Nov 24 2026): only a missing FLAT ever warns. Flats + flat darks with no
// darks or bias (Justin's workflow) reads as fully calibrated. One function for the banner, the uncalibrated
// warning, the Library switcher dot and member-row badges, so they can never disagree.

export type CalFlags = { flat?: boolean; dark?: boolean; bias?: boolean; darkflat?: boolean } | null | undefined;
export type CalStatus = "calibrated" | "flats_only" | "no_flats" | "uncalibrated";

export function calibrationStatus(c: CalFlags): CalStatus {
  const f = c ?? {};
  if (!f.flat) return f.dark || f.bias || f.darkflat ? "no_flats" : "uncalibrated";
  // A flat with anything that removes its offset (flat darks, darks or bias) is full calibration.
  return f.darkflat || f.dark || f.bias ? "calibrated" : "flats_only";
}

/** True only when flats are missing: the "No flats" banner / warning / amber badge. */
export function warnsNoFlats(c: CalFlags): boolean {
  const s = calibrationStatus(c);
  return s === "no_flats" || s === "uncalibrated";
}

/** Badge text and tone for a member row (spec 1.2 calibration badge; switcher dot: teal / amber / grey). */
export function calibrationBadge(c: CalFlags): { label: string; tone: "ok" | "warn" | "muted" } {
  switch (calibrationStatus(c)) {
    case "calibrated": return { label: "Calibrated", tone: "ok" };
    case "flats_only": return { label: "Flats", tone: "muted" };
    case "no_flats": return { label: "No flats", tone: "warn" };
    default: return { label: "Uncalibrated", tone: "warn" };
  }
}

/** Library badge order (CDS): Flats · Flat darks · Darks · Bias. */
export const MASTER_KIND_ORDER = ["flat", "darkflat", "dark", "bias"] as const;
export const MASTER_KIND_LABEL: Record<(typeof MASTER_KIND_ORDER)[number], string> = {
  flat: "Master flat", darkflat: "Master flat dark", dark: "Master dark", bias: "Master bias",
};
export const MASTER_KIND_CHIP: Record<(typeof MASTER_KIND_ORDER)[number], string> = { flat: "F", darkflat: "FD", dark: "D", bias: "B" };

/** Masters of one day in badge order, keeping each kind's own order (newest first) and parties together. */
export function sortMasters<T extends { kind: string; stack_id?: string; rig?: string }>(rows: T[]): T[] {
  const rank = (k: string) => { const i = (MASTER_KIND_ORDER as readonly string[]).indexOf(k); return i < 0 ? 99 : i; };
  return rows.map((r, i) => ({ r, i })).sort((a, b) =>
    (a.r.stack_id ?? "").localeCompare(b.r.stack_id ?? "") || (a.r.rig ?? "").localeCompare(b.r.rig ?? "") || rank(a.r.kind) - rank(b.r.kind) || a.i - b.i,
  ).map((x) => x.r);
}

/** Sub details: the quiet "Offset removed" row (sub.offset from the engine; docs/calibration_offset.md). */
export type SubOffset = { source?: string; adu?: number; ok?: boolean } | null | undefined;
export function offsetRow(o: SubOffset): { label: string; value: string } | null {
  if (!o || !o.source || o.source === "none") return null;
  const adu = typeof o.adu === "number" ? ` · ${Math.round(o.adu)} ADU` : "";
  if (o.source === "fitted") return { label: "Offset estimated", value: `estimated${adu}` };
  if (o.source.startsWith("library master bias")) return { label: "Offset removed", value: `library master bias${adu}` };
  if (o.source.startsWith("master flat dark")) return { label: "Offset removed", value: `master flat dark${adu}` };
  return null;
}
/** One line, e.g. "Offset removed · master flat dark · 501 ADU". */
export function offsetText(o: SubOffset): string | null {
  const r = offsetRow(o);
  return r ? `${r.label} · ${r.value}` : null;
}

/** QA P2-B: flat darks the server left out because they don't match the flats, as visible lines (yours only). */
export function skippedCalibrationLines(state: { masters?: Record<string, Record<string, { skipped?: Record<string, { note?: string }> }>> } | null | undefined,
  member?: string | number | null): string[] {
  const out: string[] = [];
  for (const [m, rigs] of Object.entries(state?.masters ?? {})) {
    if (member != null && m !== String(member)) continue;
    for (const info of Object.values(rigs ?? {})) for (const sk of Object.values(info?.skipped ?? {})) if (sk?.note) out.push(sk.note);
  }
  return out;
}

/** Badges on the rig sheets and room rows (design 02/07/10, CDS rule): a missing flat is the only warning. */
export function calibrationBadges(c: CalFlags): { label: string; tone: "ok" | "warn" | "muted" }[] {
  const f = c ?? {};
  const st = calibrationStatus(f);
  if (st === "uncalibrated") return [{ label: "Uncalibrated", tone: "warn" }];
  const out: { label: string; tone: "ok" | "warn" | "muted" }[] = [f.flat ? { label: "Flats ✓", tone: "ok" } : { label: "No flats", tone: "warn" }];
  if (f.dark) out.push({ label: "Darks ✓", tone: "ok" });
  else if (f.flat && f.darkflat) out.push({ label: "Flat darks ✓", tone: "ok" });
  else out.push({ label: "Darks —", tone: "muted" });
  return out;
}
