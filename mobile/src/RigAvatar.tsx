// A member's avatar = their active rig's photo (rig-avatars SPEC 1.1). No photo -> the generated badge (SPEC 1.4):
// FNV-1a hue per display name, telescope glyph at >= 24 pt, the initial at <= 22 pt. Always shown next to
// "camera · telescope" text, so the photo never carries the meaning on its own.
import { Image as ExpoImage } from "expo-image";
import { useEffect, useState } from "react";
import { Image, StyleSheet, Text, View, type StyleProp, type ViewStyle } from "react-native";
import { getServer } from "./api";
import { badgeColors, badgeShowsInitial, initialOf, photoFor, type RigPhoto } from "./avatar";
import { colors, font } from "./theme";
import { icons } from "./v5/icons";
import { themedSheet } from "./themedStyles";

let serverCache = "";
export function useServerUrl(): string {
  const [s, setS] = useState(serverCache);
  useEffect(() => { getServer().then((v) => { serverCache = v; setS(v); }).catch(() => {}); }, []);
  return s;
}

export function RigAvatar({ name, photo, blurhash, size, ring, ringGap = 0, hostDot, style, testID }: {
  name: string; photo?: RigPhoto; blurhash?: string | null; size: number;
  ring?: string; ringGap?: number; hostDot?: boolean; style?: StyleProp<ViewStyle>; testID?: string;
}) {
  const server = useServerUrl();
  const uri = photoFor(photo, size, server);
  const c = badgeColors(name);
  const outer = size + (ring ? 2 * (ringGap + 1.5) : 0);
  const body = uri ? (
    <ExpoImage source={{ uri }} placeholder={blurhash ? { blurhash } : undefined} contentFit="cover" transition={150}
      style={{ width: size, height: size, borderRadius: size / 2 }} accessibilityIgnoresInvertColors testID={testID ? `${testID}-photo` : undefined} />
  ) : (
    <View style={[st.badge, { width: size, height: size, borderRadius: size / 2, backgroundColor: c.bg }]} testID={testID ? `${testID}-badge` : undefined}>
      {badgeShowsInitial(size) ? (
        <Text style={{ color: c.glyph, fontFamily: font.xb, fontSize: size * 0.5, lineHeight: size * 0.62 }}>{initialOf(name)}</Text>
      ) : (
        <Image source={icons.telescope} style={{ width: size * 0.56, height: size * 0.56, tintColor: c.glyph }} />
      )}
    </View>
  );
  return (
    <View style={[{ width: outer, height: outer, alignItems: "center", justifyContent: "center" }, style]} testID={testID}
      accessible={false}>
      {ring ? <View style={[StyleSheet.absoluteFill, { borderRadius: outer / 2, borderWidth: 1.5, borderColor: ring }]} /> : null}
      {body}
      {hostDot ? <View style={[st.hostDot, { right: ring ? ringGap : -1, bottom: ring ? ringGap : -1 }]} testID={testID ? `${testID}-host` : undefined} /> : null}
    </View>
  );
}

const st = themedSheet(() => ({
  badge: { alignItems: "center", justifyContent: "center", borderWidth: 1, borderColor: "rgba(255,255,255,0.10)" },
  hostDot: { position: "absolute", width: 12, height: 12, borderRadius: 6, backgroundColor: colors.pri, borderWidth: 2, borderColor: "#101827" },
}));
