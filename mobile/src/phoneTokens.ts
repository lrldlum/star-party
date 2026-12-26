// Starboard tokens for the iPhone 1.0.3.4 wave-2 screens.
// Desktop Starboard CSS keeps the same values; this file is phone-only.

export const phone = {
  canvas: "#101216",
  surface: "rgba(255,255,255,.06)",
  raised: "rgba(255,255,255,.10)",
  teal: "#62D6BE",
  amber: "#F2A65E",
  live: "#FF453A",
  ink: "#F5F5F7",
  muted: "#A1A1A6",
  body: "#D1D1D6",
  line: "rgba(255,255,255,.09)",
  ready: "#62D6BE",
} as const;

/** Extra scroll padding so the last control sits above PhoneTabBar. */
export const PHONE_TAB_PAD = 96;

export const phoneType = {
  heading: { fontSize: 24, lineHeight: 30 },
  section: { fontSize: 18, lineHeight: 24 },
  body: { fontSize: 16, lineHeight: 22 },
  support: { fontSize: 13, lineHeight: 18 },
} as const;
