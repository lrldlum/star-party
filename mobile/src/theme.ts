// Star Party v5 (from design/redesign_v5/src/style.css :root). Dark only, no red mode.
// Legacy keys (card, muted, amber, amberInk, teal, rose) stay as aliases so every screen re-skins at once.
export const colors = {
  bg: "#04080E", bg2: "#0A1420", surf: "#0D1823", surf2: "#132233", surf3: "#1A2C40",
  line: "#1E3043", line2: "#2A4058",
  ink: "#EEF3F8", ink2: "#A3B4C5", ink3: "#7F93A7",
  pri: "#F2A65E", pri2: "#FFC184", priInk: "#1A1007",
  acc: "#62D6BE", accBg: "rgba(98,214,190,0.12)",
  err: "#FF7A7A", errBg: "rgba(255,92,92,0.10)", errLine: "rgba(255,122,122,0.55)",
  warn: "#F6CB62", warnBg: "rgba(246,203,98,0.10)",
  live: "#FF5D6C", track: "#1B2B3C",
  glass: "rgba(13,24,35,0.78)",   // RN-native glass (no blur): chips, pills, HUD
  glass2: "rgba(19,34,51,0.82)",  // cards on art
  hair: "rgba(255,255,255,0.08)", // 1 px hairline on glass
  hud: "rgba(4,8,14,0.62)",       // on-image HUD pills
  composer: "rgba(4,8,14,0.86)",
  sheet: "#0B1520", backdrop: "rgba(0,0,0,0.55)",
  field: "rgba(8,16,26,0.62)", fieldLine: "rgba(255,255,255,0.11)",
  // legacy aliases (keep until every file is migrated)
  card: "#0D1823", muted: "#A3B4C5", amber: "#F2A65E", amberInk: "#1A1007", teal: "#62D6BE", rose: "#FF7A7A",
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
