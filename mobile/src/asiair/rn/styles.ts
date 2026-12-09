import { StyleSheet } from "react-native";
import { colors as theme, font } from "../../theme";

export const colors = {
  ...theme, bg: "#080f1c", card: "#111d2b", line: "#304257", ink: "#f2f6fc", muted: "#a8b7ca",
  teal: "#21dce8", amber: "#21dce8", amberInk: "#080f1c",
};

export const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.bg, padding: 16 },
  kicker: { color: colors.teal, letterSpacing: 1.2, fontSize: 12, fontWeight: "700", marginTop: 8 },
  title: { color: colors.ink, fontSize: 30, fontFamily: font.xb, marginVertical: 6 },
  muted: { color: colors.muted, marginBottom: 12 },
  mutedSmall: { color: colors.muted, fontSize: 13 },
  okLine: { color: colors.teal, fontSize: 13 },
  // Wizard flats step: flat-dark lines (CDS). The main line never wraps at iPhone SE width (375 - 2 x 16 padding).
  fdBlock: { marginTop: -4, marginBottom: 12 },
  fdMain: { color: colors.ink, fontSize: 15, fontWeight: "600" },
  label: { color: colors.muted, marginTop: 12, marginBottom: 6 },
  input: { backgroundColor: "#0b141e", color: colors.ink, borderColor: colors.line, borderWidth: 1, borderRadius: 8, minHeight: 44, padding: 12 },
  card: { backgroundColor: colors.card, borderRadius: 12, padding: 16, borderWidth: 1, borderColor: colors.line, marginTop: 8 },
  step: { flexDirection: "row", gap: 12, paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: colors.line, alignItems: "center" },
  stepTitle: { color: colors.ink, fontSize: 16 },
  dot: { width: 28, height: 28, borderRadius: 14, backgroundColor: "#16283a", alignItems: "center", justifyContent: "center" },
  dotDone: { backgroundColor: colors.teal },
  dotText: { color: colors.teal, fontWeight: "700" },
  dotDoneText: { color: colors.bg, fontWeight: "800" },
  button: { backgroundColor: colors.amber, borderRadius: 8, padding: 16, alignItems: "center", marginTop: 16 },
  buttonText: { color: colors.amberInk, fontWeight: "700", fontSize: 16 },
  ghost: { borderColor: colors.line, borderWidth: 1, borderRadius: 8, minHeight: 44, justifyContent: "center", padding: 12, alignItems: "center", marginTop: 10 },
  ghostText: { color: colors.ink },
  note: { color: colors.teal, marginTop: 12 },
  error: { color: colors.rose, marginTop: 12 },
});
