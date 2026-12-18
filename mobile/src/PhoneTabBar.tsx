// Five phone destinations. Library, Fields and Profile stay under More.
import { usePathname, useRouter } from "expo-router";
import { useState } from "react";
import { Platform, Pressable, StyleSheet, Text, View } from "react-native";
import { isDesktopHostShell } from "./hosting";
import { font } from "./theme";

const T = { canvas: "#07111B", teal: "#22D3D8", ink: "#F2F6FC", muted: "#A8B7CA", surface: "#102330" };

const MAIN = [
  { href: "/(tabs)/tonight", label: "Home", testID: "tab-home" },
  { href: "/party", label: "Parties", testID: "tab-parties" },
  { href: "/sky", label: "Sky", testID: "tab-sky" },
  { href: "/asiair", label: "Equipment", testID: "tab-equipment" },
] as const;

const MORE = [
  { href: "/library", label: "Library" },
  { href: "/fields", label: "Fields" },
  { href: "/profile", label: "Profile" },
] as const;

export function PhoneTabBar({ force = false }: { force?: boolean } = {}) {
  const path = usePathname() || "";
  const router = useRouter();
  const [more, setMore] = useState(false);
  if (isDesktopHostShell()) return null;
  if (path === "/" || path.startsWith("/login") || path.startsWith("/signup")) return null;
  if (!force && /^\/party\/[^/]+$/.test(path)) return null;
  return (
    <View style={[styles.bar, { paddingBottom: Platform.OS === "web" ? 10 : 28 }]} testID="phone-tab-bar">
      {more ? (
        <View style={styles.more} testID="phone-more">
          {MORE.map((item) => (
            <Pressable key={item.href} style={styles.moreItem} onPress={() => { setMore(false); router.push(item.href as never); }} accessibilityRole="button">
              <Text style={styles.moreText}>{item.label}</Text>
            </Pressable>
          ))}
        </View>
      ) : null}
      <View style={styles.row}>
        {MAIN.map((item) => (
          <Pressable key={item.href} testID={item.testID} style={styles.item} onPress={() => { setMore(false); router.push(item.href as never); }} accessibilityRole="button">
            <Text style={styles.label}>{item.label}</Text>
          </Pressable>
        ))}
        <Pressable testID="tab-more" style={styles.item} onPress={() => setMore((open) => !open)} accessibilityRole="button" accessibilityLabel="More">
          <Text style={styles.label}>More</Text>
        </Pressable>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  bar: { backgroundColor: T.canvas, borderTopWidth: 1, borderTopColor: T.teal },
  row: { flexDirection: "row" },
  item: { flex: 1, minHeight: 44, alignItems: "center", justifyContent: "center" },
  label: { color: T.ink, fontFamily: font.sb, fontSize: 13 },
  more: { backgroundColor: T.surface, borderTopWidth: 1, borderTopColor: T.teal },
  moreItem: { minHeight: 44, justifyContent: "center", paddingHorizontal: 16 },
  moreText: { color: T.muted, fontFamily: font.m, fontSize: 16 },
});
