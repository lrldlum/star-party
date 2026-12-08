// Star Party STARLINKED palette (design PDF p-08): deep navy, violet primary, teal status. No red: red is only the
// opt-in Night vision switch (web, Profile), never a clock rule.
// Legacy keys (card, muted, amber, amberInk, teal, rose) stay as aliases so every screen re-skins at once.
export const colors = {
  bg: "#080C16", bg2: "#0C1220", surf: "#101827", surf2: "#121A2A", surf3: "#18223A",
  window: "#121A2A", panel: "#101827", navSel: "#302752",
  line: "#1E2A3D", line2: "#2A3852",
  ink: "#F3F5FA", ink2: "#9AA6BF", ink3: "#76839E",
  pri: "#644DC4", pri2: "#A997FF", priInk: "#FFFFFF",
  acc: "#3D8273", accBg: "#203946",
  // Errors and warnings in light violet / amber, never red (no red outside night mode).
  err: "#C9BCFF", errBg: "rgba(169,151,255,0.12)", errLine: "rgba(169,151,255,0.55)",
  warn: "#E8C46A", warnBg: "rgba(232,196,106,0.10)",
  live: "#A997FF", track: "#1A2336",
  glass: "rgba(16,24,39,0.80)",   // RN-native glass (no blur): chips, pills, HUD
  glass2: "rgba(18,26,42,0.86)",  // cards on art
  hair: "rgba(255,255,255,0.07)", // 1 px hairline on glass
  hud: "rgba(8,12,22,0.66)",      // on-image HUD pills
  composer: "rgba(8,12,22,0.88)",
  sheet: "#0E1524", backdrop: "rgba(0,0,0,0.55)",
  field: "rgba(12,18,32,0.70)", fieldLine: "#1E2A3D",
  // legacy aliases (keep until every file is migrated)
  card: "#101827", muted: "#9AA6BF", amber: "#644DC4", amberInk: "#FFFFFF", teal: "#3D8273", rose: "#C9BCFF",
};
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
  label:{ fontSize: 11.5, lineHeight: 14, fontFamily: font.b, letterSpacing: 1.15, textTransform: "uppercase" as const },
  btn:  { fontSize: 17, fontFamily: font.b },
};
export const glassCard = { backgroundColor: colors.glass2, borderWidth: 1, borderColor: colors.hair, borderRadius: radii.cardLg,
  shadowColor: "#000", shadowOpacity: 0.45, shadowRadius: 15, shadowOffset: { width: 0, height: 10 } };
export const glassPill = { backgroundColor: colors.glass, borderWidth: 1, borderColor: colors.hair, borderRadius: radii.pill };
/** Solid v5 primary (the v5 pri2 -> pri gradient, flattened: no gradient lib). */
export const primaryButton = { backgroundColor: colors.pri, borderRadius: radii.btn56, height: 56, alignItems: "center" as const, justifyContent: "center" as const,
  shadowColor: colors.pri, shadowOpacity: 0.35, shadowRadius: 12, shadowOffset: { width: 0, height: 8 } };
export const primaryText = { color: colors.priInk, fontSize: 17, fontFamily: font.b };
/** MOTION tokens (ms). */
export const motion = { micro: 120, short: 200, medium: 320, long: 450, exit: 180 };
export const SPRING = { damping: 18, stiffness: 180, mass: 0.9 };
