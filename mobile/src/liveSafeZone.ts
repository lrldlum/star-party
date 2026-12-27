/** Live-stage safe zone: keep pins and toast chips below the HUD and left of the inspector. */

export type LiveSafeZone = { top: number; right: number };

function rectOf(selector: string): DOMRect | null {
  if (typeof document === "undefined") return null;
  const node = document.querySelector(selector);
  if (!node) return null;
  const rect = node.getBoundingClientRect();
  if (rect.width < 2 || rect.height < 2) return null;
  return rect;
}

export function measureLiveSafeZone(stage?: { getBoundingClientRect?: () => DOMRect } | null): LiveSafeZone {
  const stageRect = stage && typeof stage.getBoundingClientRect === "function"
    ? stage.getBoundingClientRect()
    : { top: 0, right: typeof window !== "undefined" ? window.innerWidth : 0, bottom: 0, left: 0, width: 0, height: 0 };
  const hud = rectOf(".sb-concept.og-live .hud") || rectOf("[data-testid=theater-hud-top]");
  const banner = rectOf(".sb-concept.og-live .sb-empty-float") || rectOf(".sb-contribute-warning");
  const insp = rectOf(".sb-concept.og-live .insp");
  let top = 58;
  if (hud) top = Math.max(top, Math.round(hud.bottom - stageRect.top + 8));
  if (banner && banner.top < stageRect.top + 220) {
    top = Math.max(top, Math.round(banner.bottom - stageRect.top + 8));
  }
  let right = 12;
  const stageWidth = Math.max(1, stageRect.right - stageRect.left);
  if (insp && insp.left > stageRect.left + stageWidth * 0.45 && insp.height > 80 && insp.width < stageWidth * 0.6) {
    right = Math.max(12, Math.round(stageRect.right - insp.left + 10));
  }
  return { top, right };
}
