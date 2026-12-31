// Seven phone destinations: Home, Parties, Live, Sky, Library, Calibration, Gear.
import { usePathname, useRouter } from "expo-router";
import { useState } from "react";
import { Platform, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { api } from "./api";
import { isDesktopHostShell } from "./hosting";
import { Frost } from "./appleMusic";
import { phone } from "./phoneTokens";
import { listMyParties } from "./parties";
import { font } from "./theme";
import { chromeColors } from "./appearancePref";
import { Icon } from "./v5/ui";
import type { IconName } from "./v5/icons";
import { useAppearance } from "./Appearance";
import { themedSheet } from "./themedStyles";
import { PHONE_SIDEBAR_CONTENT, PHONE_SIDEBAR_ROW, mergePhoneInsets, phoneSidebarPadLeft, phoneSidebarWidth, readScreenshotInsets } from "./phoneRail";

const ICONS = {
  home: "M3 11l9-8 9 8M5 10v10h5v-6h4v6h5V10",
  users: "M16 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2m18 0v-2a4 4 0 0 0-3-4m-2-12a4 4 0 0 1 0 8M14 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z",
  live: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z",
  sky: "M12 3v2M12 19v2M3 12H5M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M18.4 5.6 17 7M7 17l-1.4 1.4M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z",
  scope: "m3 11 15-7 2 4-15 7zm9 2v3m0 0-4 5m4-5 4 5m2-18 2-1 3 6-2 1",
  library: "M4 4h5v16H4zm7 0h4v16h-4zm6 2 3-1 3 14-3 1z",
  calibration: "M4 7h16v12H4zM8 7V5h8v2M9 13h6",
  fields: "M3 3h18v18H3zM3 12h18M12 3v18",
  profile: "M4 21v-2a5 5 0 0 1 5-5h6a5 5 0 0 1 5 5v2zM16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z",
  settings: "M10 3h4l.7 2.5 2.4 1.4 2.6-.7 2 3.5-1.8 1.9v2.8l1.8 1.9-2 3.5-2.6-.7-2.4 1.4-.7 2.5h-4l-.7-2.5-2.4-1.4-2.6.7-2-3.5 1.8-1.9v-2.8L2.3 9.7l2-3.5 2.6.7 2.4-1.4zM15 13a3 3 0 1 0-6 0 3 3 0 0 0 6 0Z",
} as const;

const NATIVE: Record<keyof typeof ICONS, IconName> = {
  home: "star", users: "users", live: "eye", sky: "sky", scope: "telescope", library: "layers", calibration: "drop", fields: "tabs", profile: "users", settings: "more",
};

function NavIcon({ name, color }: { name: keyof typeof ICONS; color: string }) {
  const size = 15;
  if (Platform.OS !== "web") return <Icon name={NATIVE[name]} size={size} color={color} />;
  const { unstable_createElement } = require("react-native-web") as { unstable_createElement: (...args: unknown[]) => ReturnType<typeof View> };
  return unstable_createElement("svg", {
    width: size, height: size, viewBox: "0 0 24 24", fill: "none", stroke: color, strokeWidth: 1.8, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true,
    children: unstable_createElement("path", { d: ICONS[name] }),
  });
}

const MAIN = [
  { href: "/(tabs)/tonight", label: "Home", testID: "tab-home", icon: "home" as const },
  { href: "/party", label: "Parties", testID: "tab-parties", icon: "users" as const },
  { href: "/party", label: "Live", testID: "tab-live", icon: "live" as const, live: true },
  { href: "/sky", label: "Sky", testID: "tab-sky", icon: "sky" as const },
  { href: "/library", label: "Library", testID: "tab-library", icon: "library" as const },
  { href: "/calibration", label: "Calibration", testID: "tab-calibration", icon: "calibration" as const },
  { href: "/asiair", label: "Gear", testID: "tab-equipment", icon: "scope" as const },
] as const;

const MORE = [
  { href: "/fields", label: "Fields", icon: "fields" as const },
  { href: "/profile", label: "Profile", icon: "profile" as const },
  { href: "/settings", label: "Settings", icon: "settings" as const },
] as const;

function activeFor(path: string, item: (typeof MAIN)[number]) {
  if ("live" in item && item.live) return /^\/party\/\d+/.test(path);
  if (item.href === "/party") return path === "/party" || path.startsWith("/party/join");
  if (item.href === "/(tabs)/tonight") return path === "/tonight" || path === "/(tabs)/tonight" || path === "/";
  return path === item.href || path.startsWith(`${item.href}/`);
}

export function usePhoneInsets() {
  const live = useSafeAreaInsets();
  return mergePhoneInsets(live, Platform.OS === "web" ? readScreenshotInsets() : null);
}

export function PhoneTabBar({ force = false }: { force?: boolean } = {}) {
  const path = usePathname() || "";
  const router = useRouter();
  const ins = usePhoneInsets();
  const [more, setMore] = useState(false);
  const { resolved } = useAppearance();
  const chrome = chromeColors(resolved);
  const browse = path === "/party" || path.startsWith("/party/join");
  const width = phoneSidebarWidth(ins.left);
  const hidden = isDesktopHostShell()
    || path === "/"
    || path.startsWith("/login")
    || path.startsWith("/signup")
    || path === "/connect"
    || path === "/me"
    || path.startsWith("/community")
    || /^\/party\/\d+/.test(path);
  void force;

  async function currentPartyId(): Promise<string> {
    try {
      const cur = await api("/api/parties/current");
      if (cur?.party?.id) return String(cur.party.id);
    } catch { /* fall through */ }
    try {
      const mine = await listMyParties();
      if (mine[0]?.id) return String(mine[0].id);
    } catch { /* fall through */ }
    return "";
  }

  async function openLive() {
    const id = await currentPartyId();
    if (id) {
      router.push({ pathname: "/party/[id]", params: { id } });
      return;
    }
    router.replace("/party");
  }

  async function openSky() {
    const id = await currentPartyId();
    if (id) {
      router.replace({ pathname: "/sky", params: { party: id } });
      return;
    }
    router.replace("/sky");
  }

  return (
    <Frost
      tone="tab"
      pointerEvents={hidden ? "none" : "auto"}
      style={[
        styles.rail,
        browse && Platform.OS === "web" ? ({ backdropFilter: "blur(40px) saturate(160%)" } as object) : null,
        {
          width: hidden ? 0 : width,
          paddingTop: hidden ? 0 : 8,
          paddingBottom: hidden ? 0 : 6,
          paddingLeft: hidden ? 0 : phoneSidebarPadLeft(ins.left),
          backgroundColor: chrome.tabBar,
          borderRightColor: chrome.line,
          opacity: hidden ? 0 : 1,
          overflow: "hidden",
        },
      ]}
      testID="phone-tab-bar"
    >
      <View style={styles.brand} testID="phone-sidebar-brand">
        <Text style={[styles.brandText, { color: chrome.ink }]}>Star Party</Text>
      </View>
      {more ? (
        <View style={styles.more} testID="phone-more">
          {MORE.map((item) => (
            <Pressable key={item.href} style={styles.moreItem} onPress={() => { setMore(false); router.replace(item.href as never); }} accessibilityRole="button">
              <NavIcon name={item.icon} color={chrome.tabInactive} />
              <Text style={[styles.moreText, { color: chrome.ink }]}>{item.label}</Text>
            </Pressable>
          ))}
        </View>
      ) : (
        <ScrollView style={styles.railScroll} contentContainerStyle={styles.railCol} showsVerticalScrollIndicator={false} testID="phone-tab-scroll">
          {MAIN.map((item) => {
            const on = activeFor(path, item);
            const iconColor = on ? chrome.tabActive : chrome.tabInactive;
            const labelColor = on ? chrome.tabActiveInk : chrome.tabInactive;
            return (
              <Pressable
                key={item.testID}
                testID={item.testID}
                style={[styles.railItem, on && { backgroundColor: chrome.tabActiveFill }]}
                onPress={() => {
                  setMore(false);
                  if ("live" in item && item.live) void openLive();
                  else if (item.href === "/sky") void openSky();
                  else router.replace(item.href as never);
                }}
                onLongPress={item.label === "Gear" ? () => setMore((open) => !open) : undefined}
                accessibilityRole="button"
                accessibilityLabel={item.label}
                accessibilityState={{ selected: on }}
              >
                <NavIcon name={item.icon} color={iconColor} />
                <Text style={[styles.label, on && styles.labelOn, { color: labelColor }]} numberOfLines={1}>{item.label}</Text>
              </Pressable>
            );
          })}
        </ScrollView>
      )}
    </Frost>
  );
}

const styles = themedSheet(() => ({
  bar: { borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: phone.tabHair, backgroundColor: phone.frost },
  rail: {
    width: PHONE_SIDEBAR_CONTENT,
    flexShrink: 0,
    flexGrow: 0,
    zIndex: 20,
    borderRightWidth: StyleSheet.hairlineWidth,
    borderRightColor: phone.tabHair,
    backgroundColor: phone.frost,
    justifyContent: "flex-start",
  },
  brand: { paddingHorizontal: 8, paddingBottom: 4, minHeight: 20, justifyContent: "center" },
  brandText: { fontFamily: font.b, fontSize: 12, fontWeight: "700" },
  railScroll: { flex: 1, minHeight: 0 },
  railCol: { paddingHorizontal: 4, gap: 1, paddingBottom: 4 },
  railItem: {
    height: PHONE_SIDEBAR_ROW,
    minHeight: PHONE_SIDEBAR_ROW,
    borderRadius: 7,
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    paddingHorizontal: 6,
  },
  row: { flexDirection: "row", height: 49 },
  item: { flex: 1, minHeight: 49, alignItems: "center", justifyContent: "center" },
  label: { fontFamily: font.m, fontSize: 11, fontWeight: "600", flexShrink: 1 },
  labelOn: { fontFamily: font.b, fontWeight: "700" },
  more: { paddingHorizontal: 8, gap: 2 },
  moreItem: { minHeight: 36, flexDirection: "row", alignItems: "center", gap: 8, paddingHorizontal: 10, borderRadius: 8 },
  moreText: { color: phone.ink, fontFamily: font.m, fontSize: 13 },
}));
