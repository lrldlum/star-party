import { usePathname, useRouter } from "expo-router";
import { Pressable, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { phone } from "./phoneTokens";
import { font } from "./theme";
import { themedSheet } from "./themedStyles";
import { lockLandscape, lockPortrait } from "./landscapeLock";
import { Icon } from "./v5/ui";
import type { IconName } from "./v5/icons";

const TABS: Array<{ href: string; label: string; testID: string; icon: IconName }> = [
  { href: "/connect", label: "Connect", testID: "connect-tab-connect", icon: "telescope" },
  { href: "/party", label: "Parties", testID: "connect-tab-parties", icon: "users" },
  { href: "/community", label: "Community", testID: "connect-tab-community", icon: "star" },
  { href: "/asiair", label: "Gear", testID: "connect-tab-gear", icon: "camera" },
  { href: "/me", label: "Me", testID: "connect-tab-me", icon: "users" },
];

export function isConnectShellPath(path: string): boolean {
  return path === "/connect" || path === "/me" || path === "/community" || path.startsWith("/community/");
}

export function ConnectTabBar() {
  const path = usePathname() || "";
  const router = useRouter();
  const ins = useSafeAreaInsets();
  if (!isConnectShellPath(path)) return null;
  return (
    <View style={[styles.bar, { paddingBottom: Math.max(8, ins.bottom) }]} testID="connect-tab-bar">
      {TABS.map((tab) => {
        const on = path === tab.href || (tab.href === "/community" && path.startsWith("/community"));
        return (
          <Pressable
            key={tab.href}
            testID={tab.testID}
            accessibilityRole="button"
            accessibilityLabel={tab.label}
            accessibilityState={{ selected: on }}
            style={styles.item}
            onPress={() => {
              if (tab.href === "/party" || tab.href === "/asiair") void lockLandscape().then(() => router.replace(tab.href as never));
              else void lockPortrait().then(() => router.replace(tab.href as never));
            }}
          >
            <Icon name={tab.icon} size={18} color={on ? phone.teal : phone.muted} />
            <Text style={[styles.label, on && styles.labelOn]}>{tab.label}</Text>
          </Pressable>
        );
      })}
    </View>
  );
}

const styles = themedSheet(() => ({
  bar: { flexDirection: "row", borderTopWidth: 1, borderTopColor: phone.line, backgroundColor: phone.surface, paddingTop: 6 },
  item: { flex: 1, minHeight: 48, alignItems: "center", justifyContent: "center", gap: 2 },
  label: { color: phone.muted, fontFamily: font.m, fontSize: 11 },
  labelOn: { color: phone.teal, fontFamily: font.b },
}));
