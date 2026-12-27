// Star Party phone palette: Apple Music observatory (obsidian canvas, amber primary, teal secondary).
// Light Mode tokens live in lightTokens.ts and apply through applyResolvedPalette. Red exists only in night mode.
// Legacy keys (card, muted, amber, amberInk, teal, rose) stay as aliases so every screen re-skins at once.
import { LIGHT_TOKENS } from "./lightTokens";

export const APPLE_MUSIC_DAY = {
  bg: "#090D14", bg2: "#0E1520", surf: "#0E1520", surf2: "#121A28", surf3: "#1A2433",
  line: "rgba(255,255,255,0.09)", line2: "rgba(255,255,255,0.14)",
  ink: "#FFFFFF", ink2: "#E5E7EB", ink3: "#C5CDD8",
  pri: "#F59E0B", pri2: "#FBBF24", priInk: "#1a1208",
  acc: "#22D3EE", accBg: "rgba(34,211,238,0.12)",
  err: "#FF6961", errBg: "rgba(255,105,97,0.10)", errLine: "rgba(255,105,97,0.55)",
  warn: "#F2A65E", warnBg: "rgba(242,166,94,0.10)",
  live: "#FF6961", track: "#242830",
  glass: "rgba(24,26,31,0.72)",
  glass2: "rgba(24,26,31,0.86)",
  hair: "rgba(255,255,255,0.09)",
  hud: "rgba(10,12,16,0.62)",
  composer: "rgba(16,18,22,0.86)",
  sheet: "#181A1F", backdrop: "rgba(0,0,0,0.55)",
  field: "rgba(24,26,31,0.72)", fieldLine: "rgba(255,255,255,0.11)",
  card: "#0E1520", muted: "#C5CDD8", amber: "#F59E0B", amberInk: "#1a1208", teal: "#22D3EE", rose: "#FF6961",
  hudPill: "#131C2B", hudPillLine: "#23324A",
} as const;

export const colors = {
  bg: "#080C16", bg2: "#121A2A", surf: "#101827", surf2: "#121A2A", surf3: "#302752",
  line: "#1E2A3D", line2: "#2A3A52",
  ink: "#F4F6FB", ink2: "#A3B2C8", ink3: "#7F8EA6",
  pri: "#644DC4", pri2: "#A997FF", priInk: "#FFFFFF",
  acc: "#3D8273", accBg: "#203946",
  err: "#FF8A7A", errBg: "rgba(255,92,92,0.10)", errLine: "rgba(255,138,122,0.55)",
  warn: "#F6CB62", warnBg: "rgba(246,203,98,0.10)",
  live: "#FF5D6C", track: "#1E2A3D",
  glass: "rgba(16,24,39,0.78)",
  glass2: "rgba(18,26,42,0.82)",
  hair: "rgba(255,255,255,0.08)",
  hud: "rgba(8,12,22,0.62)",
  composer: "rgba(8,12,22,0.86)",
  sheet: "#121A2A", backdrop: "rgba(0,0,0,0.55)",
  field: "rgba(8,16,26,0.62)", fieldLine: "rgba(255,255,255,0.11)",
  card: "#101827", muted: "#A3B2C8", amber: "#644DC4", amberInk: "#FFFFFF", teal: "#3D8273", rose: "#FF8A7A",
  hudPill: "#131C2B", hudPillLine: "#23324A",
};
// QA L1: web and the desktop Starboard shell use the Apple Music amber, not the STARLINKED violet.
export const STARBOARD_CYAN = "#F2A65E";
export function isDesktopStarboard(doc: { querySelector?: (s: string) => unknown } | undefined =
  typeof document !== "undefined" ? (document as any) : undefined): boolean {
  try { return !!doc?.querySelector?.('meta[name="starparty-desktop"]'); } catch { return false; }
}
function isWebDocument(): boolean {
  try { return typeof document !== "undefined"; } catch { return false; }
}
if (isDesktopStarboard() || isWebDocument()) {
  Object.assign(colors, {
    bg: "#101216", bg2: "#181A1F", surf: "rgba(255,255,255,0.06)", surf2: "rgba(255,255,255,0.08)",
    line: "rgba(255,255,255,0.09)", line2: "rgba(255,255,255,0.12)",
    ink: "#F5F5F7", ink2: "#A1A1A6", ink3: "#8E8E93",
    pri: STARBOARD_CYAN, pri2: "#FFC184", priInk: "#1a1208",
    acc: "#62D6BE", accBg: "rgba(98,214,190,0.12)",
    amber: STARBOARD_CYAN, amberInk: "#1a1208", teal: "#62D6BE",
    card: "rgba(255,255,255,0.06)", muted: "#A1A1A6",
    glass: "rgba(24,26,31,0.78)", glass2: "rgba(20,22,28,0.72)",
    live: "#FF453A",
    surf3: "#131C2B",
    hudPill: "#131C2B",
    hudPillLine: "#23324A",
  });
} else {
  Object.assign(colors, APPLE_MUSIC_DAY);
}
const DAY_SNAPSHOT = { ...colors };
let currentResolved: "light" | "dark" | "night" = "dark";
export let themeRevision = 0;
export function appearanceRevision(): number { return themeRevision; }
export const radii = { chip: 13, field: 14, card: 16, cardLg: 18, partyCard: 22, sheet: 22, pill: 999, btn56: 28, btn50: 25, btn34: 17, hud: 14, thumb: 12 };
export const space = { xs: 4, s: 8, m: 12, l: 16, xl: 20, xxl: 24, screen: 16, dock: 56 };
export const font = { r: "Inter-Regular", m: "Inter-Medium", sb: "Inter-SemiBold", b: "Inter-Bold", xb: "Inter-ExtraBold" };
export const type = {   // size / lineHeight / family  (Inter; RN letterSpacing in pt)
  h1:   { fontSize: 30, lineHeight: 36, fontFamily: font.xb, letterSpacing: -0.6 },
  h2:   { fontSize: 22, lineHeight: 28, fontFamily: font.b,  letterSpacing: -0.22 },
  t1:   { fontSize: 17, lineHeight: 22, fontFamily: font.sb },
  body: { fontSize: 15, lineHeight: 20, fontFamily: font.r },
  t2:   { fontSize: 14, lineHeight: 19, fontFamily: font.r },
  cap:  { fontSize: 13, lineHeight: 18, fontFamily: font.r },
  t3:   { fontSize: 12.5, lineHeight: 17, fontFamily: font.m },
  label:{ fontSize: 12, lineHeight: 16, fontFamily: font.b, letterSpacing: 1.15, textTransform: "uppercase" as const },
  btn:  { fontSize: 17, fontFamily: font.b },
};
export const glassCard = { backgroundColor: colors.glass2, borderWidth: StyleSheetHairline(), borderColor: colors.hair, borderRadius: radii.cardLg,
  shadowColor: "#000", shadowOpacity: 0.2, shadowRadius: 10, shadowOffset: { width: 0, height: 6 } };
export const glassPill = { backgroundColor: colors.glass, borderWidth: StyleSheetHairline(), borderColor: colors.hair, borderRadius: radii.pill };
/** Compact Apple-style primary pill. */
export const primaryButton = { backgroundColor: colors.pri, borderRadius: 16, height: 32, alignItems: "center" as const, justifyContent: "center" as const,
  shadowColor: colors.pri, shadowOpacity: 0.18, shadowRadius: 8, shadowOffset: { width: 0, height: 4 } };
export const primaryText = { color: colors.priInk, fontSize: 15, fontFamily: font.b };
function StyleSheetHairline(): number {
  try { return require("react-native").StyleSheet.hairlineWidth as number; } catch { return 1; }
}
function paintChrome(): void {
  glassCard.backgroundColor = colors.glass2;
  glassCard.borderColor = colors.hair;
  glassPill.backgroundColor = colors.glass;
  glassPill.borderColor = colors.hair;
  primaryButton.backgroundColor = colors.pri;
  primaryButton.shadowColor = colors.pri;
  primaryText.color = colors.priInk;
  themeRevision += 1;
}

const NIGHT_LIVE = {
  bg: "#000000", bg2: "#0A0000", surf: "#120000", surf2: "#140000", surf3: "#2A0000",
  line: "#5A0000", line2: "#7A0000",
  ink: "#FF0000", ink2: "#F00000", ink3: "#C40000",
  pri: "#FF0000", pri2: "#FF0000", priInk: "#140000",
  acc: "#E00000", accBg: "#1A0000",
  err: "#FF0000", errBg: "rgba(255,0,0,0.12)", errLine: "rgba(255,0,0,0.55)",
  warn: "#FF0000", warnBg: "rgba(255,0,0,0.10)",
  live: "#FF0000", track: "#3A0000",
  glass: "rgba(18,0,0,0.88)", glass2: "rgba(20,0,0,0.90)", hair: "rgba(255,0,0,0.22)",
  hud: "rgba(0,0,0,0.72)", composer: "rgba(8,0,0,0.92)",
  sheet: "#120000", backdrop: "rgba(0,0,0,0.72)",
  field: "rgba(10,0,0,0.78)", fieldLine: "rgba(255,0,0,0.28)",
  card: "#120000", muted: "#F00000", amber: "#FF0000", amberInk: "#140000", teal: "#E00000", rose: "#FF0000",
  hudPill: "#2A0000", hudPillLine: "#5A0000",
};

/** Swap the live palette. Off restores the Apple Music (phone) or Starboard (desktop) day tokens. */
export function applyNightPalette(night: boolean): void {
  if (night) {
    currentResolved = "night";
    Object.assign(colors, NIGHT_LIVE);
  } else {
    currentResolved = "dark";
    Object.assign(colors, DAY_SNAPSHOT);
  }
  paintChrome();
}

/** Light / Dark / Night tokens. Night always wins; Light uses Section 8 values. */
export function applyResolvedPalette(resolved: "light" | "dark" | "night"): void {
  currentResolved = resolved;
  if (resolved === "night") Object.assign(colors, NIGHT_LIVE);
  else if (resolved === "light") Object.assign(colors, LIGHT_TOKENS);
  else Object.assign(colors, isDesktopStarboard() ? DAY_SNAPSHOT : APPLE_MUSIC_DAY);
  paintChrome();
}

export function currentAppearance(): "light" | "dark" | "night" {
  return currentResolved;
}
/** MOTION tokens (ms). */
export const motion = { micro: 120, short: 200, medium: 320, long: 450, exit: 180 };
export const SPRING = { damping: 18, stiffness: 180, mass: 0.9 };
