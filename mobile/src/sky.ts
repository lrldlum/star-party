// Sky view geometry for the phone: gnomonic projection around the target (same maths as
// backend/app/engine/sky.py), screen fitting, member colors, edge segments and tap hit-testing.
export type Corner = [number, number]; // [ra, dec] degrees
export type SkyRig = {
  name?: string; camera?: string; telescope?: string; image_scale_arcsec_px?: number; fov_deg?: [number, number];
  binning?: number; effective_focal_mm?: number; focal_mm?: number; reducer_factor?: number;
  sensor_w_mm?: number; sensor_h_mm?: number; pixel_um?: number; width_px?: number; height_px?: number; binned_px?: [number, number];
};
export type SkyFrame = {
  member: string; key?: string; rig_count?: number; name?: string; source: "solved" | "estimated" | "pending" | "fov"; via?: string; ra?: number; dec?: number; pa_deg?: number;
  width_deg?: number; height_deg?: number; scale_arcsec_px?: number; corners?: Corner[]; rig?: SkyRig | null; at?: number;
};
export type SkyStar = { ra: number; dec: number; vmag: number; name?: string };
export type SkyIntersection = { count: number; sq_deg: number; tangent: [number, number][]; corners: Corner[] };
export type SkyAnalysis = {
  pairs: { a: string; b: string; overlap_pct: number; overlap_sq_deg: number }[];
  coverage: { union_sq_deg: number; all_members_sq_deg: number; by_count: Record<string, number> };
  intersection?: SkyIntersection;
};
export type SkySurvey = { hips?: string; credit?: string; path?: string; projection?: string; format?: string };
export type SkyData = {
  target: string; center: { ra: number; dec: number } | null; frames: SkyFrame[]; pending: SkyFrame[]; version: number;
  fov?: SkyFrame[]; analysis?: SkyAnalysis; fov_analysis?: SkyAnalysis;
  stars?: SkyStar[]; catalog?: string; survey?: SkySurvey;
};
export type OverlayMode = { fov: boolean; frames: boolean };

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

export function deproject(xi: number, eta: number, ra0: number, dec0: number): [number, number] {
  const x = xi * rad, y = eta * rad, a0 = ra0 * rad, d0 = dec0 * rad;
  const rho = Math.hypot(x, y);
  if (rho === 0) return [((ra0 % 360) + 360) % 360, dec0];
  const c = Math.atan(rho);
  const dec = Math.asin(Math.cos(c) * Math.sin(d0) + y * Math.sin(c) * Math.cos(d0) / rho);
  const ra = a0 + Math.atan2(x * Math.sin(c), rho * Math.cos(d0) * Math.cos(c) - y * Math.sin(d0) * Math.sin(c));
  return [((ra / rad) % 360 + 360) % 360, dec / rad];
}

/** FOV in degrees from pixel scale. */
export function fovDeg(scaleArcsecPx: number, widthPx: number, heightPx: number): [number, number] {
  return [scaleArcsecPx * widthPx / 3600, scaleArcsecPx * heightPx / 3600];
}

/** FOV from pixel size, resolution, focal length and reducer. Binning changes scale, not the field. */
export function fovFromOptics(pixelUm: number, widthPx: number, heightPx: number, focalMm: number, binning = 1, reducer = 1): [number, number] {
  const efl = focalMm * reducer;
  const scale = 206.265 * pixelUm * binning / efl;
  return fovDeg(scale, Math.floor(widthPx / binning), Math.floor(heightPx / binning));
}

/** FOV from sensor millimetres and focal length: 2 atan(sensor / (2 EFL)). */
export function fovFromSensorMm(sensorWMm: number, sensorHMm: number, focalMm: number, reducer = 1): [number, number] {
  const efl = focalMm * reducer;
  if (efl <= 0 || sensorWMm <= 0 || sensorHMm <= 0) throw new Error("sensor size and focal length must be positive");
  return [Math.atan(sensorWMm / (2 * efl)) * 2 / rad, Math.atan(sensorHMm / (2 * efl)) * 2 / rad];
}

export function fovArcmin(widthDeg: number, heightDeg: number): [number, number] {
  return [widthDeg * 60, heightDeg * 60];
}

function pair(value: unknown): [number, number] | null {
  if (!Array.isArray(value) || value.length < 2) return null;
  const w = Number(value[0]), h = Number(value[1]);
  return w > 0 && h > 0 && Number.isFinite(w) && Number.isFinite(h) ? [w, h] : null;
}

/** FOV from a rig snapshot: sensor mm + focal length, then stored fov_deg, then pixels. */
export function rigFov(rig: SkyRig | null | undefined): [number, number] | null {
  if (!rig) return null;
  let sensorW = rig.sensor_w_mm, sensorH = rig.sensor_h_mm;
  if ((sensorW == null || sensorH == null) && rig.pixel_um && rig.width_px && rig.height_px) {
    sensorW = rig.width_px * rig.pixel_um / 1000;
    sensorH = rig.height_px * rig.pixel_um / 1000;
  }
  const reducer = rig.reducer_factor ?? 1;
  try {
    if (sensorW && sensorH && rig.effective_focal_mm) return fovFromSensorMm(sensorW, sensorH, rig.effective_focal_mm, 1);
    if (sensorW && sensorH && rig.focal_mm) return fovFromSensorMm(sensorW, sensorH, rig.focal_mm, reducer);
  } catch { /* fall through to stored optics */ }
  const stored = pair(rig.fov_deg);
  if (stored) return stored;
  const binned = pair(rig.binned_px);
  if (rig.image_scale_arcsec_px && binned) return fovDeg(rig.image_scale_arcsec_px, binned[0], binned[1]);
  if (rig.pixel_um && rig.width_px && rig.height_px && (rig.effective_focal_mm || rig.focal_mm)) {
    const fl = rig.effective_focal_mm || rig.focal_mm!;
    const red = rig.effective_focal_mm ? 1 : reducer;
    try { return fovFromOptics(rig.pixel_um, rig.width_px, rig.height_px, fl, rig.binning || 1, red); } catch { return null; }
  }
  return null;
}

/** RA/Dec of the four corners, "up" at PA east of north, east to the left. */
export function corners(ra: number, dec: number, paDeg: number, wDeg: number, hDeg: number): Corner[] {
  const t = paDeg * rad;
  const up: [number, number] = [Math.sin(t), Math.cos(t)];
  const right: [number, number] = [-Math.cos(t), Math.sin(t)];
  const out: Corner[] = [];
  for (const [sx, sy] of [[-1, 1], [1, 1], [1, -1], [-1, -1]] as const) {
    const xi = sx * wDeg / 2 * right[0] + sy * hDeg / 2 * up[0];
    const eta = sx * wDeg / 2 * right[1] + sy * hDeg / 2 * up[1];
    out.push(deproject(xi, eta, ra, dec));
  }
  return out;
}

export function polygonArea(pts: [number, number][]): number {
  let a = 0;
  for (let i = 0; i < pts.length; i++) {
    const [x1, y1] = pts[i], [x2, y2] = pts[(i + 1) % pts.length];
    a += x1 * y2 - x2 * y1;
  }
  return Math.abs(a) / 2;
}

function ccw(pts: [number, number][]): [number, number][] {
  let a = 0;
  for (let i = 0; i < pts.length; i++) {
    const [x1, y1] = pts[i], [x2, y2] = pts[(i + 1) % pts.length];
    a += x1 * y2 - x2 * y1;
  }
  return a > 0 ? pts : [...pts].reverse();
}

/** Sutherland-Hodgman clip of a polygon against a convex polygon. */
export function clipPolygon(subject: [number, number][], clipper: [number, number][]): [number, number][] {
  let out = ccw(subject.map((p) => [...p] as [number, number]));
  const cl = ccw(clipper.map((p) => [...p] as [number, number]));
  const inside = (p: [number, number], a: [number, number], b: [number, number]) =>
    (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) >= -1e-15;
  const cross = (p: [number, number], q: [number, number], a: [number, number], b: [number, number]): [number, number] => {
    const den = (p[0] - q[0]) * (a[1] - b[1]) - (p[1] - q[1]) * (a[0] - b[0]);
    if (den === 0) return q;
    const t = ((p[0] - a[0]) * (a[1] - b[1]) - (p[1] - a[1]) * (a[0] - b[0])) / den;
    return [p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])];
  };
  for (let e = 0; e < cl.length; e++) {
    if (!out.length) break;
    const a = cl[e], b = cl[(e + 1) % cl.length];
    const inp = out;
    out = [];
    for (let i = 0; i < inp.length; i++) {
      const p = inp[i], q = inp[(i + inp.length - 1) % inp.length];
      if (inside(p, a, b)) {
        if (!inside(q, a, b)) out.push(cross(q, p, a, b));
        out.push(p);
      } else if (inside(q, a, b)) out.push(cross(q, p, a, b));
    }
  }
  return out;
}

/** Common overlap of every footprint that has corners, as RA/Dec. */
export function overlapIntersection(frames: SkyFrame[], ra0: number, dec0: number): SkyIntersection {
  const polys = frames.filter((f) => f.corners?.length).map((f) => f.corners!.map((c) => project(c[0], c[1], ra0, dec0)));
  const empty: SkyIntersection = { count: polys.length, sq_deg: 0, tangent: [], corners: [] };
  if (polys.length < 2) return empty;
  let acc = polys[0];
  for (let i = 1; i < polys.length; i++) {
    acc = clipPolygon(acc, polys[i]);
    if (acc.length < 3) return empty;
  }
  return {
    count: polys.length,
    sq_deg: polygonArea(acc),
    tangent: acc,
    corners: acc.map(([xi, eta]) => deproject(xi, eta, ra0, dec0)),
  };
}

/** Horizontal fill spans for a screen polygon, used when SVG is unavailable. */
export function polygonSpans(pts: [number, number][], step = 2): { y: number; x0: number; x1: number }[] {
  if (pts.length < 3) return [];
  const ys = pts.map((p) => p[1]);
  const y0 = Math.floor(Math.min(...ys)), y1 = Math.ceil(Math.max(...ys));
  const spans: { y: number; x0: number; x1: number }[] = [];
  for (let y = y0; y <= y1; y += step) {
    const xs: number[] = [];
    for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
      const [xi, yi] = pts[i], [xj, yj] = pts[j];
      if ((yi > y) !== (yj > y)) xs.push(((xj - xi) * (y - yi)) / ((yj - yi) || 1e-12) + xi);
    }
    xs.sort((a, b) => a - b);
    for (let k = 0; k + 1 < xs.length; k += 2) spans.push({ y, x0: xs[k], x1: xs[k + 1] });
  }
  return spans;
}

export function fovFootprints(data: SkyData): SkyFrame[] {
  if (data.fov?.length) return data.fov.filter((f) => f.corners?.length);
  if (!data.center) return [];
  const seen = new Set<string>();
  const out: SkyFrame[] = [];
  for (const f of [...data.frames, ...data.pending]) {
    const key = frameKey(f);
    if (seen.has(key)) continue;
    const size = rigFov(f.rig) || (f.width_deg && f.height_deg ? [f.width_deg, f.height_deg] as [number, number] : null);
    if (!size) continue;
    seen.add(key);
    const ra = f.ra ?? data.center.ra, dec = f.dec ?? data.center.dec, pa = f.pa_deg ?? 0;
    out.push({ ...f, source: "fov", width_deg: size[0], height_deg: size[1], corners: corners(ra, dec, pa, size[0], size[1]), via: "rig focal length and sensor" });
  }
  return out;
}

export function frameFootprints(data: SkyData): SkyFrame[] {
  return [...data.frames, ...data.pending].filter((f) => f.corners?.length);
}

export function overlayFrames(data: SkyData, mode: OverlayMode): SkyFrame[] {
  const out: SkyFrame[] = [];
  if (mode.fov) out.push(...fovFootprints(data));
  if (mode.frames) out.push(...frameFootprints(data));
  return out;
}

export function surveyRequest(ra: number, dec: number, fovDegLargest: number, width: number, height: number, path = "/api/sky/survey"): string {
  const fov = Math.min(20, Math.max(0.02, fovDegLargest));
  const w = Math.min(1024, Math.max(32, Math.round(width)));
  const h = Math.min(1024, Math.max(32, Math.round(height)));
  return `${path}?ra=${ra.toFixed(5)}&dec=${dec.toFixed(5)}&fov=${fov.toFixed(5)}&width=${w}&height=${h}`;
}

/** Largest-dimension FOV of a fitted gnomonic view, matching hips2fits `fov`. */
export function viewSurveyFov(view: View, w: number, h: number): number {
  return Math.max(w, h) / Math.max(view.k, 1e-6);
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
  for (const f of [...data.frames, ...data.pending, ...(data.fov ?? [])]) for (const c of f.corners ?? []) {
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
  if (f.source === "fov") return "FOV · rig focal length and sensor";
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
  const shared = a.intersection?.sq_deg ?? a.coverage.all_members_sq_deg;
  return `Covered ${sq(a.coverage.union_sq_deg)} · all ${d.frames.length} overlap on ${sq(shared)}`;
}

export function overlapLabel(intersection: SkyIntersection | undefined, members: number): string {
  if (!intersection || members < 2) return members ? "One footprint so far" : "No footprints yet";
  if (!intersection.sq_deg) return "No common overlap";
  const sq = intersection.sq_deg < 1 ? `${(intersection.sq_deg * 3600).toFixed(0)} arcmin²` : `${intersection.sq_deg.toFixed(2)} deg²`;
  return `Common overlap ${sq} · ${members} footprints`;
}
