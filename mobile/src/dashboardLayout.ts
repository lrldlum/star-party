/** Windows live-dashboard geometry. The image zone stays the largest region. */

export type DashboardChat = "dock" | "drawer" | "hidden";

export function dashboardLayout(width: number, chatOpen: boolean): { chat: DashboardChat; chatWidth: number; stacked: boolean } {
  const stacked = width < 800;
  const chat: DashboardChat = !chatOpen ? "hidden" : stacked ? "drawer" : "dock";
  const chatWidth = width >= 1440 ? 320 : 280;
  return { chat, chatWidth, stacked };
}

/** Chat starts open only on wide layouts, where it docks beside the image instead of covering it. */
export function chatDefaultOpen(width: number): boolean {
  return width >= 800;
}

/**
 * Chat state after the viewport width changes. Entering the narrow layout (width < 800) closes chat so the
 * overlay drawer never covers the contribute warning by default; the user can still open it there.
 * Returning to a wide layout restores chat only if narrowing auto-closed it and the user did not
 * change chat while narrow. `autoClosed` carries that memory between calls.
 */
export function chatAfterResize(
  prevWidth: number,
  nextWidth: number,
  chatOpen: boolean,
  autoClosed: boolean,
): { chatOpen: boolean; autoClosed: boolean } {
  const wasNarrow = prevWidth < 800;
  const nowNarrow = nextWidth < 800;
  if (!wasNarrow && nowNarrow) return { chatOpen: false, autoClosed: chatOpen };
  if (wasNarrow && !nowNarrow && autoClosed) return { chatOpen: true, autoClosed: false };
  return { chatOpen, autoClosed: wasNarrow && !nowNarrow ? false : autoClosed };
}
