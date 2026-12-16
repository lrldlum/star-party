/** Windows live-dashboard geometry. The image zone stays the largest region. */

export type DashboardChat = "dock" | "drawer" | "hidden";

export function dashboardLayout(width: number, chatOpen: boolean): { chat: DashboardChat; chatWidth: number; stacked: boolean } {
  const stacked = width < 1200;
  const chat: DashboardChat = !chatOpen ? "hidden" : stacked ? "drawer" : "dock";
  const chatWidth = width >= 1440 ? 320 : 280;
  return { chat, chatWidth, stacked };
}
