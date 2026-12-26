import { Text, View } from "react-native";
import {
  MOBILE_2P_BATTERY_NOTE,
  MOBILE_2P_KEEP_AWAKE_NOTE,
  MOBILE_2P_NOTE,
  MOBILE_HOST_LABEL,
  PC_HOST_NOTE,
} from "./hosting";
import { phone, phoneType } from "./phoneTokens";
import { font } from "./theme";
import { themedSheet } from "./themedStyles";

export function MobileHostGuide({ compact = false, testID = "mobile-host-guide" }: { compact?: boolean; testID?: string }) {
  return (
    <View style={styles.card} testID={testID} accessibilityRole="summary">
      <Text style={styles.title}>{MOBILE_HOST_LABEL}</Text>
      <Text style={styles.body}>{MOBILE_2P_NOTE}</Text>
      <Text style={styles.body}>{PC_HOST_NOTE}</Text>
      {compact ? null : (
        <>
          <Text style={styles.body}>{MOBILE_2P_BATTERY_NOTE}</Text>
          <Text style={styles.body}>{MOBILE_2P_KEEP_AWAKE_NOTE}</Text>
        </>
      )}
    </View>
  );
}

const styles = themedSheet(() => ({
  card: { gap: 6, padding: 12, borderRadius: 14, borderWidth: 1, borderColor: phone.line, backgroundColor: phone.surface },
  title: { color: phone.ink, fontFamily: font.b, fontSize: 16 },
  body: { color: phone.body, ...phoneType.body, fontFamily: font.r },
}));
