// Pure layout math for the livestream-style Party Live View (portrait: image on top, chat below;
// landscape: image on the left, live chat panel on the right). Kept RN-free so node:test verifies it directly.

export type LiveStageLayout = {
  isLandscape: boolean;
  direction: "row" | "column";
  imageWidth: number;
  imageHeight: number;
  chatWidth: number;
};

/** Compute clean livestream stage geometry from the available stage width & height. */
export function computeLiveStageLayout(width: number, height: number): LiveStageLayout {
  const w = Math.max(1, Math.round(width));
  const h = Math.max(1, Math.round(height));
  const isLandscape = w > h;
  if (isLandscape) {
    // Landscape: galaxy takes the dominant left stage (~64-68%), live chat panel sits on the right.
    const rawChat = Math.round(w * 0.34);
    const maxChat = Math.min(360, Math.round(w * 0.42));
    const minChat = Math.min(240, Math.round(w * 0.38));
    const chatWidth = Math.max(minChat, Math.min(maxChat, rawChat));
    const imageWidth = Math.max(120, w - chatWidth);
    return { isLandscape: true, direction: "row", imageWidth, imageHeight: h, chatWidth };
  }
  // Portrait: crisp stacked target image on top, live chat panel directly underneath.
  const preferred = Math.round(w * 0.72);
  const maxImageH = Math.round(h * 0.48);
  const minImageH = Math.min(200, Math.round(h * 0.42));
  const imageHeight = Math.max(minImageH, Math.min(maxImageH, preferred));
  return { isLandscape: false, direction: "column", imageWidth: w, imageHeight, chatWidth: w };
}

/** Convert screen page coordinates into coordinates centered on an image box whose top-left is (boxX, boxY). */
export function pinchCenterInBox(
  pageX: number,
  pageY: number,
  boxX: number,
  boxY: number,
  boxW: number,
  boxH: number,
): { cx: number; cy: number } {
  return {
    cx: pageX - (boxX + boxW / 2),
    cy: pageY - (boxY + boxH / 2),
  };
}

/** Compact one-line status strip for the livestream header. */
export function formatLiveMeta(opts: {
  status?: string | null;
  accepted?: number | null;
  totalExposureSec?: number | null;
  memberCount?: number | null;
}): string {
  const parts: string[] = [];
  if (opts.status === "live") parts.push("LIVE");
  const subs = opts.accepted ?? 0;
  parts.push(`${subs} ${subs === 1 ? "sub" : "subs"}`);
  const sec = opts.totalExposureSec ?? 0;
  if (sec > 0) {
    const mins = Math.round(sec / 60);
    parts.push(mins >= 60 ? `${(sec / 3600).toFixed(2)} h` : `${mins}m`);
  }
  if (opts.memberCount && opts.memberCount > 0) {
    parts.push(`${opts.memberCount} ${opts.memberCount === 1 ? "viewer" : "viewers"}`);
  }
  return parts.join(" · ");
}
