// Landscape phone sidebar: compact Apple Music rail that bleeds to the physical left edge.
// Safe-area insets must never become an outer blank gutter.

export const PHONE_SIDEBAR_CONTENT = 140;
export const PHONE_SIDEBAR_ROW = 28;
export const PHONE_SIDEBAR_PAD = 18;
export const PHONE_CONTENT_PAD = 12;
export const SCREENSHOT_INSETS_KEY = "sp-screenshot-insets";

export type PhoneInsets = { top: number; right: number; bottom: number; left: number };

export function phoneSidebarWidth(_leftInset = 0): number {
  return PHONE_SIDEBAR_CONTENT;
}

export function phoneSidebarPadLeft(_leftInset = 0): number {
  return PHONE_SIDEBAR_PAD;
}

export function phoneSidebarContentWidth(sidebarWidth: number, _leftInset = 0): number {
  return sidebarWidth;
}

/** Modest inner pad for HUD controls. Never the full Dynamic Island inset. */
export function phoneHudPad(inset: number): number {
  return Math.max(12, Math.min(Math.max(0, inset || 0) * 0.45, 24));
}

/** Web screenshot harness only. Real iOS/Android insets come from SafeAreaProvider. */
export function readScreenshotInsets(): PhoneInsets | null {
  try {
    const raw = (globalThis as { localStorage?: { getItem(key: string): string | null } }).localStorage?.getItem(SCREENSHOT_INSETS_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<PhoneInsets>;
    return {
      top: Math.max(0, Number(parsed.top) || 0),
      right: Math.max(0, Number(parsed.right) || 0),
      bottom: Math.max(0, Number(parsed.bottom) || 0),
      left: Math.max(0, Number(parsed.left) || 0),
    };
  } catch {
    return null;
  }
}

export function mergePhoneInsets(live: PhoneInsets, shot: PhoneInsets | null): PhoneInsets {
  if (!shot) return live;
  return {
    top: Math.max(live.top, shot.top),
    right: Math.max(live.right, shot.right),
    bottom: Math.max(live.bottom, shot.bottom),
    left: Math.max(live.left, shot.left),
  };
}
