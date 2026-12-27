/** First-sub vs group-stack compare: clamp, pointer, keyboard, and source selection. */

export const COMPARE_SPLIT_MIN = 0;
export const COMPARE_SPLIT_MAX = 100;
export const COMPARE_SPLIT_DEFAULT = 50;
export const COMPARE_KEY_STEP = 2;

export const COMPARE_CSS = `
:root {
  --sp-compare-handle-size: 30px;
  --sp-compare-handle-bg: rgba(16,18,24,.72);
  --sp-compare-handle-fg: #F4F6FB;
  --sp-compare-handle-ring: #F2A65E;
  --sp-compare-line: rgba(255,255,255,.55);
  --sp-compare-line-width: 1px;
  --sp-compare-label-bg: rgba(16,18,24,.58);
  --sp-compare-label-fg: #F4F6FB;
  --sp-compare-label-hair: rgba(255,255,255,.10);
  --sp-compare-toggle-bg: rgba(16,18,24,.58);
  --sp-compare-toggle-fg: #F4F6FB;
  --sp-compare-toggle-on: #F2A65E;
  --sp-compare-stage-bg: #080C16;
  --sp-compare-z: 12;
  --sp-compare-blur: blur(24px) saturate(170%);
}
html.night {
  --sp-compare-handle-bg: rgba(20,0,0,.82);
  --sp-compare-handle-fg: #FF0000;
  --sp-compare-handle-ring: #FF0000;
  --sp-compare-line: rgba(255,0,0,.72);
  --sp-compare-label-bg: rgba(18,0,0,.72);
  --sp-compare-label-fg: #FF0000;
  --sp-compare-label-hair: rgba(255,0,0,.28);
  --sp-compare-toggle-bg: rgba(18,0,0,.78);
  --sp-compare-toggle-fg: #FF0000;
  --sp-compare-toggle-on: #FF0000;
  --sp-compare-stage-bg: #000000;
}
.sp-compare-pill, .sp-compare-toggle, .sp-compare-handle {
  background: var(--sp-compare-label-bg) !important;
  -webkit-backdrop-filter: blur(24px) saturate(170%);
  backdrop-filter: blur(24px) saturate(170%);
  box-shadow: inset 0 0 0 1px var(--sp-compare-label-hair);
}
.sp-compare-pill {
  height: 26px !important;
  border-radius: 13px !important;
  padding: 0 10px !important;
  display: flex !important;
  align-items: center !important;
  justify-content: center !important;
}
.sp-compare-pill, .sp-compare-pill * , .sp-compare-toggle, .sp-compare-toggle * {
  font-size: 12px !important;
  font-variant-numeric: tabular-nums;
  font-feature-settings: "tnum" 1;
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Inter", sans-serif !important;
  color: var(--sp-compare-label-fg) !important;
  letter-spacing: -0.01em;
}
.sp-compare-toggle {
  height: 26px !important;
  border-radius: 13px !important;
  padding: 0 11px !important;
  background: var(--sp-compare-toggle-bg) !important;
  border: 0 !important;
}
.sp-compare-toggle[aria-checked="true"], .sp-compare-toggle[data-on="1"] {
  box-shadow: inset 0 0 0 1px var(--sp-compare-toggle-on);
}
.sp-compare-line {
  width: 1px !important;
  background: var(--sp-compare-line) !important;
}
.sp-compare-handle {
  width: var(--sp-compare-handle-size) !important;
  height: var(--sp-compare-handle-size) !important;
  border-radius: 999px !important;
  background: var(--sp-compare-handle-bg) !important;
}
.sp-compare-handle[data-active="1"], .sp-compare-slider:focus .sp-compare-handle, .sp-compare-slider:focus-visible .sp-compare-handle {
  box-shadow: inset 0 0 0 1px var(--sp-compare-label-hair), 0 0 0 2px var(--sp-compare-handle-ring);
}
.sp-compare-dock {
  position: absolute;
  left: 12px;
  bottom: 48px;
  z-index: var(--sp-compare-z);
  display: flex;
  align-items: center;
  gap: 8px;
  pointer-events: auto;
}
@media (max-width: 430px) {
  .sp-compare-dock { left: 10px; bottom: 46px; }
  .sp-compare-pill { max-width: 46vw; }
}
@media (min-width: 1280px) {
  .sp-compare-dock { left: 16px; bottom: 52px; }
}
.micro .sp-compare-dock, .sb-live-tools .sp-compare-dock, [data-testid="theater-live"] .sp-compare-dock {
  position: relative !important;
  left: auto !important;
  right: auto !important;
  top: auto !important;
  bottom: auto !important;
  z-index: 26;
}
`.trim();

export type CompareMode = "first-sub" | "raw-processed";

export type CompareStack = {
  accepted_count?: number;
  preview_url?: string | null;
  first_sub_preview_available?: boolean;
  first_sub_preview_url?: string | null;
  raw_preview_url?: string | null;
  processed_preview_url?: string | null;
  display_preview_url?: string | null;
  compare_mode?: CompareMode | null;
  compare_subs?: number;
  stack_version?: number;
  preview_version?: number;
};

export type CompareSources = {
  mode: CompareMode;
  leftUrl: string;
  rightUrl: string;
  leftLabel: string;
  rightLabel: string;
};

export function clampSplit(value: number): number {
  if (!Number.isFinite(value)) return COMPARE_SPLIT_DEFAULT;
  return Math.max(COMPARE_SPLIT_MIN, Math.min(COMPARE_SPLIT_MAX, value));
}

export function splitFromPointer(clientX: number, left: number, width: number): number {
  if (!(width > 0) || !Number.isFinite(clientX) || !Number.isFinite(left)) return COMPARE_SPLIT_DEFAULT;
  return clampSplit(((clientX - left) / width) * 100);
}

export function splitFromKey(current: number, key: string, step: number = COMPARE_KEY_STEP): number {
  const now = clampSplit(current);
  if (key === "ArrowLeft" || key === "Left") return clampSplit(now - step);
  if (key === "ArrowRight" || key === "Right") return clampSplit(now + step);
  if (key === "Home") return COMPARE_SPLIT_MIN;
  if (key === "End") return COMPARE_SPLIT_MAX;
  return now;
}

export function splitFromDrag(startSplit: number, dx: number, width: number): number {
  if (!(width > 0) || !Number.isFinite(dx)) return clampSplit(startSplit);
  return clampSplit(startSplit + (dx / width) * 100);
}

function absUrl(server: string, path: string | null | undefined): string | null {
  if (!path) return null;
  if (/^https?:\/\//i.test(path) || path.startsWith("blob:") || path.startsWith("data:")) return path;
  return `${server || ""}${path}`;
}

export function resolveCompareSources(stack: CompareStack | null | undefined, server = ""): CompareSources | null {
  if (!stack) return null;
  const n = Number(stack.compare_subs ?? stack.accepted_count ?? 0) || 0;
  const first = absUrl(server, stack.first_sub_preview_url);
  const group = absUrl(server, stack.raw_preview_url || stack.preview_url);
  if ((stack.first_sub_preview_available || stack.compare_mode === "first-sub") && first && group) {
    return {
      mode: "first-sub",
      leftUrl: first,
      rightUrl: group,
      leftLabel: "Sub #1",
      rightLabel: n ? `Group Stack (${n} subs)` : "Group Stack",
    };
  }
  const raw = absUrl(server, stack.raw_preview_url || stack.preview_url);
  const processed = absUrl(server, stack.processed_preview_url || stack.display_preview_url);
  if (raw && processed && raw !== processed) {
    return {
      mode: "raw-processed",
      leftUrl: raw,
      rightUrl: processed,
      leftLabel: "Raw",
      rightLabel: "Processed",
    };
  }
  return null;
}

export function compareToken(name: string, fallback: string): string {
  try {
    const doc = (globalThis as { document?: Document }).document;
    if (!doc?.documentElement) return fallback;
    const value = getComputedStyle(doc.documentElement).getPropertyValue(name).trim();
    return value || fallback;
  } catch {
    return fallback;
  }
}

export function ensureCompareCss(): void {
  try {
    const doc = (globalThis as { document?: Document }).document;
    if (!doc) return;
    let style = doc.getElementById("sp-compare-style") as HTMLStyleElement | null;
    if (!style) {
      style = doc.createElement("style");
      style.id = "sp-compare-style";
      doc.head.appendChild(style);
    }
    style.textContent = COMPARE_CSS;
  } catch { /* native: tokens fall back to defaults */ }
}

export function webClass(name: string): Record<string, string> {
  return { className: name } as Record<string, string>;
}
