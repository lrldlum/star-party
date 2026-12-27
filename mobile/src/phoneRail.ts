// Landscape phone sidebar: Apple Music content width plus the left safe-area inset.
// The inset widens the rail; it must never be subtracted from the button column.

export const PHONE_SIDEBAR_CONTENT = 130;
export const PHONE_SIDEBAR_ROW = 28;
export const SCREENSHOT_INSETS_KEY = "sp-screenshot-insets";

export type PhoneInsets = { top: number; right: number; bottom: number; left: number };

export function phoneSidebarWidth(leftInset: number): number {
  return PHONE_SIDEBAR_CONTENT + Math.max(0, leftInset || 0);
}

export function phoneSidebarContentWidth(sidebarWidth: number, leftInset: number): number {
  return sidebarWidth - Math.max(0, leftInset || 0);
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
