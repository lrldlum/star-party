/** Walk-up spectator QR helpers. Generation stays on-device; no QR image APIs. */

import { qrSvg, qrSvgIsOffline } from "./qrSvg";
import { spectatorWatchUrl, type SpectatorLinkStatus } from "./spectatorLink";

export const WALKUP_QR_LABEL = "Walk-up QR";
export const WALKUP_QR_HINT = "Scan to watch live — no login needed";
export const WALKUP_QR_FULLSCREEN = "Show Fullscreen QR";
export const WALKUP_QR_COPY = "Copy link";
export const WALKUP_QR_ROTATE = "Rotate spectator link";

export function walkupWatchUrl(server: string, status: SpectatorLinkStatus | null | undefined): string {
  if (status?.url) return status.url;
  if (status?.token) return spectatorWatchUrl(server, status.token);
  return "";
}

export function walkupQrSvg(url: string, night = false): string {
  if (!url) return "";
  return qrSvg(url, night ? { dark: "#5a0000", light: "#fff5f5" } : undefined);
}

export function walkupQrIsOffline(svg: string): boolean {
  return qrSvgIsOffline(svg);
}

export function walkupQrPathLooksLocal(svg: string): boolean {
  return svg.includes("<svg") && svg.includes("<rect") && !svg.includes("qrserver") && !svg.includes("chart.googleapis");
}
