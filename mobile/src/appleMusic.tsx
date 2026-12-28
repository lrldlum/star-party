// Shared Apple Music chrome for iPhone and Android: frosted bars, grouped rows, hairlines, compact pills.
import type { ReactNode } from "react";
import { Platform, Pressable, StyleSheet, Text, View, type StyleProp, type TextStyle, type ViewStyle } from "react-native";
import { hitSlopFor, phone, phoneType, tabular } from "./phoneTokens";
import { font } from "./theme";
import { themedSheet } from "./themedStyles";
import { useAppearance } from "./Appearance";

const sys = Platform.select({ ios: "System", android: "sans-serif", default: font.r }) as string;
const sysSb = Platform.select({ ios: "System", android: "sans-serif-medium", default: font.sb }) as string;
const sysB = Platform.select({ ios: "System", android: "sans-serif-medium", default: font.b }) as string;

export const amFont = { r: sys, sb: sysSb, b: sysB };

function loadBlur(): null | ((props: { intensity?: number; tint?: string; style?: StyleProp<ViewStyle>; children?: ReactNode }) => ReactNode) {
  try {
    return require("expo-blur").BlurView;
  } catch {
    return null;
  }
}

/** Frosted translucent fill. BlurView on iOS when expo-blur is installed; Android uses the translucent fallback. */
export function Frost({ children, style, intensity = 40, testID, tone = "tab", pointerEvents }: {
  children?: ReactNode; style?: StyleProp<ViewStyle>; intensity?: number; testID?: string; tone?: "tab" | "hud" | "sheet";
  pointerEvents?: "auto" | "none" | "box-none" | "box-only";
}) {
  const { resolved } = useAppearance();
  const fill = tone === "hud" ? phone.hud : tone === "sheet" ? phone.sheet : phone.frost;
  const tint = resolved === "light" ? "light" : "dark";
  const BlurView = Platform.OS === "ios" ? loadBlur() : null;
  if (BlurView) {
    return (
      <View style={[{ overflow: "hidden" }, style]} testID={testID} pointerEvents={pointerEvents}>
        <BlurView intensity={intensity} tint={tint} style={[StyleSheet.absoluteFill, { backgroundColor: fill }]} />
        {children}
      </View>
    );
  }
  const androidFill = resolved === "light"
    ? (tone === "hud" ? "rgba(248,248,250,0.94)" : "rgba(249,249,251,0.96)")
    : resolved === "night"
      ? "#000000"
      : "rgba(24,26,31,0.86)";
  return <View style={[{ backgroundColor: Platform.OS === "android" ? androidFill : fill, overflow: "hidden" }, style]} testID={testID} pointerEvents={pointerEvents}>{children}</View>;
}

export function Hairline({ style }: { style?: StyleProp<ViewStyle> }) {
  return <View style={[styles.hair, style]} />;
}

export function LargeTitle({ children, style }: { children: ReactNode; style?: StyleProp<TextStyle> }) {
  return <Text style={[styles.largeTitle, style]} accessibilityRole="header">{children}</Text>;
}

export function SectionHeader({ children, style }: { children: ReactNode; style?: StyleProp<TextStyle> }) {
  return <Text style={[styles.section, style]}>{children}</Text>;
}

export function Group({ children, style }: { children: ReactNode; style?: StyleProp<ViewStyle> }) {
  return <View style={[styles.group, style]}>{children}</View>;
}

export function GroupRow({
  title, subtitle, value, onPress, last, testID, accessory, destructive, icon,
}: {
  title: string;
  subtitle?: string;
  value?: string;
  onPress?: () => void;
  last?: boolean;
  testID?: string;
  accessory?: ReactNode;
  destructive?: boolean;
  icon?: ReactNode;
}) {
  const body = (
    <View style={[styles.row, !last && styles.rowSep]} testID={testID}>
      {icon ? <View style={styles.tile}>{icon}</View> : null}
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text style={[styles.rowTitle, destructive && { color: phone.live }]} numberOfLines={1}>{title}</Text>
        {subtitle ? <Text style={styles.rowSub} numberOfLines={2}>{subtitle}</Text> : null}
      </View>
      {value ? <Text style={[styles.rowValue, tabular]} numberOfLines={1}>{value}</Text> : null}
      {accessory}
      {onPress ? <Text style={styles.chev}>›</Text> : null}
    </View>
  );
  if (!onPress) return body;
  return <Pressable onPress={onPress} accessibilityRole="button">{body}</Pressable>;
}

export function Pill({
  title, onPress, tone = "amber", disabled, testID, accessibilityLabel, visual = 24,
}: {
  title: string;
  onPress?: () => void;
  tone?: "amber" | "ghost" | "live" | "frost";
  disabled?: boolean;
  testID?: string;
  accessibilityLabel?: string;
  visual?: number;
}) {
  const bg = tone === "amber" ? phone.amber : tone === "live" ? phone.live : tone === "frost" ? phone.badge : phone.selected;
  const ink = tone === "amber" ? phone.amberInk : phone.ink;
  const slop = hitSlopFor(visual, Platform.OS);
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled}
      testID={testID}
      hitSlop={slop}
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel ?? title}
      style={({ pressed }) => [styles.pill, { height: visual, borderRadius: visual / 2, backgroundColor: bg, opacity: disabled ? 0.45 : pressed ? 0.82 : 1 }]}
    >
      <Text style={[styles.pillText, { color: ink }]}>{title}</Text>
    </Pressable>
  );
}

export function InlinePill({ title, onPress, testID }: { title: string; onPress?: () => void; testID?: string }) {
  return (
    <Pressable onPress={onPress} testID={testID} hitSlop={hitSlopFor(24, Platform.OS)} accessibilityRole="button" style={styles.inline}>
      <Text style={styles.inlineText}>{title}</Text>
    </Pressable>
  );
}

export function Num({ children, style }: { children: ReactNode; style?: StyleProp<TextStyle> }) {
  return <Text style={[tabular, style]}>{children}</Text>;
}

export function MidnightGlow() {
  return <View pointerEvents="none" style={styles.glow} />;
}

const styles = themedSheet(() => ({
  hair: { height: StyleSheet.hairlineWidth, backgroundColor: phone.hair, alignSelf: "stretch" },
  largeTitle: { color: phone.ink, fontFamily: amFont.b, fontSize: 28, lineHeight: 34, fontWeight: "700", letterSpacing: -0.4 },
  section: {
    color: phone.section,
    fontFamily: amFont.sb,
    fontSize: 11,
    fontWeight: "600",
    letterSpacing: 0.6,
    textTransform: "uppercase",
    marginTop: 22,
    marginBottom: 8,
    marginLeft: 4,
  },
  group: {
    backgroundColor: phone.surface,
    borderRadius: 12,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: phone.line,
    overflow: "hidden",
  },
  row: {
    minHeight: 52,
    paddingHorizontal: 14,
    paddingVertical: 10,
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
  },
  rowSep: { borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: phone.divider, marginLeft: 56 },
  tile: { width: 32, height: 32, borderRadius: 8, backgroundColor: phone.selected, alignItems: "center", justifyContent: "center" },
  rowTitle: { color: phone.ink, fontFamily: amFont.sb, fontSize: 16 },
  rowSub: { color: phone.muted, fontFamily: amFont.r, fontSize: 13, marginTop: 2 },
  rowValue: { color: phone.muted, fontFamily: amFont.r, fontSize: 15, maxWidth: "42%" },
  chev: { color: phone.muted, fontSize: 22, lineHeight: 22, marginLeft: 2 },
  pill: { paddingHorizontal: 12, alignItems: "center", justifyContent: "center" },
  pillText: { fontFamily: amFont.b, fontSize: 12 },
  inline: { height: 24, borderRadius: 12, paddingHorizontal: 10, backgroundColor: phone.selected, alignItems: "center", justifyContent: "center" },
  inlineText: { color: phone.ink, fontFamily: amFont.sb, fontSize: 12 },
  glow: { position: "absolute", top: 0, left: 0, right: 0, height: 180, backgroundColor: phone.glow },
}));

export { phone, phoneType, tabular };
