/** Live stack pin geometry, drop-pin mode, and spectator read-only helpers. */

export const PIN_NOTE_MAX = 140;
export const PIN_POPOVER_Z = 20;
export const PIN_MORE_Z = 30;
export const PIN_CONFIRM_Z = 40;

export type LivePin = {
  id: number | string;
  x: number;
  y: number;
  note: string;
  author?: string;
  color?: string | null;
  icon?: string | null;
  created_at?: string | null;
  pinned?: boolean;
  ttl_s?: number | null;
  mine?: boolean;
  can_delete?: boolean;
  user_id?: number;
};

export type ImageBox = { left: number; top: number; width: number; height: number };
export type ViewXform = { scale: number; x: number; y: number };
export type StageSize = { width: number; height: number };

export function clamp01(value: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.min(1, Math.max(0, value));
}

export function containedImageBox(stageW: number, stageH: number, aspect: number): ImageBox {
  const width = Math.max(1, stageW);
  const height = Math.max(1, stageH);
  const ratio = aspect > 0 ? aspect : 1.5;
  if (width / height > ratio) {
    const imageH = height;
    const imageW = height * ratio;
    return { left: (width - imageW) / 2, top: 0, width: imageW, height: imageH };
  }
  const imageW = width;
  const imageH = width / ratio;
  return { left: 0, top: (height - imageH) / 2, width: imageW, height: imageH };
}

/** Stage tap in CSS pixels. Web uses client coords against the stage box so RN locationX cannot miss. */
export function stageTapFromEvent(
  native: {
    clientX?: number;
    clientY?: number;
    offsetX?: number;
    offsetY?: number;
    locationX?: number;
    locationY?: number;
  } | null | undefined,
  stage?: { getBoundingClientRect?: () => { left: number; top: number } } | null,
): { x: number; y: number } {
  const event = native || {};
  if (stage && typeof stage.getBoundingClientRect === "function" && Number.isFinite(event.clientX) && Number.isFinite(event.clientY)) {
    const rect = stage.getBoundingClientRect();
    return { x: Number(event.clientX) - rect.left, y: Number(event.clientY) - rect.top };
  }
  if (Number.isFinite(event.offsetX) && Number.isFinite(event.offsetY)) {
    return { x: Number(event.offsetX), y: Number(event.offsetY) };
  }
  return { x: Number(event.locationX) || 0, y: Number(event.locationY) || 0 };
}

/** Map a tap on the stage into normalized image coordinates, undoing pan/zoom about the image centre. */
export function stagePointToNorm(
  tapX: number,
  tapY: number,
  image: ImageBox,
  view: ViewXform = { scale: 1, x: 0, y: 0 },
): { x: number; y: number } | null {
  const scale = view.scale || 1;
  const cx = image.left + image.width / 2;
  const cy = image.top + image.height / 2;
  const localX = (tapX - cx - view.x) / scale + image.width / 2;
  const localY = (tapY - cy - view.y) / scale + image.height / 2;
  if (localX < 0 || localY < 0 || localX > image.width || localY > image.height) return null;
  return { x: clamp01(localX / image.width), y: clamp01(localY / image.height) };
}

/** Place a normalized pin on the stage after pan/zoom. */
export function normToStagePoint(
  x: number,
  y: number,
  image: ImageBox,
  view: ViewXform = { scale: 1, x: 0, y: 0 },
): { left: number; top: number } {
  const scale = view.scale || 1;
  const cx = image.left + image.width / 2;
  const cy = image.top + image.height / 2;
  const localX = clamp01(x) * image.width;
  const localY = clamp01(y) * image.height;
  return {
    left: cx + (localX - image.width / 2) * scale + view.x,
    top: cy + (localY - image.height / 2) * scale + view.y,
  };
}

export function pinPercent(pin: Pick<LivePin, "x" | "y">): { left: string; top: string } {
  return { left: `${clamp01(pin.x) * 100}%`, top: `${clamp01(pin.y) * 100}%` };
}

/** Keep the note popover inside the viewport. z-index stays below More (30) and confirm dialogs (40). */
export function placePopover(
  anchorX: number,
  anchorY: number,
  popW: number,
  popH: number,
  viewW: number,
  viewH: number,
  margin = 8,
): { left: number; top: number; zIndex: number } {
  const width = Math.max(1, viewW);
  const height = Math.max(1, viewH);
  let left = anchorX + 12;
  let top = anchorY - popH - 8;
  if (left + popW > width - margin) left = anchorX - popW - 12;
  if (left < margin) left = margin;
  if (left + popW > width - margin) left = Math.max(margin, width - popW - margin);
  if (top < margin) top = anchorY + 16;
  if (top + popH > height - margin) top = Math.max(margin, height - popH - margin);
  return { left, top, zIndex: PIN_POPOVER_Z };
}

export function pinsAreReadOnly(role: string | null | undefined, spectatorPage = false): boolean {
  if (spectatorPage) return true;
  return String(role || "").toLowerCase() === "spectator";
}

export function canDropPins(role: string | null | undefined, spectatorPage = false, closed = false): boolean {
  if (closed || pinsAreReadOnly(role, spectatorPage)) return false;
  const value = String(role || "").toLowerCase();
  return value === "host" || value === "co-host" || value === "contributor" || value === "";
}

export function mergePinEvent(pins: LivePin[], event: { type?: string; pin?: LivePin; id?: number | string } | null): LivePin[] {
  if (!event) return pins;
  if (event.type === "pin" && event.pin) {
    const next = pins.filter((pin) => String(pin.id) !== String(event.pin!.id));
    next.push(event.pin);
    return next;
  }
  if (event.type === "pin_delete" && event.id != null) {
    return pins.filter((pin) => String(pin.id) !== String(event.id));
  }
  return pins;
}

export function dropPinRequested(opts: { dropMode: boolean; longPress?: boolean; shiftKey?: boolean }): boolean {
  return !!(opts.dropMode || opts.longPress || opts.shiftKey);
}

export function sanitizePinNote(raw: string): string {
  return String(raw || "")
    .replace(/<\s*(script|style)[^>]*>[\s\S]*?<\s*\/\s*\1\s*>/gi, "")
    .replace(/<[^>]*>/g, "")
    .replace(/[<>]/g, "")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, PIN_NOTE_MAX);
}

export const PIN_COLORS: Record<string, string> = {
  cyan: "#22d3d8",
  amber: "#f6cb62",
  rose: "#ff8a7a",
  violet: "#a997ff",
  lime: "#3dd68c",
};

export function pinColor(pin: Pick<LivePin, "color">, night = false): string {
  if (night) return "#ff2414";
  const raw = String(pin.color || "cyan");
  if (PIN_COLORS[raw]) return PIN_COLORS[raw];
  if (/^#[0-9a-fA-F]{6}$/.test(raw)) return raw;
  return PIN_COLORS.cyan;
}
