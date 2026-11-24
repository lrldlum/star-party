// Fullscreen Live view gestures (pure, unit-tested): pinch 1x-8x, double-tap fit <-> 2x, pan clamped to the
// image, swipe down to close at 1x. View state lives outside the image, so refreshes keep the zoom.
export const MIN_ZOOM = 1;
export const MAX_ZOOM = 8;
export type View2D = { scale: number; x: number; y: number }; // translation in screen px of the image centre

export const DOUBLE_TAP_ZOOM = 2.5;
export const RUBBER = 0.35;

export function clampScale(s: number) {
  "worklet";
  return Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, s));
}

/** Rubber-band past the bounds: displayed = bound ± over × 0.35 (springs back on release). */
export function rubber(v: number, min: number, max: number, k = RUBBER) {
  "worklet";
  if (v < min) return min - (min - v) * k;
  if (v > max) return max + (v - max) * k;
  return v;
}

/** Max pan (|x|, |y|) that keeps a zoomed image of base size imgW×imgH covering the viewport. */
export function panBounds(scale: number, viewW: number, viewH: number, imgW: number, imgH: number) {
  "worklet";
  return { x: Math.max(0, (imgW * scale - viewW) / 2), y: Math.max(0, (imgH * scale - viewH) / 2) };
}

/** Keep the zoomed image covering the viewport (no empty edges beyond what fit already shows). */
export function clampPan(v: View2D, viewW: number, viewH: number, imgW: number, imgH: number): View2D {
  "worklet";
  const maxX = Math.max(0, (imgW * v.scale - viewW) / 2);
  const maxY = Math.max(0, (imgH * v.scale - viewH) / 2);
  return { scale: v.scale, x: Math.min(maxX, Math.max(-maxX, v.x)) || 0, y: Math.min(maxY, Math.max(-maxY, v.y)) || 0 };
}

/** Pinch: new scale from the finger distance ratio, zooming about the pinch centre (cx, cy from view centre). */
export function pinch(start: View2D, startDist: number, dist: number, cx: number, cy: number): View2D {
  const scale = clampScale(start.scale * (dist / Math.max(1, startDist)));
  const k = scale / start.scale;
  return { scale, x: cx - (cx - start.x) * k, y: cy - (cy - start.y) * k };
}

/** Double tap: fit -> 2.5x about the tap point (tx, ty from the view centre); anything zoomed -> fit. */
export function doubleTap(v: View2D, tx: number, ty: number): View2D {
  "worklet";
  if (v.scale > 1.01) return { scale: 1, x: 0, y: 0 };
  return { scale: DOUBLE_TAP_ZOOM, x: -tx * (DOUBLE_TAP_ZOOM - 1) || 0, y: -ty * (DOUBLE_TAP_ZOOM - 1) || 0 };
}

/** Mouse-wheel / trackpad zoom on web: zoom about the cursor (cx, cy from the view centre). */
export function wheelZoom(v: View2D, deltaY: number, cx: number, cy: number): View2D {
  const scale = clampScale(v.scale * Math.exp(-deltaY * 0.0015));
  const k = scale / v.scale;
  if (scale <= 1.001) return { scale: 1, x: 0, y: 0 };
  return { scale, x: cx - (cx - v.x) * k, y: cy - (cy - v.y) * k };
}

/** Swipe down closes only at fit, after a mostly vertical drag of 120 px (or a fast flick). */
export function shouldClose(v: View2D, dx: number, dy: number, vy: number): boolean {
  return v.scale <= 1.01 && dy > 0 && Math.abs(dy) > Math.abs(dx) * 1.5 && (dy > 120 || vy > 1.2);
}

export const zoomLabel = (s: number) => `${(Math.round(s * 10) / 10).toFixed(1)}×`;

/** Size of an image of aspect a (w/h) covering the view (the Live View base fit: fills the stage). */
export function coverSize(viewW: number, viewH: number, aspect: number) {
  return viewW / viewH > aspect ? { w: viewW, h: viewW / aspect } : { w: viewH * aspect, h: viewH };
}

/** Mini-map viewport rect (fractions of the image, 0..1) for a cover-fitted image zoomed by v. */
export function viewportRect(v: View2D, viewW: number, viewH: number, imgW: number, imgH: number) {
  "worklet";
  const w = Math.min(1, viewW / (imgW * v.scale));
  const h = Math.min(1, viewH / (imgH * v.scale));
  const cx = 0.5 - v.x / (imgW * v.scale);
  const cy = 0.5 - v.y / (imgH * v.scale);
  return { left: Math.max(0, Math.min(1 - w, cx - w / 2)), top: Math.max(0, Math.min(1 - h, cy - h / 2)), width: w, height: h };
}

/** Size of an image of aspect a (w/h) fitted into the view. */
export function fitSize(viewW: number, viewH: number, aspect: number) {
  return viewW / viewH > aspect ? { w: viewH * aspect, h: viewH } : { w: viewW, h: viewW / aspect };
}

/** Show the full-resolution image once zoomed past what the preview has pixels for. */
/** QA e8cd59c P2-D: fetch the 18 MB full-resolution image only when the preview is magnified ~3x on the screen's real
 * (DPR-aware) pixels; below that the 1200 px preview still looks sharp. */
export const FULL_RES_FROM = 3;
export const wantsFullRes = (scale: number, fitW: number, previewPx: number, pixelRatio: number, from = FULL_RES_FROM) =>
  scale * fitW * pixelRatio > previewPx * from;

/** QA P3(a): load the ~17 MB full.jpg only while the image is actually zoomed (scale > 1.5) AND magnified past the
 * preview's pixels. Evaluated live (never latched): back at 1x, a new master never triggers another full download. */
export const FULL_RES_MIN_SCALE = 1.5;
export const shouldLoadFull = (scale: number, fitW: number, previewPx: number, pixelRatio: number) =>
  scale > FULL_RES_MIN_SCALE && wantsFullRes(scale, fitW, previewPx, pixelRatio);

/** Show the full-resolution layer only when its master holds at least the subs the Live view shows; an older master
 * (the full restack runs minutes after the lights) would hide newer subs: fall back to the preview. */
export const fullIsCurrent = (fullSubs: number | null | undefined, previewSubs: number | null | undefined) =>
  typeof fullSubs === "number" && (typeof previewSubs !== "number" || fullSubs >= previewSubs);

/** Screen pixels per sensor pixel at this zoom (>= 1 means 1:1 or closer). */
export const sensorRatio = (scale: number, fitW: number, sensorW: number, pixelRatio: number) =>
  (scale * fitW * pixelRatio) / Math.max(1, sensorW);
