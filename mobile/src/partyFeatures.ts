// Pure view models for the rig-avatars screens 11-25 (SPEC §2-4, CDS clarifications): live calibration, per-member
// masters / compare / exclude / Download all, and the leaderboard. Testable without react-native.

// ------------------------------------------------------------------ 12: frame types
export type CalKind = "flat" | "dark" | "bias" | "darkflat";
export const CAL_KINDS: { kind: CalKind; title: string; desc: string; suggested: string }[] = [
  { kind: "flat", title: "Flats", desc: "Even light, same focus & filter. Fixes dust.", suggested: "Suggested 20–30" },
  { kind: "dark", title: "Darks", desc: "Cap on. Same exposure, gain & temp as your subs.", suggested: "Suggested 20–30" },
  { kind: "bias", title: "Bias", desc: "Cap on, shortest exposure. Pairs with flats.", suggested: "Suggested 30–50" },
  { kind: "darkflat", title: "Dark flats", desc: "Cap on, same exposure as your flats.", suggested: "Suggested 20–30" },
];
export const KIND_PLURAL: Record<CalKind, string> = { flat: "flats", dark: "darks", bias: "bias frames", darkflat: "dark flats" };

// ------------------------------------------------------------------ 13: apply to
export type CalPlan = {
  kind: CalKind; subs: number; matches: number; frames: number; frames_cleared?: boolean; can_recalibrate?: boolean;
  checks: { field: string; ok: boolean; detail: string }[];
  skipped: { sub: string; reason: string }[]; skipped_by_reason: Record<string, number>;
};
export type ApplyTo = "existing" | "future";

export function applyView(plan: CalPlan | null, applyTo: ApplyTo, frames: number) {
  const kind = plan?.kind ?? "flat";
  const n = plan?.matches ?? 0;
  const title = `Apply ${frames} ${KIND_PLURAL[kind]} to…`;
  const allLabel = `All my subs here · ${plan?.subs ?? 0}`;
  const noRaw = plan ? (plan.skipped_by_reason["raw frame no longer available"] ?? 0) + (plan.skipped_by_reason["raw frame not saved (server disk was nearly full)"] ?? 0) : 0;
  const banners: { title: string; body: string }[] = [];
  for (const [why, count] of Object.entries(plan?.skipped_by_reason ?? {})) {
    if (why.startsWith("raw frame")) continue;
    const m = /^different filter \((.+)\)$/.exec(why);
    banners.push(m
      ? { title: `${count} sub${count === 1 ? "" : "s"} used a different filter`, body: `They were shot with ${m[1]}. These ${KIND_PLURAL[kind]} would add a color cast, so we'll skip them and keep their current calibration.` }
      : { title: `${count} sub${count === 1 ? "" : "s"} skipped: ${why}`, body: "We'll keep their current calibration." });
  }
  const rawLine = plan?.frames_cleared
    ? "Raw frames no longer available: they were deleted 1 day after this session ended. These frames apply from now on."
    : noRaw ? `${noRaw} sub${noRaw === 1 ? "" : "s"} can't be re-calibrated: raw frame no longer available.` : null;
  const canExisting = !!plan && !plan.frames_cleared && n > 0;
  const effective: ApplyTo = canExisting ? applyTo : "future";
  const cta = effective === "existing" ? `Upload & re-calibrate ${n} sub${n === 1 ? "" : "s"}` : `Upload ${frames} ${KIND_PLURAL[kind]} · from now on`;
  const foot = effective === "existing" ? `About ${Math.max(1, Math.round(n / 9))} min. The group master updates live.` : "Your next subs are calibrated with these. Subs already here stay as they are.";
  const note = kind === "flat" ? "Darks, bias and dark flats also need the same exposure, gain and sensor temperature (±2 °C)." : null;
  return { title, allLabel, banners, rawLine, canExisting, applyTo: effective, cta, foot, note };
}

// ------------------------------------------------------------------ 14: progress
export type CalEvent = { kind: string; phase?: string; done?: number; total?: number; version?: number };
export type Step = { title: string; sub: string; state: "done" | "active" | "todo" };

export function progressSteps(o: { kind: CalKind; uploaded: number; total: number; mb?: number; events: CalEvent[]; version?: number | null; filter?: string | null; applyTo: ApplyTo; count?: number }) {
  const prog = o.events.filter((e) => e.kind === "calib_progress");
  const last = prog[prog.length - 1];
  const recal = prog.filter((e) => e.phase === "recalibrate").pop();
  const uploaded = o.uploaded >= o.total;
  const built = uploaded && (prog.length > 0 || o.applyTo === "future");
  const done = last?.phase === "done";
  const restacking = prog.some((e) => e.phase === "restack");
  const K = KIND_PLURAL[o.kind];
  const master = { flat: "master flat", dark: "master dark", bias: "master bias", darkflat: "master dark flat" }[o.kind];
  const v = o.version ?? null;
  const steps: Step[] = [
    { title: uploaded ? `Uploaded ${o.total} ${K}` : `Uploading ${K}`, sub: uploaded ? `${o.mb ? `${o.mb.toFixed(1)} MB each · ` : ""}${o.filter ?? ""}`.replace(/ · $/, "") : `${o.uploaded} of ${o.total}`, state: uploaded ? "done" : "active" },
    { title: `Building ${master}`, sub: `Median of ${o.total}`, state: built ? "done" : uploaded ? "active" : "todo" },
  ];
  if (o.applyTo === "existing") {
    const t = recal?.total ?? last?.total ?? o.count ?? 0;
    steps.push({ title: t ? `Re-calibrating ${t} of your subs` : "Re-calibrating your subs", sub: recal ? `${recal.done} of ${recal.total}` : "", state: restacking || done ? "done" : recal ? "active" : "todo" });
    steps.push({ title: "Re-stacking group master", sub: v != null ? `v${v} → v${v + 1}` : "", state: done ? "done" : restacking ? "active" : "todo" });
  }
  const active = steps.findIndex((s) => s.state === "active");
  const headline = done ? "Calibrated" : active < 0 ? "Calibrated" : `Calibrating · ${steps[active].title}`;
  const pct = Math.round(100 * steps.filter((s) => s.state === "done").length / steps.length);
  return { steps, headline, step: `step ${Math.max(1, active + 1)} of ${steps.length}`, pct, done };
}

// ------------------------------------------------------------------ 16-19: member masters + compare
export type MemberRow = {
  member: string; name: string; excluded?: boolean; subs: number; minutes: number; rig?: { camera?: string; telescope?: string; name?: string } | null;
  calibration?: Record<string, boolean>; channels?: Record<string, { subs: number; minutes: number; has_master: boolean; metrics?: Metrics }>;
};
export type Metrics = { fwhm_as?: number | null; corner_falloff?: number | null; noise?: number | null };
export type GroupInfo = Metrics & { subs: number; minutes: number; rigs: number };

export function memberChannel(m: MemberRow): { channel: string; subs: number; minutes: number; has_master: boolean; metrics?: Metrics } | null {
  const e = Object.entries(m.channels ?? {}).sort((a, b) => b[1].minutes - a[1].minutes)[0];
  return e ? { channel: e[0], ...e[1] } : null;
}

export function calBadges(c: Record<string, boolean> | undefined) {
  const f = c ?? {};
  return [f.flat ? { label: "Flats ✓", tone: "ok" as const } : { label: "No flats", tone: "warn" as const },
    f.dark ? { label: "Darks ✓", tone: "ok" as const } : f.darkflat ? { label: "Flat darks ✓", tone: "ok" as const } : { label: "Darks —", tone: "muted" as const }];
}

const pctText = (v: number | null | undefined) => (v == null ? "—" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(Math.round(v * 100))}%`);

/** Screen 18: Subs · minutes, Calibration, Star size (FWHM), Corner falloff, Noise (relative to the group). */
export function compareRows(a: { name: string; subs: number; minutes: number; calibration: string; metrics?: Metrics },
  b: { name: string; subs: number; minutes: number; calibration: string; metrics?: Metrics }, groupNoise?: number | null) {
  const ref = groupNoise || b.metrics?.noise || a.metrics?.noise || null;
  const rel = (x?: number | null) => (x == null || !ref ? "—" : `${(x / ref).toFixed(1)}×`);
  const fw = (x?: number | null) => (x == null ? "—" : `${x.toFixed(1)}″`);
  const warnFall = (x?: number | null) => x != null && x < -0.2;
  return [
    { k: "Subs · minutes", a: `${a.subs} · ${Math.round(a.minutes)}`, b: `${b.subs} · ${Math.round(b.minutes)}` },
    { k: "Calibration", a: a.calibration, b: b.calibration, aWarn: a.calibration === "No flats", bWarn: b.calibration === "No flats" },
    { k: "Star size (FWHM)", a: fw(a.metrics?.fwhm_as), b: fw(b.metrics?.fwhm_as) },
    { k: "Corner falloff", a: pctText(a.metrics?.corner_falloff), b: pctText(b.metrics?.corner_falloff), aWarn: warnFall(a.metrics?.corner_falloff), bWarn: warnFall(b.metrics?.corner_falloff) },
    { k: "Noise (relative)", a: rel(a.metrics?.noise), b: rel(b.metrics?.noise) },
  ];
}

export function calibrationWord(c: Record<string, boolean> | undefined) {
  const f = c ?? {};
  if (!f.flat) return "No flats";
  return ["Flats", f.dark ? "darks" : f.darkflat ? "flat darks" : null, f.bias ? "bias" : null].filter(Boolean).join(" · ");
}

export function groupCalibrationWord(members: MemberRow[]) {
  const without = members.filter((m) => m.minutes > 0 && !m.calibration?.flat && !m.excluded).length;
  return without === 0 ? "All flats" : `All but ${without}`;
}

/** Screen 19: the biggest uncalibrated contributor (≥10 % of the minutes) in the group master. */
export function uncalibratedBanner(members: MemberRow[]) {
  const inGroup = members.filter((m) => !m.excluded && m.minutes > 0);
  const total = inGroup.reduce((n, m) => n + m.minutes, 0) || 1;
  const noFlats = inGroup.filter((m) => !m.calibration?.flat).sort((a, b) => b.minutes - a.minutes);
  const big = noFlats.find((m) => m.minutes / total >= 0.1);
  if (!big) return null;
  const others = noFlats.length - 1;
  return { member: big, title: `${big.name}'s ${big.subs} subs have no flats`,
    body: `They may add dust donuts and dark corners to the group master.${others > 0 ? ` ${others} more member${others === 1 ? " is" : "s are"} uncalibrated.` : ""}` };
}

/** Screen 20a: the exclude confirm lines. */
export function excludeLines(m: MemberRow, group: GroupInfo) {
  const after = { subs: group.subs - m.subs, minutes: Math.round(group.minutes - m.minutes), rigs: group.rigs - 1 };
  return { title: `Exclude ${m.name} from the group master?`, after,
    lines: [`−${m.subs} subs · −${Math.round(m.minutes)} min from the group`, `Group: ${after.subs} subs · ${after.minutes} min · ${after.rigs} rigs`,
      "Their own master stays in Download all", "Switch them back on any time"],
    foot: `Host only. ${m.name} sees a note in chat.` };
}

export const askForFlatsText = (name: string) => `@${name} could you shoot some flats? Your subs have none yet.`;

// ------------------------------------------------------------------ 21: Download all
export type DlItem = { id: string; kind: string; label: string; member?: string; member_name?: string; channel?: string; subs?: number; calibrated?: boolean; available: boolean };
export function zipName(target: string, date: string) {
  return `${target.replace(/[^A-Za-z0-9+._-]+/g, "")}_${date}_StarParty.zip`;
}
export function downloadAllQuery(sel: { group: boolean; members: string[] }, all: string[], format: string) {
  const inc = [sel.group ? "group" : null, sel.members.length ? "members" : null].filter(Boolean).join(",");
  const mem = sel.members.length && sel.members.length < all.length ? `&members=${sel.members.join(",")}` : "";
  return `format=${format}&include=${inc}${mem}`;
}
/** CDS Q6: the sheet groups files by filter. */
export function byFilter(items: DlItem[]) {
  const out: Record<string, DlItem[]> = {};
  for (const it of items) (out[it.channel ?? it.id] ??= []).push(it);
  return out;
}

// ------------------------------------------------------------------ 22-25: leaderboard
export type BoardRow = { member: string; name: string; points: number; minutes: number; avg_stars: number | null; tiers: Record<string, number>; subs: number; rank: number;
  is_you?: boolean; is_host?: boolean; rig?: { camera?: string | null; telescope?: string | null; image_scale?: number | null } | null; hours?: number; parties?: number; avatar?: any };
export const TIER_COLORS: Record<string, string> = { "5": "#FFC184", "4": "#F2A65E", "3": "#D88A4A", "2": "#B07048", "1": "#7F6A5A" };

/** Podium order on screen: 2nd, 1st, 3rd. */
export function podium(rows: BoardRow[]) {
  const top = rows.slice(0, 3);
  return [top[1], top[0], top[2]].filter(Boolean) as BoardRow[];
}
/** Bar segments (fraction of the member's minutes at each star level, 5 → 1). */
export function tierSegments(r: Pick<BoardRow, "tiers" | "minutes">) {
  const tot = Object.values(r.tiers ?? {}).reduce((a, b) => a + b, 0) || r.minutes || 1;
  return ["5", "4", "3", "2", "1"].map((k) => ({ k, frac: (r.tiers?.[k] ?? 0) / tot, minutes: r.tiers?.[k] ?? 0 })).filter((s) => s.minutes > 0);
}
export const fmtMin = (m: number) => (m >= 60 * 10 ? `${Math.round(m / 60)}h` : m >= 60 && Math.abs(m / 60 - Math.round(m / 60)) < 1e-9 ? `${m / 60}h` : `${Math.round(m)}m`);
export function tierChips(r: Pick<BoardRow, "tiers" | "minutes">, hours = false) {
  return tierSegments(r).map((s) => `★${s.k} ${hours ? `${Math.round(s.minutes / 60)}h` : `${Math.round(s.minutes)}m`}`);
}
export const stars = (n: number | null | undefined) => "★★★★★".slice(0, n ?? 0) + "☆☆☆☆☆".slice(0, 5 - (n ?? 0));
export function subPointsLine(s: { minutes: number; stars: number | null; points: number }) {
  const m = Math.round(s.minutes * 10) / 10;
  return s.stars == null ? `${m} min · unrated = 0 pts` : `${m} min × ${stars(s.stars)} = ${Math.round(s.points)} pts`;
}
export function scoreTierRows(r: Pick<BoardRow, "tiers">) {
  return ["5", "4", "3", "2", "1"].filter((k) => (r.tiers?.[k] ?? 0) > 0).map((k) => ({ k: Number(k), line: `${Math.round(r.tiers[k])} min × ${k}`, pts: Math.round(r.tiers[k] * Number(k)) }));
}
export const EXPLAINER = {
  title: "How points work",
  lead: "Every sub gets 1–5 stars for sharpness. Points = minutes × stars. Your score is the total of all your subs.",
  rows: [["≤ 80%", "≤ 1.8″"], ["≤ 95%", "≤ 2.4″"], ["≤ 110%", "≤ 3.2″"], ["≤ 130%", "≤ 4.5″"], ["> 130%", "> 4.5″"]] as [string, string][],
  notes: (median: number | null) => [
    `Compared with tonight's median${median ? ` (${median.toFixed(1)}″)` : ""} so bad seeing hits everyone the same. Early in the night, or under 20 subs, the fallback column is used.`,
    "Wide-field rigs are judged against what their pixels can show (2 px), so a lens isn't punished for its image scale.",
    "Stretched or trailed stars top out at ★★. Rejected subs (clouds, trails) score 0.",
    "Shooting alone or a solo party? The fallback column is used all night.",
  ],
};
export function sharpLine(s: { fwhm_px?: number | null; fwhm_as?: number | null; scale?: number | null; hfr_px?: number | null; round_pct?: number | null } | null) {
  if (!s || s.fwhm_px == null) return null;
  const parts = [`Stars are ${s.fwhm_px.toFixed(1)} px wide (FWHM ${s.fwhm_as != null ? `${s.fwhm_as.toFixed(1)}″` : "?"})`];
  if (s.scale) parts.push(`about as tight as ${s.scale.toFixed(2)}″/px can record`);
  if (s.hfr_px != null) parts.push(`half their light sits within ${s.hfr_px.toFixed(1)} px (HFR)`);
  if (s.round_pct != null) parts.push(`${Math.round(s.round_pct)}% round, so guiding held.`);
  return parts.join(" · ");
}
export function boardFoot(b: { total_minutes: number; rigs: number; median_as: number | null; note: string }) {
  return `${Math.round(b.total_minutes)} min from ${b.rigs} rig${b.rigs === 1 ? "" : "s"}${b.median_as ? ` · tonight's median star size ${b.median_as.toFixed(1)}″` : ""} · ${b.note === "Final" ? "final" : "updates with every sub"}`;
}
export const thousands = (n: number) => String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
