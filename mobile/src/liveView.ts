// Live-room decisions shared by the desktop view: which stack image to ask for,
// how to read the response, and where a member's field sits on that image.

import { savedPickBadges } from "./calibrationStatus";
import { project } from "./sky";
import { corners } from "./astronomy";

export type StackView = "global" | "personal" | "coverage";
export type PersonalPick = { rig: string; filter: string; channel: string };

const STALE_AFTER_S = 120;

export function viewRequest(stackId: string, view: StackView, personal?: Partial<PersonalPick> | null, processed = false, enhanceUrl?: string | null) {
  if (processed) {
    if (!enhanceUrl) return { ready: false as const, url: null, processed: true, reason: "not-processed" as const };
    return { ready: true as const, url: enhanceUrl, processed: true, reason: null };
  }
  if (view === "personal" && !(personal?.rig && personal.filter && personal.channel)) {
    return { ready: false as const, url: `/api/stacks/${stackId}/views/personal`, processed: false, reason: "select-rig-filter-channel" as const };
  }
  const query = view === "personal"
    ? `?format=png&rig=${encodeURIComponent(personal!.rig!)}&filter=${encodeURIComponent(personal!.filter!)}&channel=${encodeURIComponent(personal!.channel!)}`
    : "";
  return { ready: true as const, url: `/api/stacks/${stackId}/views/${view}${query}`, processed: false, reason: null };
}

export function interpretView(status: number, contentType: string | null, fallback: string | null, detail = "") {
  const usingFallback = fallback === "current-stack";
  const message = usingFallback ? "Showing the current stack." : null;
  if (status === 403) return { ok: false, permission: false, fallback: usingFallback, unavailable: false, catalog: false, message: "Join this party to see this view." };
  if (status === 404 || detail.toLowerCase().includes("unavailable")) {
    return { ok: false, permission: true, fallback: usingFallback, unavailable: true, catalog: false, message: "Registered frames are unavailable." };
  }
  if (status === 422) return { ok: false, permission: true, fallback: usingFallback, unavailable: false, catalog: false, message: "Select a rig, filter and channel." };
  const kind = (contentType || "").split(";")[0].trim().toLowerCase();
  if (status === 200 && kind === "application/json") return { ok: true, permission: true, fallback: usingFallback, unavailable: false, catalog: true, message };
  if (status === 200 && kind.startsWith("image/")) return { ok: true, permission: true, fallback: usingFallback, unavailable: false, catalog: false, message };
  return { ok: false, permission: true, fallback: usingFallback, unavailable: false, catalog: false, message: "The view could not be loaded." };
}

export function keepRevision(shown: number | null, incoming: number | null): boolean {
  if (incoming == null) return false;
  if (shown == null) return true;
  return incoming >= shown;
}

export function telemetryStale(preview: { age_s?: number | null; updated_at?: string | null } | null | undefined, now = new Date()): boolean {
  if (!preview) return true;
  if (typeof preview.age_s === "number" && preview.age_s > STALE_AFTER_S) return true;
  if (!preview.updated_at) return preview.age_s == null;
  const updated = Date.parse(preview.updated_at);
  if (Number.isNaN(updated)) return true;
  return (now.getTime() - updated) / 1000 > STALE_AFTER_S;
}

export function timelineBadges(
  calibration?: { flat?: boolean; dark?: boolean; bias?: boolean; darkflat?: boolean; status?: string } | readonly string[] | null,
): string[] {
  // Saved picks are kind names (the Frames badge). Member flags from the party payload stay false
  // even after those picks are applied, so the Timeline must accept the same kind list.
  const kinds = Array.isArray(calibration)
    ? [...calibration]
    : (["flat", "darkflat", "dark", "bias"] as const).filter((kind) => !!(calibration as { flat?: boolean; dark?: boolean; bias?: boolean; darkflat?: boolean } | null | undefined)?.[kind]);
  return savedPickBadges(kinds).map((badge) => badge.label);
}

export function calibrationMarks(calibration?: { flat?: boolean; dark?: boolean; bias?: boolean; darkflat?: boolean; status?: string } | null, _autocal?: { active?: boolean } | null): string[] {
  const flags = calibration || {};
  const real = !!flags.flat && !!(flags.dark || flags.bias || flags.darkflat) || flags.status === "calibrated";
  // Saved picks turn Auto off. No picks is not labeled Auto-calibrated on the Timeline.
  return real ? ["Real calibration"] : [];
}

export const FRAME_COLORS = ["#21dce8", "#f2a65e", "#46e88c", "#7eb6ff", "#ffb020", "#ff7a7a", "#9ad7c8", "#e8d27a"];

export function assignColors(members: string[]): Record<string, string> {
  const out: Record<string, string> = {};
  let index = 0;
  for (const member of members) {
    if (out[member]) continue;
    out[member] = FRAME_COLORS[index % FRAME_COLORS.length];
    index += 1;
  }
  return out;
}

export function framePixels(
  frameCorners: [number, number][],
  ra0: number, dec0: number,
  width: number, height: number,
  fieldW: number, fieldH: number,
  paDeg = 0,
): [number, number][] {
  if (fieldW <= 0 || fieldH <= 0 || width <= 0 || height <= 0) return [];
  const angle = paDeg * Math.PI / 180;
  const right = [-Math.cos(angle), Math.sin(angle)];
  const up = [Math.sin(angle), Math.cos(angle)];
  return frameCorners.map(([ra, dec]) => {
    const [xi, eta] = project(ra, dec, ra0, dec0);
    const alongRight = xi * right[0] + eta * right[1];
    const alongUp = xi * up[0] + eta * up[1];
    return [
      width / 2 + alongRight / (fieldW / 2) * (width / 2),
      height / 2 - alongUp / (fieldH / 2) * (height / 2),
    ];
  });
}

export function centeredFrame(ra: number, dec: number, pa: number, w: number, h: number) {
  return corners(ra, dec, pa, w, h);
}

export function mosaicPanels(spec: string | null | undefined, widthDeg: number, heightDeg: number) {
  if (!spec || !spec.trim()) return [];
  const text = spec.trim();
  const match = text.match(/^(\d+)\s*[x×]\s*(\d+)$/i);
  if (!match) return [{ column: 0, row: 0, dXi: 0, dEta: 0, label: text }];
  const cols = Math.max(1, Math.min(Number(match[1]), 8));
  const rows = Math.max(1, Math.min(Number(match[2]), 8));
  const panels = [];
  for (let row = 0; row < rows; row += 1) {
    for (let col = 0; col < cols; col += 1) {
      panels.push({
        column: col, row,
        dXi: (col - (cols - 1) / 2) * widthDeg,
        dEta: ((rows - 1) / 2 - row) * heightDeg,
        label: `${row * cols + col + 1}/${cols * rows}`,
      });
    }
  }
  return panels;
}

/** Marker the shipped web bundle must contain. The desktop Frames tab fills the window. */
export const FRAMES_FILL_LAYOUT = "live-layout-frames-fill-window";

/** Desktop Frames cal bar. The phone room's bar is not mounted on the desktop shell. */
export const STARBOARD_SAVED_PICKS = "starboard-saved-picks";

export const COORDINATES_MISSING_WARNING = "coordinates-missing-warning";

export function coordinateWarningLabel(codes: readonly string[]): string | null {
  return codes.includes("coordinates_missing") ? "No coordinates - not checked against the target" : null;
}

/** Starboard sidebar. The Frames picture is laid out in the space beside it. */
export const FRAMES_SIDEBAR_PX = 208;

/** Live View at a laptop width uses an icon rail so the picture can be wide. */
export const LIVE_RAIL_PX = 56;

/** At this width and below, Live View uses the rail, one compact toolbar, and a side chat. */
export const LIVE_COMPACT_MAX = 1100;

export type FramesFill = {
  marker: typeof FRAMES_FILL_LAYOUT;
  mode: "image" | "side" | "bottom";
  imageWidth: number;
  imageHeight: number;
  panelWidth: number;
  panelHeight: number;
  chromeBottom: number;
  chatTop: number;
  tabsOverlapChat: false;
};

/**
 * Frames tab geometry. The picture is the large region. Up to a laptop width the
 * nav is an icon rail and chat sits beside the stage. Wider windows keep the full
 * sidebar and a side chat once there is room. Tabs stay above the chat.
 */
export function framesFillLayout(
  windowW: number,
  windowH: number,
  opts: { chat?: boolean; list?: boolean; sidebar?: number } = {},
): FramesFill {
  const width = Math.max(1, Math.round(windowW));
  const height = Math.max(1, Math.round(windowH));
  const compact = width <= LIVE_COMPACT_MAX;
  const sidebar = Math.max(0, opts.sidebar ?? (compact ? LIVE_RAIL_PX : FRAMES_SIDEBAR_PX));
  const contentW = Math.max(1, width - sidebar);
  const chromeBottom = compact ? 90 : (height <= 800 ? 132 : 112);
  const listH = opts.list ? 64 : 0;
  const wide = !compact && contentW >= 860 && width > 1024;
  const chat = !!opts.chat;
  const side = chat && (compact || wide);
  const bottom = chat && !side;
  const panelWidth = side ? (compact ? 270 : Math.min(280, Math.floor(contentW * 0.26))) : 0;
  const panelHeight = bottom ? Math.min(200, Math.floor(height * 0.26)) : 0;
  const imageWidth = Math.max(1, contentW - panelWidth);
  const imageHeight = Math.max(160, height - chromeBottom - panelHeight - listH);
  return {
    marker: FRAMES_FILL_LAYOUT,
    mode: side ? "side" : bottom ? "bottom" : "image",
    imageWidth,
    imageHeight,
    panelWidth,
    panelHeight,
    chromeBottom,
    chatTop: bottom ? height - panelHeight : chromeBottom,
    tabsOverlapChat: false,
  };
}

export function insidePolygon(pt: [number, number], poly: [number, number][]): boolean {
  let ok = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if ((yi > pt[1]) !== (yj > pt[1]) && pt[0] < ((xj - xi) * (pt[1] - yi)) / (yj - yi) + xi) ok = !ok;
  }
  return ok;
}
