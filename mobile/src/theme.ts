// Star Party STARLINKED palette (sampled from the design PDF p-08, Dec 7 2026): navy surfaces, violet primary. Dark only; red exists only in night mode (html.night).
// Legacy keys (card, muted, amber, amberInk, teal, rose) stay as aliases so every screen re-skins at once.
export const colors = {
  bg: "#080C16", bg2: "#121A2A", surf: "#101827", surf2: "#121A2A", surf3: "#302752",
  line: "#1E2A3D", line2: "#2A3A52",
  ink: "#F4F6FB", ink2: "#A3B2C8", ink3: "#7F8EA6",
  pri: "#644DC4", pri2: "#A997FF", priInk: "#FFFFFF",
  acc: "#3D8273", accBg: "#203946",
  err: "#FF8A7A", errBg: "rgba(255,92,92,0.10)", errLine: "rgba(255,138,122,0.55)",
  warn: "#F6CB62", warnBg: "rgba(246,203,98,0.10)",
  live: "#FF5D6C", track: "#1E2A3D",
  glass: "rgba(16,24,39,0.78)",   // RN-native glass (no blur): chips, pills, HUD
  glass2: "rgba(18,26,42,0.82)",  // cards on art
  hair: "rgba(255,255,255,0.08)", // 1 px hairline on glass
  hud: "rgba(8,12,22,0.62)",       // on-image HUD pills
  composer: "rgba(8,12,22,0.86)",
  sheet: "#121A2A", backdrop: "rgba(0,0,0,0.55)",
  field: "rgba(8,16,26,0.62)", fieldLine: "rgba(255,255,255,0.11)",
  // legacy aliases (keep until every file is migrated)
  card: "#101827", muted: "#A3B2C8", amber: "#644DC4", amberInk: "#FFFFFF", teal: "#3D8273", rose: "#FF8A7A",
};
// QA L1: inside the Windows desktop Starboard shell (the page carries <meta name="starparty-desktop">), the
// primary accent is the Starboard cyan from design/starboard/approved.png, not the STARLINKED violet.
// The iPhone app and the plain web page keep the violet palette.
export const STARBOARD_CYAN = "#21DCE8";
export function isDesktopStarboard(doc: { querySelector?: (s: string) => unknown } | undefined =
  typeof document !== "undefined" ? (document as any) : undefined): boolean {
  try { return !!doc?.querySelector?.('meta[name="starparty-desktop"]'); } catch { return false; }
}
if (isDesktopStarboard()) {
  Object.assign(colors, { pri: STARBOARD_CYAN, pri2: "#8BEFF5", priInk: "#080F1C", surf3: "#123A44", amber: STARBOARD_CYAN, amberInk: "#080F1C" });
}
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
