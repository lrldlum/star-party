// Starboard tokens for the iPhone 1.0.3.4 wave-2 screens.
// Desktop Starboard CSS keeps the same values; this file is phone-only.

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
} as const;

/** Extra scroll padding so the last control sits above PhoneTabBar. */
export const PHONE_TAB_PAD = 96;

export const phoneType = {
  heading: { fontSize: 24, lineHeight: 30 },
  section: { fontSize: 18, lineHeight: 24 },
  body: { fontSize: 16, lineHeight: 22 },
  support: { fontSize: 13, lineHeight: 18 },
} as const;
