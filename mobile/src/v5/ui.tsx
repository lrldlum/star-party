// Star Party v5 building blocks (zero new pods): expo-image art, PNG icons tinted with tintColor, plain RN Views.
// Every non-Live screen sits on <V5Screen>, which paints the baked-scrim background and pads the safe areas
// (left/right always, so nothing runs under the notch / Dynamic Island when the phone is turned sideways).
import { Image as ExpoImage } from "expo-image";
import type { ReactNode } from "react";
import {
  ActivityIndicator,
  Platform,
  Image,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
  type ImageStyle,
  type StyleProp,
  type TextInputProps,
  type TextStyle,
  type ViewStyle,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { colors, font, glassCard, primaryButton, primaryText, radii, type } from "../theme";
import { bottomPad } from "../safeArea";
import { bg as bgArt } from "./art";
import { icons, type IconName } from "./icons";
import { themedSheet } from "../themedStyles";

export function Icon({ name, size = 20, color = colors.ink2, style }: { name: IconName; size?: number; color?: string; style?: StyleProp<ImageStyle> }) {
  return <Image source={icons[name]} style={[{ width: size, height: size, tintColor: color }, style]} resizeMode="contain" accessibilityIgnoresInvertColors />;
}

export type ScreenEdges = { top?: boolean; bottom?: boolean };

/** Safe-area padding for a screen: left/right always; top only when the screen has no native header. */
export function useScreenPadding(edges: ScreenEdges = {}, base = 20) {
  const ins = useSafeAreaInsets();
  return {
    paddingLeft: Math.max(base, ins.left + 8),
    paddingRight: Math.max(base, ins.right + 8),
    paddingTop: edges.top ? ins.top + 8 : 0,
    paddingBottom: edges.bottom === false ? 0 : ins.bottom + 16,
  };
}

/** Background art (baked scrim) + safe areas. `scroll` wraps the content in a ScrollView. */
export function V5Screen({ children, art = "app", edges = {}, scroll = true, style, contentStyle, testID }: {
  children: ReactNode; art?: keyof typeof bgArt | null; edges?: ScreenEdges; scroll?: boolean;
  style?: StyleProp<ViewStyle>; contentStyle?: StyleProp<ViewStyle>; testID?: string;
}) {
  const pad = useScreenPadding(edges);
  return (
    <View style={[s.screen, style]} testID={testID}>
      {art ? <ExpoImage source={bgArt[art]} contentFit="cover" style={[StyleSheet.absoluteFill, { opacity: 0.22 }]} pointerEvents="none" /> : null}
      {scroll ? (
        <ScrollView style={s.flex} contentContainerStyle={[{ ...pad, paddingTop: pad.paddingTop + 8 }, contentStyle]} keyboardShouldPersistTaps="handled">
          {children}
        </ScrollView>
      ) : (
        <View style={[s.flex, { ...pad }, contentStyle]}>{children}</View>
      )}
    </View>
  );
}

export function PrimaryButton({ title, onPress, disabled, busy, height = 34, testID, style, accessibilityLabel }: {
  title: string; onPress?: () => void; disabled?: boolean; busy?: boolean; height?: 56 | 50 | 44 | 36 | 34 | 32; testID?: string;
  style?: StyleProp<ViewStyle>; accessibilityLabel?: string;
}) {
  const off = disabled || busy;
  return (
    <Pressable
      onPress={onPress}
      disabled={off}
      testID={testID}
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel ?? title}
      accessibilityState={{ disabled: !!off }}
      style={({ pressed }) => [primaryButton, { height, borderRadius: height / 2 }, off && { opacity: 0.5 }, pressed && { transform: [{ scale: 0.97 }] }, style]}
    >
      {busy ? <ActivityIndicator color={colors.priInk} /> : <Text style={[primaryText, height <= 36 && { fontSize: 14 }, height > 36 && height < 56 && { fontSize: 16 }]}>{title}</Text>}
    </Pressable>
  );
}

export function GhostButton({ title, onPress, tone = colors.acc, height = 48, testID, style, disabled, accessibilityLabel }: {
  title: string; onPress?: () => void; tone?: string; height?: number; testID?: string; style?: StyleProp<ViewStyle>; disabled?: boolean; accessibilityLabel?: string;
}) {
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled}
      testID={testID}
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel ?? title}
      style={({ pressed }) => [s.ghost, { height, borderRadius: height / 2 }, disabled && { opacity: 0.5 }, pressed && { transform: [{ scale: 0.97 }] }, style]}
    >
      <Text style={[s.ghostText, { color: tone }]} numberOfLines={1}>{title}</Text>
    </Pressable>
  );
}

export function GlassCard({ children, style, testID }: { children: ReactNode; style?: StyleProp<ViewStyle>; testID?: string }) {
  return <View style={[glassCard, { padding: 16 }, style]} testID={testID}>{children}</View>;
}

export function Label({ children, style }: { children: ReactNode; style?: StyleProp<TextStyle> }) {
  return <Text style={[type.label, { color: colors.ink3, marginTop: 18, marginBottom: 8 }, style]}>{children}</Text>;
}

export function H1({ children, style }: { children: ReactNode; style?: StyleProp<TextStyle> }) {
  return <Text style={[type.h1, { color: colors.ink }, style]}>{children}</Text>;
}

export function Field({ label, style, error, ...rest }: TextInputProps & { label?: string; error?: string | null }) {
  return (
    <View style={{ marginBottom: 12 }}>
      {label ? <Text style={s.fieldLabel}>{label}</Text> : null}
      <TextInput placeholderTextColor={colors.ink3} {...rest} style={[s.field, error ? { borderColor: colors.errLine } : null, style]} />
      {error ? <ErrorRow text={error} /> : null}
    </View>
  );
}

export function ErrorRow({ text, testID }: { text: string; testID?: string }) {
  return (
    <View style={s.errRow} testID={testID}>
      <Icon name="alertc" size={16} color={colors.err} />
      <Text style={s.errText}>{text}</Text>
    </View>
  );
}

export function Banner({ tone = "err", title, body, children, testID }: { tone?: "err" | "warn" | "acc"; title?: string; body?: string; children?: ReactNode; testID?: string }) {
  const map = { err: [colors.errBg, colors.errLine, colors.err], warn: [colors.warnBg, "rgba(246,203,98,0.5)", colors.warn], acc: [colors.accBg, "rgba(61,130,115,0.45)", colors.acc] } as const;
  const [bgc, line, ink] = map[tone];
  return (
    <View style={[s.banner, { backgroundColor: bgc, borderColor: line }]} testID={testID}>
      {title ? <Text style={[s.bannerTitle, { color: ink }]}>{title}</Text> : null}
      {body ? <Text style={s.bannerBody}>{body}</Text> : null}
      {children}
    </View>
  );
}

export function Chip({ text, tone = colors.ink2, bg = colors.glass, dot, style }: { text: string; tone?: string; bg?: string; dot?: string; style?: StyleProp<ViewStyle> }) {
  return (
    <View style={[s.chip, { backgroundColor: bg }, style]}>
      {dot ? <View style={[s.dot, { backgroundColor: dot }]} /> : null}
      <Text style={[s.chipText, { color: tone }]} numberOfLines={1}>{text}</Text>
    </View>
  );
}

export function LiveBadge() {
  return (
    <View style={s.live} testID="live-badge">
      <View style={s.liveDot} />
      <Text style={s.liveText}>LIVE</Text>
    </View>
  );
}

/** A 56 pt glass list row (icon tile + label + value + chevron). */
export function ListRow({ icon, label, value, onPress, testID, last }: { icon: IconName; label: string; value?: string; onPress?: () => void; testID?: string; last?: boolean }) {
  return (
    <Pressable onPress={onPress} testID={testID} accessibilityRole="button" style={({ pressed }) => [s.listRow, !last && s.listSep, pressed && { opacity: 0.7 }]}>
      <View style={s.tile}><Icon name={icon} size={16} color={colors.ink} /></View>
      <Text style={[s.listLabel, !value && s.listLabelFill]} numberOfLines={1}>{label}</Text>
      {value ? <Text style={s.listValue} numberOfLines={1}>{value}</Text> : null}
      <Icon name="chev" size={16} color={colors.ink3} />
    </Pressable>
  );
}

const s = themedSheet(() => ({
  screen: { flex: 1, backgroundColor: colors.bg },
  flex: { flex: 1 },
  ghost: { borderWidth: 1, borderColor: colors.line2, backgroundColor: colors.glass, alignItems: "center", justifyContent: "center", paddingHorizontal: 16 },
  ghostText: { fontFamily: font.sb, fontSize: 15 },
  fieldLabel: { color: colors.ink2, fontSize: 13, fontFamily: font.sb, marginBottom: 6 },
  field: { height: 56, borderRadius: radii.field, backgroundColor: colors.field, borderWidth: 1, borderColor: colors.fieldLine, color: colors.ink, fontSize: 17, fontFamily: font.r, paddingHorizontal: 16 },
  errRow: { flexDirection: "row", alignItems: "center", gap: 6, marginTop: 8 },
  errText: { color: colors.err, fontSize: 14, fontFamily: font.sb, flexShrink: 1 },
  banner: { borderRadius: 16, padding: 14, borderWidth: 1, gap: 4, marginTop: 12 },
  bannerTitle: { fontSize: 15, fontFamily: font.b },
  bannerBody: { color: colors.ink2, fontSize: 13, lineHeight: 18, fontFamily: font.r },
  chip: { height: 26, borderRadius: 13, paddingHorizontal: 10, flexDirection: "row", alignItems: "center", gap: 6, borderWidth: 1, borderColor: colors.line },
  chipText: { fontSize: 12, fontFamily: font.b },
  dot: { width: 6, height: 6, borderRadius: 3 },
  live: { backgroundColor: "#B91C1C", minHeight: 22, borderRadius: 11, paddingHorizontal: 8, flexDirection: "row", alignItems: "center", gap: 3, flexShrink: 0 },
  liveDot: { width: 6, height: 6, borderRadius: 3, backgroundColor: "#FFFFFF" },
  liveText: { color: "#FFFFFF", fontSize: 12, fontFamily: font.xb, letterSpacing: 0.6, lineHeight: 16 },
  listRow: { minHeight: 46, flexDirection: "row", alignItems: "center", gap: 12, paddingVertical: 8, paddingHorizontal: 14 },
  listSep: { borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: colors.hair },
  tile: { width: 28, height: 28, borderRadius: 8, backgroundColor: colors.surf3, alignItems: "center", justifyContent: "center" },
  listLabel: { color: colors.ink, fontSize: 15, fontFamily: font.sb, flexShrink: 1 },
  listLabelFill: { flex: 1 },
  listValue: { color: colors.ink3, fontSize: 13, fontFamily: font.r, flex: 1, textAlign: "right" },
}));

/** CDS 75b2656 must-fix 1: docks and sheets pad 16 + insets.bottom (src/safeArea.ts). */
export function useBottomPad(base = 16): any {
  const ins = useSafeAreaInsets();
  return bottomPad(ins.bottom, Platform.OS, base);
}
