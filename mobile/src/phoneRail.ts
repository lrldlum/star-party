// Landscape phone sidebar: compact Apple Music rail that bleeds to the physical left edge.
// The background stays at x = 0. Inner content is padded by the left safe-area inset so icons
// and labels sit clear of the Dynamic Island / speaker in landscape-left.

export const PHONE_SIDEBAR_CONTENT = 132;
export const PHONE_SIDEBAR_ROW = 26;
export const PHONE_SIDEBAR_PAD = 10;
export const PHONE_CONTENT_PAD = 12;
export const SCREENSHOT_INSETS_KEY = "sp-screenshot-insets";

export type PhoneInsets = { top: number; right: number; bottom: number; left: number };

export function phoneSidebarWidth(leftInset = 0): number {
  return PHONE_SIDEBAR_CONTENT + Math.max(0, leftInset || 0);
}

export function phoneSidebarPadLeft(leftInset = 0): number {
  return Math.max(PHONE_SIDEBAR_PAD, leftInset || 0);
}

export function phoneSidebarContentWidth(sidebarWidth: number, leftInset = 0): number {
  return Math.max(0, sidebarWidth - Math.max(0, leftInset || 0));
}

/** Inner pad for HUD controls so they clear the Dynamic Island / speaker. */
export function phoneHudPad(inset: number): number {
  return Math.max(12, Math.max(0, inset || 0));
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
