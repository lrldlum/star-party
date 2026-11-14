// Sky view geometry for the phone: gnomonic projection around the target (same maths as
// backend/app/engine/sky.py), screen fitting, member colors, edge segments and tap hit-testing.
export type Corner = [number, number]; // [ra, dec] degrees
export type SkyRig = { name?: string; camera?: string; telescope?: string; image_scale_arcsec_px?: number; fov_deg?: [number, number]; binning?: number; effective_focal_mm?: number };
export type SkyFrame = {
  member: string; key?: string; rig_count?: number; name?: string; source: "solved" | "estimated" | "pending"; via?: string; ra?: number; dec?: number; pa_deg?: number;
  width_deg?: number; height_deg?: number; scale_arcsec_px?: number; corners?: Corner[]; rig?: SkyRig | null; at?: number;
};
export type SkyStar = { ra: number; dec: number; vmag: number; name?: string };
export type SkyData = {
  target: string; center: { ra: number; dec: number } | null; frames: SkyFrame[]; pending: SkyFrame[]; version: number;
  analysis?: { pairs: { a: string; b: string; overlap_pct: number; overlap_sq_deg: number }[]; coverage: { union_sq_deg: number; all_members_sq_deg: number; by_count: Record<string, number> } };
  stars?: SkyStar[]; catalog?: string;
};

export const MEMBER_COLORS = ["#f2a541", "#4fd1c5", "#f472b6", "#a78bfa", "#60a5fa", "#facc15", "#34d399", "#fb7185"];

const rad = Math.PI / 180;

/** Standard coordinates (degrees): xi grows east, eta grows north. */
export function project(ra: number, dec: number, ra0: number, dec0: number): [number, number] {
  const a = ra * rad, d = dec * rad, a0 = ra0 * rad, d0 = dec0 * rad;
  const cosc = Math.sin(d0) * Math.sin(d) + Math.cos(d0) * Math.cos(d) * Math.cos(a - a0);
  const xi = (Math.cos(d) * Math.sin(a - a0)) / cosc;
  const eta = (Math.cos(d0) * Math.sin(d) - Math.sin(d0) * Math.cos(d) * Math.cos(a - a0)) / cosc;
  return [xi / rad, eta / rad];
}

/** Colors stay with a member across updates: by order of first appearance in the member list. */
export function memberColors(members: string[]): Record<string, string> {
  const out: Record<string, string> = {};
  [...members].forEach((m, i) => { out[m] = MEMBER_COLORS[i % MEMBER_COLORS.length]; });
  return out;
}

export type View = { cx: number; cy: number; k: number; ra0: number; dec0: number };

/** Fit every frame (solved, estimated and rig-sized pending) into w × h with a margin. North up, east left. */
export function fitView(data: SkyData, w: number, h: number, margin = 0.12): View | null {
  if (!data.center) return null;
  const { ra, dec } = data.center;
  let ext = 0.25;
  for (const f of [...data.frames, ...data.pending]) for (const c of f.corners ?? []) {
    const [x, y] = project(c[0], c[1], ra, dec);
    ext = Math.max(ext, Math.abs(x) * (h / w), Math.abs(y));
  }
  const k = (h / 2) * (1 - margin) / ext;
  return { cx: w / 2, cy: h / 2, k, ra0: ra, dec0: dec };
}

export function toScreen(v: View, ra: number, dec: number): [number, number] {
  const [xi, eta] = project(ra, dec, v.ra0, v.dec0);
  return [v.cx - xi * v.k, v.cy - eta * v.k];
}

/** A polygon's edges as {x, y, len, angle} for drawing with rotated 2-px Views (no SVG dependency). */
export function edges(points: [number, number][]) {
  return points.map((p, i) => {
    const q = points[(i + 1) % points.length];
    const dx = q[0] - p[0], dy = q[1] - p[1];
    const len = Math.hypot(dx, dy);
    return { x: (p[0] + q[0]) / 2 - len / 2, y: (p[1] + q[1]) / 2, len, angle: Math.atan2(dy, dx) / rad };
  });
}

export function inside(pt: [number, number], poly: [number, number][]): boolean {
  let ok = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if (yi > pt[1] !== yj > pt[1] && pt[0] < ((xj - xi) * (pt[1] - yi)) / (yj - yi) + xi) ok = !ok;
  }
  return ok;
}

/** The frame under a tap: the smallest one containing the point (so a small frame inside a big one wins). */
export function frameAt(v: View, frames: SkyFrame[], pt: [number, number]): SkyFrame | null {
  let best: SkyFrame | null = null, area = Infinity;
  for (const f of frames) {
    if (!f.corners) continue;
    const poly = f.corners.map((c) => toScreen(v, c[0], c[1]));
    if (!inside(pt, poly)) continue;
    const a = (f.width_deg ?? 1) * (f.height_deg ?? 1);
    if (a < area) { best = f; area = a; }
  }
  return best;
}

/** Star dot size from magnitude. */
export function starRadius(vmag: number): number {
  return Math.max(0.8, Math.min(5, 4.2 - 0.6 * vmag + 1.6));
}

export function sourceText(f: SkyFrame): string {
  if (f.source === "solved") return `Solved${f.via ? ` · ${f.via}` : ""}`;
  if (f.source === "estimated") return "Estimated · mount pointing + rig scale, pending plate solve";
  return f.corners ? "Pending solve · sized from rig" : "Pending · no subs or rig yet";
}

export function fovLabel(f: SkyFrame): string {
  if (!f.width_deg || !f.height_deg) return "";
  const am = (d: number) => (d >= 2 ? `${d.toFixed(2)}°` : `${(d * 60).toFixed(0)}′`);
  return `${am(f.width_deg)} × ${am(f.height_deg)}`;
}

/** One frame per member rig: the key is the member id, or member:rig_id when they shoot with more than one rig. */
export const frameKey = (f: SkyFrame): string => f.key ?? f.member;

/** Short map tag: the member's name, plus the rig when they have more than one frame. */
export function frameTag(f: SkyFrame): string {
  return `${f.name ?? f.member}${(f.rig_count ?? 1) > 1 && f.rig?.name ? ` · ${f.rig.name}` : ""}${f.source !== "solved" ? " · pending" : ""}`;
}

/** "6 of 7 frames solved": counts rigs (frames), not people. */
export function solvedText(d: SkyData): string {
  const n = d.frames.length + d.pending.length, k = d.frames.filter((f) => f.source === "solved").length;
  const people = new Set([...d.frames, ...d.pending].map((f) => f.member)).size;
  return `${k} of ${n} frame${n === 1 ? "" : "s"} solved${people !== n ? ` · ${people} members, ${n} rigs` : ""}`;
}

export function frameTitle(f: SkyFrame): string {
  return `${f.name ?? f.member}${f.rig?.name ? ` · ${f.rig.name}` : ""}`;
}

export function coverageText(d: SkyData): string {
  const a = d.analysis;
  if (!a || d.frames.length < 2) return d.frames.length ? "One frame so far" : "No frames yet";
  const sq = (x: number) => (x < 1 ? `${(x * 3600).toFixed(0)} arcmin²` : `${x.toFixed(2)} deg²`);
  return `Covered ${sq(a.coverage.union_sq_deg)} · all ${d.frames.length} overlap on ${sq(a.coverage.all_members_sq_deg)}`;
}
