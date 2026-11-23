// QA 263bb4b P3: while the app waits on a party server that does not answer (launch check, uploads, any API call),
// say so instead of sitting silently on "connecting". Clears the moment the server (or the one it moved to) answers.
import { useSyncExternalStore } from "react";
import { StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { onServerStatus, serverStatus } from "./serverConfig";
import { colors } from "./theme";

export const RECONNECTING_TEXT = "Reconnecting to the party server…";

export function ReconnectBanner() {
  const st = useSyncExternalStore(onServerStatus, serverStatus, serverStatus);
  const insets = useSafeAreaInsets();
  if (!st.reconnecting) return null;
  return (
    <View pointerEvents="none" style={[styles.wrap, { top: insets.top + 6 }]}>
      <View style={styles.pill} accessibilityRole="alert" accessibilityLabel={RECONNECTING_TEXT} testID="server-reconnecting">
        <Text style={styles.text}>{RECONNECTING_TEXT}</Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { position: "absolute", left: 0, right: 0, alignItems: "center" },
  pill: { backgroundColor: "#0b1621", borderColor: colors.amber, borderWidth: 1, borderRadius: 14, paddingHorizontal: 12, paddingVertical: 6 },
  text: { color: colors.ink, fontSize: 13, fontWeight: "600" },
});
