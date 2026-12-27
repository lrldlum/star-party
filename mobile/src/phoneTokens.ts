// CDS Sections 5–7 Apple Music observatory tokens for iPhone / Android.
// Desktop Starboard CSS keeps its own Wave 2 teal palette; this file is phone-only.
// Light Mode mutates these values; the dark snapshot is restored when appearance is dark.

import { LIGHT_PHONE } from "./lightTokens";

export const phone = {
  canvas: "#101216",
  liveCanvas: "#000000",
  surface: "rgba(255,255,255,0.045)",
  raised: "#1A1D24",
  teal: "#62D6BE",
  amber: "#F2A65E",
  amberInk: "#1a1208",
  live: "#FF6961",
  liveAlt: "#FF453A",
  ink: "#F5F5F7",
  muted: "rgba(255,255,255,0.52)",
  body: "#D2D2D7",
  line: "rgba(255,255,255,0.06)",
  hair: "rgba(255,255,255,0.06)",
  divider: "rgba(255,255,255,0.07)",
  frost: "rgba(20,22,28,0.82)",
  tabHair: "rgba(255,255,255,0.12)",
  badge: "rgba(10,12,16,0.62)",
  hud: "rgba(16,18,24,0.52)",
  sheet: "rgba(18,20,26,0.78)",
  scrim: "rgba(3,6,10,0.42)",
  section: "rgba(255,255,255,0.42)",
  grabber: "rgba(255,255,255,0.30)",
  ready: "#62D6BE",
  glow: "rgba(98,214,190,0.08)",
  grouped: "#101216",
  amberFill: "#F2A65E",
  liveDot: "#FF453A",
  tabInactive: "#D2D2D7",
  tabActive: "#F2A65E",
  selected: "rgba(255,255,255,0.08)",
};

const PHONE_DAY = { ...phone };

export function applyPhoneAppearance(resolved: "light" | "dark" | "night"): void {
  if (resolved === "light") {
    Object.assign(phone, LIGHT_PHONE);
    return;
  }
  Object.assign(phone, PHONE_DAY);
  if (resolved === "night") {
    Object.assign(phone, {
      canvas: "#000000", surface: "#120000", raised: "#140000", teal: "#FF0000", amber: "#FF0000",
      live: "#FF0000", ink: "#FF0000", muted: "#F00000", body: "#FF0000", line: "#5A0000", ready: "#FF0000",
      grouped: "#000000", liveCanvas: "#000000", amberFill: "#FF0000", amberInk: "#140000", liveDot: "#FF0000",
      hair: "rgba(255,0,0,0.22)", frost: "#000000", tabHair: "#5A0000", tabInactive: "#FF4D4D", tabActive: "#FF0000",
      badge: "rgba(20,0,0,.90)", hud: "rgba(0,0,0,0.72)", sheet: "#120000", selected: "rgba(255,0,0,0.12)",
    });
  }
}

export const PHONE_INSET = 20;
export const LIVE_HUD_INSET = 16;
export const PHONE_TAB_PAD = 96;
export const HIT_IOS = 44;
export const HIT_ANDROID = 48;

export const phoneType = {
  heading: { fontSize: 28, lineHeight: 34, fontWeight: "700" as const, letterSpacing: -0.4 },
  section: { fontSize: 11, lineHeight: 14, fontWeight: "600" as const, letterSpacing: 0.6 },
  body: { fontSize: 15, lineHeight: 20 },
  support: { fontSize: 13, lineHeight: 18 },
} as const;

export const tabular = { fontVariant: ["tabular-nums"] as ("tabular-nums")[] };

export function hitSlopFor(visual: number, platform: string): number {
  const min = platform === "android" ? HIT_ANDROID : HIT_IOS;
  return Math.max(0, Math.ceil((min - visual) / 2));
}
