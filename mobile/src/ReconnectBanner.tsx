// QA 263bb4b P3: while the app waits on a party server that does not answer, say so instead of sitting silently.
// v5 (GDL A2): never position:absolute (it collided with < Back). Three in-flow forms:
//  - the party Live View shows it inside the title pill meta line (useReconnecting + RECONNECTING_TEXT);
//  - screens with a native header get <ReconnectChip/> as headerRight (right side, can never touch Back);
//  - header-less screens render <ReconnectBanner/> in flow at the top of their content.
import { usePathname } from "expo-router";
import { useSyncExternalStore } from "react";
import { Text, View } from "react-native";
import { onServerStatus, serverStatus } from "./serverConfig";
import { colors, font } from "./theme";
import { Icon } from "./v5/ui";
import { themedSheet } from "./themedStyles";

export const RECONNECTING_TEXT = "Reconnecting to the party server…";
/** Docked Live View top-bar pill: short so it never clips, even on a 375 pt iPhone SE (full text stays the a11y label). */
export const RECONNECTING_SHORT = "Reconnecting…";

export function useReconnecting(): boolean {
  return useSyncExternalStore(onServerStatus, serverStatus, serverStatus).reconnecting;
}

/** Compact header chip (headerRight). */
export function ReconnectChip() {
  const reconnecting = useReconnecting();
  if (!reconnecting) return null;
  return (
    <View style={styles.chip} accessibilityRole="alert" accessibilityLabel={RECONNECTING_TEXT} testID="server-reconnecting">
      <Icon name="retry" size={12} color={colors.warn} />
      <Text style={styles.chipText}>Reconnecting…</Text>
    </View>
  );
}

/** In-flow banner for header-less screens. Null on the party Live View (it shows the inline version). */
export function ReconnectBanner() {
  const reconnecting = useReconnecting();
  const path = usePathname();
  if (!reconnecting || /^\/party\/\d+/.test(path)) return null;
  return (
    <View style={styles.banner} accessibilityRole="alert" accessibilityLabel={RECONNECTING_TEXT} testID="server-reconnecting">
      <Icon name="retry" size={14} color={colors.warn} />
      <Text style={styles.text}>{RECONNECTING_TEXT}</Text>
    </View>
  );
}

const styles = themedSheet(() => ({
  chip: { height: 28, borderRadius: 14, borderWidth: 1, borderColor: colors.warn, backgroundColor: colors.warnBg, paddingHorizontal: 10, flexDirection: "row", alignItems: "center", gap: 5 },
  chipText: { color: colors.warn, fontSize: 12, fontFamily: font.sb },
  banner: { flexDirection: "row", alignItems: "center", gap: 8, borderRadius: 16, borderWidth: 1, borderColor: "rgba(246,203,98,0.5)", backgroundColor: colors.warnBg, paddingHorizontal: 14, paddingVertical: 10, marginBottom: 12 },
  text: { color: colors.warn, fontSize: 13, fontFamily: font.sb, flexShrink: 1 },
}));
