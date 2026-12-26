// Sub details (CDS, Nov 24 2026): a plain "Details" list under a sub. The offset row is one quiet row here, never on
// the main sub card, and never a warning or badge: "Offset removed · master flat dark · 501 ADU" /
// "Offset removed · library master bias · 499 ADU" / path (c) "Offset estimated · 502 ADU".
import { StyleSheet, Text, View } from "react-native";
import { colors, font } from "./theme";
import { subDetailRows, type SubDetail } from "./SubDetails.rows";
import { themedSheet } from "./themedStyles";
export { subDetailRows, type SubDetail };

export function SubDetails({ sub }: { sub: SubDetail }) {
  const rows = subDetailRows(sub);
  return (
    <View style={st.wrap} testID="sub-details">
      <Text style={st.kicker}>DETAILS</Text>
      {rows.map((r) => (
        <View key={r.label} style={[st.row, r.quiet && st.quietRow]} testID={r.quiet ? "sub-offset-row" : undefined}>
          <Text style={[st.label, r.quiet && st.quiet]}>{r.label}</Text>
          <Text style={[st.value, r.quiet && st.quiet]} numberOfLines={1}>{r.value}</Text>
        </View>
      ))}
    </View>
  );
}

const st = themedSheet(() => ({
  wrap: { marginTop: 14 },
  kicker: { color: colors.ink3, fontFamily: font.b, fontSize: 11.5, letterSpacing: 1.15, marginBottom: 4 },
  row: { flexDirection: "row", justifyContent: "space-between", paddingVertical: 9, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: colors.line },
  quietRow: { borderBottomWidth: 0 },
  label: { color: colors.ink2, fontFamily: font.r, fontSize: 14 },
  value: { color: colors.ink, fontFamily: font.m, fontSize: 14, flexShrink: 1, marginLeft: 12, textAlign: "right" },
  quiet: { color: colors.ink3, fontSize: 12.5 },
}));
