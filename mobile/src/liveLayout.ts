// Pure layout math for the v5 Livestream Live View (GDL_HANDOFF_SPEC A1). RN-free so node:test verifies it directly.
// Portrait: full-bleed image on top (54 %, 47.5 % on short phones like the SE), live chat below.
// Landscape: image left (~62 %), chat sidebar right (~0.36 of the safe width + the right inset).
// QA P2-M1: orientation comes from the WINDOW (never the stage/container), and while the keyboard is open the last
// orientation is kept, so a keyboard that shrinks the visible height (Android adjustResize, mobile web) can never flip
// portrait into side-by-side. In portrait the image shrinks instead, so chat + composer + Send stay visible.

export type Insets = { top: number; bottom: number; left: number; right: number };
export const NO_INSETS: Insets = { top: 0, bottom: 0, left: 0, right: 0 };

/** The desktop window keeps the dashboard on the phone column. 390 matches the 390×844 portrait spec. */
export const DESKTOP_PHONE_WIDTH = 390;

/** Present in the shipped web bundle. The desktop Frames tab must not stay a 390 px column. */
export const FRAMES_FILL_LAYOUT = "live-layout-frames-fill-window";

/** Frames tab uses the whole desktop window so a 1024 px window does not leave an empty half. */
export function framesWindowSize(windowW: number, windowH: number): { width: number; height: number } {
  return { width: Math.max(1, Math.round(windowW)), height: Math.max(1, Math.round(windowH)) };
}

/** A wide monitor must not turn the dashboard into the landscape sidebar. The column is the phone. */
export function desktopPhoneSize(windowW: number, windowH: number, desktop: boolean): { width: number; height: number } {
  const width = Math.max(1, Math.round(windowW));
  const height = Math.max(1, Math.round(windowH));
  if (!desktop) return { width, height };
  return { width: Math.min(DESKTOP_PHONE_WIDTH, width), height };
}

export type LiveStageLayout = {
  isLandscape: boolean;
  direction: "row" | "column";
  imageWidth: number;
  imageHeight: number;
  chatWidth: number;
  chatPadR: number;
  hudPadL: number;
  bottomPad: number;
};

/** Phone picture height for a frame of the given aspect (width/height). The stage is the frame, not a tall box around it. */
export function frameStageHeight(width: number, aspect: number): number {
  const safe = aspect > 0.2 && aspect < 8 ? aspect : 1.5;
  return Math.max(120, Math.round(Math.max(1, width) / safe));
}

/** Chat pane minimum while typing in portrait: header 34 + composer 56 + >= 4 rows of feed. */
export const CHAT_MIN_WITH_KEYBOARD = 200;
export const KEYBOARD_IMAGE_RATIO = 0.3;

/** Orientation from the window. While the keyboard is open, keep the orientation from before it opened (same width). */
export function resolveIsLandscape(
  windowW: number,
  windowH: number,
  keyboardOpen = false,
  prev: { isLandscape: boolean; width: number } | null = null,
): boolean {
  if (keyboardOpen && prev && Math.abs(prev.width - windowW) < 2) return prev.isLandscape;
  return windowW > windowH;
}

export function computeLiveStageLayout(
  W: number,
  H: number,
  ins: Insets = NO_INSETS,
  opts: { keyboardOpen?: boolean; keyboardHeight?: number; isLandscape?: boolean; chatCollapsed?: boolean; watch?: boolean } = {},
): LiveStageLayout {
  const w = Math.max(1, Math.round(W));
  const h = Math.max(1, Math.round(H));
  const landscape = opts.isLandscape ?? w > h;
  if (landscape) {
    const safeW = w - ins.left - ins.right;
    const chatW = opts.chatCollapsed ? 0 : Math.min(380, Math.max(300, Math.round(safeW * 0.36) + ins.right)); // 844x390 (59/59) -> 320
    return {
      isLandscape: true, direction: "row", imageWidth: w - chatW, imageHeight: h, chatWidth: chatW,
      chatPadR: Math.max(12, ins.right), hudPadL: Math.max(12, ins.left), bottomPad: ins.bottom,
    };
  }
  if (opts.chatCollapsed) {
    const bar = 72 + ins.bottom;
    return {
      isLandscape: false, direction: "column", imageWidth: w, imageHeight: Math.max(120, h - bar), chatWidth: 0,
      chatPadR: 16, hudPadL: Math.max(12, ins.left), bottomPad: ins.bottom,
    };
  }
  const ratio = opts.watch ? 0.78 : (h < 740 ? 0.475 : 0.54); // SE 375x667 -> 317 pt ; 390x844 -> 456 pt ; phone guest 0.78
  let imageHeight = Math.round(h * ratio);
  if (opts.keyboardOpen) {
    const kb = Math.max(0, opts.keyboardHeight ?? 0);
    const visible = h - kb;
    imageHeight = Math.max(80, Math.min(Math.round(h * KEYBOARD_IMAGE_RATIO), visible - CHAT_MIN_WITH_KEYBOARD));
  }
  return {
    isLandscape: false, direction: "column", imageWidth: w, imageHeight, chatWidth: w,
    chatPadR: 16, hudPadL: 12, bottomPad: ins.bottom,
  };
}

/** Convert screen page coordinates into coordinates centered on an image box whose top-left is (boxX, boxY). */
export function pinchCenterInBox(pageX: number, pageY: number, boxX: number, boxY: number, boxW: number, boxH: number): { cx: number; cy: number } {
  return { cx: pageX - (boxX + boxW / 2), cy: pageY - (boxY + boxH / 2) };
}

/** Title-pill meta parts: "15 subs", "1.0 h". member_count is members, not live viewers: it lives in the chat header. */
export function liveMetaParts(opts: { accepted?: number | null; totalExposureSec?: number | null }): string[] {
  const parts: string[] = [];
  const subs = opts.accepted ?? 0;
  parts.push(`${subs} ${subs === 1 ? "sub" : "subs"}`);
  const sec = opts.totalExposureSec ?? 0;
  if (sec > 0) {
    const mins = Math.round(sec / 60);
    parts.push(mins >= 60 ? `${(sec / 3600).toFixed(1)} h total` : `${mins} min total`);
  }
  return parts;
}

/** Same words as the host's "Last frame" line (formatAgo): seconds, then minutes, then hours. */
export function formatAge(seconds: number): string {
  const delta = Math.max(0, Math.round(seconds));
  if (delta < 5) return "just now";
  if (delta < 60) return `${delta} s ago`;
  if (delta < 3600) {
    const minutes = Math.round(delta / 60);
    return minutes === 1 ? "1 min ago" : `${minutes} min ago`;
  }
  if (delta < 86400) {
    const hours = Math.round(delta / 3600);
    return hours === 1 ? "1 h ago" : `${hours} h ago`;
  }
  const days = Math.round(delta / 86400);
  return days === 1 ? "1 d ago" : `${days} d ago`;
}

/** Phone guest status. Plain text, not a button. Age is omitted until the server has a frame time. */
export function guestWatchLine(subs: number, updatedSecondsAgo: number | null): string {
  const n = Math.max(0, Math.round(subs));
  if (n <= 0) return "Live · waiting for the first sub";
  const base = `Live · ${n} ${n === 1 ? "sub" : "subs"}`;
  if (updatedSecondsAgo == null) return base;
  return `${base} · updated ${formatAge(updatedSecondsAgo)}`;
}

export function inviteTurnedOff(detail: string | null | undefined): boolean {
  return /turned off/i.test(detail || "");
}

/** Compact one-line status (LIVE · 15 subs · 1.0 h). */
export function formatLiveMeta(opts: { status?: string | null; accepted?: number | null; totalExposureSec?: number | null; memberCount?: number | null }): string {
  return [...(opts.status === "live" ? ["LIVE"] : []), ...liveMetaParts(opts)].join(" · ");
}

/** "Tuesday 24 November" -> "Tue 24 Nov" (Tools sheet header, matches Library): keeps "4 members" on one 390 pt line. */
export function shortNightLabel(label: string | null | undefined): string {
  return (label ?? "").replace(/\b(Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*day\b/g, "$1")
    .replace(/\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]+\b/g, "$1").trim();
}

export const membersLabel = (n: number | null | undefined) => `${n ?? 0} ${(n ?? 0) === 1 ? "member" : "members"}`;
