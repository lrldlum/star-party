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

/** Library badge order (CDS): Flats · Flat darks · Darks · Bias. Final wide/detail masters list first. */
export const MASTER_KIND_ORDER = ["wide", "detail", "party", "flat", "darkflat", "dark", "bias"] as const;
export const MASTER_KIND_LABEL: Record<(typeof MASTER_KIND_ORDER)[number], string> = {
  wide: "Wide master", detail: "Detail master", party: "Party master",
  flat: "Master flat", darkflat: "Master flat dark", dark: "Master dark", bias: "Master bias",
};
export const MASTER_KIND_CHIP: Record<"flat" | "darkflat" | "dark" | "bias", string> = { flat: "F", darkflat: "FD", dark: "D", bias: "B" };

/** Masters of one day in badge order, keeping each kind's own order (newest first) and parties together. */
export function sortMasters<T extends { kind: string; stack_id?: string; rig?: string }>(rows: T[]): T[] {
  const rank = (k: string) => { const i = (MASTER_KIND_ORDER as readonly string[]).indexOf(k); return i < 0 ? 99 : i; };
  const group = (k: string) => (k === "wide" || k === "detail" || k === "party" ? 0 : 1);
  return rows.map((r, i) => ({ r, i })).sort((a, b) =>
    (a.r.stack_id ?? "").localeCompare(b.r.stack_id ?? "") || group(a.r.kind) - group(b.r.kind) || (a.r.rig ?? "").localeCompare(b.r.rig ?? "") || rank(a.r.kind) - rank(b.r.kind) || a.i - b.i,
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

/**
 * Badges on the rig sheets, room rows, live strip and member rows (design 02/07/10/11/16, CDS rule): a missing flat
 * is the only warning. CDS 75b2656 must-fix 7: badges show the frames actually APPLIED. Flags come from the server's
 * built masters (a skipped flat dark leaves darkflat false); `skipped` names kinds the server left out (P2-B), so
 * "Flat darks ✓" can never sit next to "Flat darks not used: …". A skipped kind is informational (muted "—").
 */
const SAVED_KIND_LABEL: Record<string, string> = {
  flat: "Flats", darkflat: "Dark flats", dark: "Darks", bias: "Bias",
};

/** Frames-tab badge from the rig's saved picks. Any saved type counts as calibrated. */
export function savedPickBadges(kinds: readonly string[]): { label: string; tone: "ok" | "warn" | "muted" }[] {
  const present = (MASTER_KIND_ORDER as readonly string[]).filter((kind) => kinds.includes(kind));
  if (!present.length) return [{ label: "Uncalibrated", tone: "warn" }];
  return present.map((kind) => ({ label: SAVED_KIND_LABEL[kind] ?? kind, tone: "ok" }));
}

export function calibrationBadges(c: CalFlags, skipped: string[] = []): { label: string; tone: "ok" | "warn" | "muted" }[] {
  const f = c ?? {};
  const st = calibrationStatus(f);
  if (st === "uncalibrated") return [{ label: "Uncalibrated", tone: "warn" }];
  const out: { label: string; tone: "ok" | "warn" | "muted" }[] = [f.flat ? { label: "Flats ✓", tone: "ok" } : { label: "No flats", tone: "warn" }];
  const dfSkipped = !f.darkflat && skipped.includes("darkflat");
  if (f.flat && f.darkflat) out.push({ label: "Flat darks ✓", tone: "ok" });
  else if (f.flat && dfSkipped) out.push({ label: "Flat darks —", tone: "muted" });
  if (f.dark) out.push({ label: "Darks ✓", tone: "ok" });
  else if (!(f.flat && f.darkflat)) out.push({ label: "Darks —", tone: "muted" });
  return out;
}

/** Kinds the server left out for this member (calibration_state.masters[member][rig].skipped keys). */
export function skippedKinds(state: { masters?: Record<string, Record<string, { skipped?: Record<string, unknown> }>> } | null | undefined,
  member?: string | number | null): string[] {
  const out = new Set<string>();
  for (const [m, rigs] of Object.entries(state?.masters ?? {})) {
    if (member != null && m !== String(member)) continue;
    for (const info of Object.values(rigs ?? {})) for (const k of Object.keys(info?.skipped ?? {})) out.add(k);
  }
  return [...out];
}

/** GET /api/stacks/{id} → calibration_state.raw / frames_cleared (raw retention, Nov 24 22:44 UTC). */
export type RawAvailability = { available: number; deleted: number; disk_low: number };
export type RecalOffer = { canRecalibrate: boolean; count: number; unavailable: number; text: string | null };

/**
 * Whether the app may offer to re-calibrate this member's existing subs ("All my subs here · N", "Upload &
 * re-calibrate N subs"). Only subs whose raw frame is still on the server can be redone. When none are left the
 * offer is replaced by "Raw frames no longer available" (never a button that can't work).
 */
export function recalibrationOffer(state: { raw?: Record<string, RawAvailability>; frames_cleared?: boolean } | null | undefined,
  member?: string | number | null): RecalOffer {
  if (state?.frames_cleared) {
    return { canRecalibrate: false, count: 0, unavailable: 0,
      text: "Raw frames no longer available: they were deleted 1 day after this session ended. Masters are kept; new calibration can't be applied to these subs." };
  }
  const r = member != null ? state?.raw?.[String(member)] : undefined;
  if (!r) return { canRecalibrate: false, count: 0, unavailable: 0, text: null };
  const gone = r.deleted + r.disk_low;
  if (!r.available && gone) {
    return { canRecalibrate: false, count: 0, unavailable: gone,
      text: `Raw frames no longer available for your ${gone} sub${gone === 1 ? "" : "s"}${r.disk_low && !r.deleted ? " (not saved while the server disk was nearly full)" : ""}, so they can't be re-calibrated. New calibration applies from now on.` };
  }
  return { canRecalibrate: r.available > 0, count: r.available, unavailable: gone,
    text: gone ? `${gone} of your subs can't be re-calibrated: raw frames no longer available.` : null };
}
