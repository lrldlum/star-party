// Five phone destinations. Library, Fields, Profile, and Settings stay under More.
// Icon paths match the Windows top navigation in Starboard.tsx.
import { usePathname, useRouter } from "expo-router";
import { useState } from "react";
import { Platform, Pressable, Text, View } from "react-native";
import { isDesktopHostShell } from "./hosting";
import { font } from "./theme";
import { Icon } from "./v5/ui";
import type { IconName } from "./v5/icons";
import { NightModeToggle } from "./NightMode";
import { AppearanceToggle, useAppearance } from "./Appearance";
import { phone } from "./phoneTokens";
import { themedSheet } from "./themedStyles";

const ICONS = {
  home: "M3 11l9-8 9 8M5 10v10h5v-6h4v6h5V10",
  users: "M16 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2m18 0v-2a4 4 0 0 0-3-4m-2-12a4 4 0 0 1 0 8M14 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z",
  sky: "M12 3v2M12 19v2M3 12H5M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M18.4 5.6 17 7M7 17l-1.4 1.4M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z",
  scope: "m3 11 15-7 2 4-15 7zm9 2v3m0 0-4 5m4-5 4 5m2-18 2-1 3 6-2 1",
  library: "M4 4h5v16H4zm7 0h4v16h-4zm6 2 3-1 3 14-3 1z",
  fields: "M3 3h18v18H3zM3 12h18M12 3v18",
  profile: "M4 21v-2a5 5 0 0 1 5-5h6a5 5 0 0 1 5 5v2zM16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z",
  settings: "M10 3h4l.7 2.5 2.4 1.4 2.6-.7 2 3.5-1.8 1.9v2.8l1.8 1.9-2 3.5-2.6-.7-2.4 1.4-.7 2.5h-4l-.7-2.5-2.4-1.4-2.6.7-2-3.5 1.8-1.9v-2.8L2.3 9.7l2-3.5 2.6.7 2.4-1.4zM15 13a3 3 0 1 0-6 0 3 3 0 0 0 6 0Z",
  more: "M5 6h14M5 12h14M5 18h14",
} as const;

const NATIVE: Record<keyof typeof ICONS, IconName> = {
  home: "star", users: "users", sky: "sky", scope: "telescope", library: "layers", fields: "tabs", profile: "users", settings: "more", more: "more",
};

function NavIcon({ name, color }: { name: keyof typeof ICONS; color: string }) {
  if (Platform.OS !== "web") return <Icon name={NATIVE[name]} size={22} color={color} />;
  const { unstable_createElement } = require("react-native-web") as { unstable_createElement: (...args: unknown[]) => ReturnType<typeof View> };
  return unstable_createElement("svg", {
    width: 22, height: 22, viewBox: "0 0 24 24", fill: "none", stroke: color, strokeWidth: 1.65, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true,
    children: unstable_createElement("path", { d: ICONS[name] }),
  });
}

const MAIN = [
  { href: "/(tabs)/tonight", label: "Home", testID: "tab-home", icon: "home" },
  { href: "/party", label: "Parties", testID: "tab-parties", icon: "users" },
  { href: "/sky", label: "Sky", testID: "tab-sky", icon: "sky" },
  { href: "/asiair", label: "Equipment", testID: "tab-equipment", icon: "scope" },
] as const;

const MORE = [
  { href: "/library", label: "Library", icon: "library" },
  { href: "/fields", label: "Fields", icon: "fields" },
  { href: "/profile", label: "Profile", icon: "profile" },
  { href: "/settings", label: "Settings", icon: "settings" },
] as const;

export function PhoneTabBar({ force = false }: { force?: boolean } = {}) {
  const path = usePathname() || "";
  const router = useRouter();
  const [more, setMore] = useState(false);
  const { resolved } = useAppearance();
  const T = {
    canvas: resolved === "light" ? phone.frost : phone.canvas,
    teal: phone.teal,
    ink: resolved === "light" ? phone.tabInactive : phone.ink,
    muted: phone.muted,
    surface: phone.surface,
    active: resolved === "light" ? phone.tabActive : phone.ink,
  };
  if (isDesktopHostShell()) return null;
  if (path === "/" || path.startsWith("/login") || path.startsWith("/signup")) return null;
  if (!force && /^\/party\/\d+$/.test(path)) return null;
  return (
    <View style={[styles.bar, { paddingBottom: Platform.OS === "web" ? 10 : 28, backgroundColor: T.canvas, borderTopColor: resolved === "light" ? phone.tabHair : T.teal }]} testID="phone-tab-bar">
      {more ? (
        <View style={styles.more} testID="phone-more">
          {MORE.map((item) => (
            <Pressable key={item.href} style={styles.moreItem} onPress={() => { setMore(false); router.push(item.href as never); }} accessibilityRole="button">
              <NavIcon name={item.icon} color={T.muted} />
              <Text style={styles.moreText}>{item.label}</Text>
            </Pressable>
          ))}
          <View style={styles.moreItem} testID="phone-more-appearance">
            <AppearanceToggle />
          </View>
          <View style={styles.moreItem} testID="phone-more-night">
            <NightModeToggle />
          </View>
        </View>
      ) : null}
      <View style={styles.row}>
        {MAIN.map((item) => (
          <Pressable key={item.href} testID={item.testID} style={styles.item} onPress={() => { setMore(false); router.push(item.href as never); }} accessibilityRole="button">
            <NavIcon name={item.icon} color={T.ink} />
            <Text style={[styles.label, { color: T.ink }]}>{item.label}</Text>
          </Pressable>
        ))}
        <Pressable testID="tab-more" style={styles.item} onPress={() => setMore((open) => !open)} accessibilityRole="button" accessibilityLabel="More">
          <NavIcon name="more" color={T.ink} />
          <Text style={[styles.label, { color: T.ink }]}>More</Text>
        </Pressable>
      </View>
    </View>
  );
}

const styles = themedSheet(() => ({
  bar: { backgroundColor: phone.canvas, borderTopWidth: 1, borderTopColor: phone.teal },
  row: { flexDirection: "row" },
  item: { flex: 1, minHeight: 48, alignItems: "center", justifyContent: "center" },
  label: { color: phone.ink, fontFamily: font.sb, fontSize: 13 },

  more: { backgroundColor: phone.surface, borderTopWidth: 1, borderTopColor: phone.teal },
  moreItem: { minHeight: 44, flexDirection: "row", alignItems: "center", gap: 10, paddingHorizontal: 16 },
  moreText: { color: phone.muted, fontFamily: font.m, fontSize: 16 },
}));
