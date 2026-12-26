// Starboard tokens for the iPhone 1.0.3.4 wave-2 screens.
// Desktop Starboard CSS keeps the same values; this file is phone-only.
// Light Mode mutates these values; the dark snapshot is restored when appearance is dark.

import { LIGHT_PHONE } from "./lightTokens";

export const phone = {
  canvas: "#07111B",
  surface: "#102330",
  raised: "#1A3440",
  teal: "#22D3D8",
  amber: "#FFB66E",
  live: "#EF4444",
  ink: "#F2F6FC",
  muted: "#C5D0DE",
  body: "#D5DEEA",
  line: "rgba(34, 211, 216, 0.35)",
  ready: "#3DD68C",
  grouped: "#07111B",
  liveCanvas: "#03060a",
  amberFill: "#FFB66E",
  amberInk: "#07111B",
  liveDot: "#EF4444",
  hair: "rgba(34, 211, 216, 0.35)",
  frost: "#07111B",
  tabHair: "#22D3D8",
  tabInactive: "#A8B7CA",
  tabActive: "#F2F6FC",
  badge: "rgba(15,18,24,.68)",
  hud: "rgba(8,12,22,0.62)",
  sheet: "#102330",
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
      hair: "rgba(255,0,0,0.22)", frost: "#000000", tabHair: "#5A0000", tabInactive: "#C40000", tabActive: "#FF0000",
      badge: "rgba(20,0,0,.90)", hud: "rgba(0,0,0,0.72)", sheet: "#120000", selected: "rgba(255,0,0,0.12)",
    });
  }
}

/** Extra scroll padding so the last control sits above PhoneTabBar. */
export const PHONE_TAB_PAD = 96;

export const phoneType = {
  heading: { fontSize: 24, lineHeight: 30 },
  section: { fontSize: 18, lineHeight: 24 },
  body: { fontSize: 16, lineHeight: 22 },
  support: { fontSize: 13, lineHeight: 18 },
} as const;
