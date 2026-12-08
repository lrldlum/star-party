// A member's avatar = their active rig's photo (rig-avatars SPEC 1.1).
// No upload: in a preview/test build, layout B default photos if the gear is
// ASI2600MC + a 550–650 mm Newtonian; otherwise drawn badge C (short code +
// type glyph). At <= 22 pt, the first initial (SPEC 1.4). Always shown next to
// "camera · telescope" text, so the photo never carries the meaning on its own.
import { Image as ExpoImage } from "expo-image";
import { useEffect, useState } from "react";
import { Image, Platform, StyleSheet, Text, View, type StyleProp, type ViewStyle } from "react-native";
import { getServer } from "./api";
import { badgeColors, badgeShowsInitial, initialOf, photoFor, type RigPhoto } from "./avatar";
import {
  badgeCLines, badgeCVisibleLines, defaultPhotoSlot, defaultRigPhotoFlagOn, slotRadius, usesDefaultRigPhoto,
  type AvatarShape, type DefaultPhotoSlot, type GearFields,
} from "./defaultRigPhoto";
import { defaultRigPhotoSources } from "./defaultRigPhotoAssets";
import { colors, font } from "./theme";
import { icons } from "./v5/icons";

let serverCache = "";
export function useServerUrl(): string {
  const [s, setS] = useState(serverCache);
  useEffect(() => { getServer().then((v) => { serverCache = v; setS(v); }).catch(() => {}); }, []);
  return s;
}

export function RigAvatar({ name, photo, blurhash, size, ring, ringGap = 0, hostDot, style, testID, rig, slot, shape }: {
  name: string; photo?: RigPhoto; blurhash?: string | null; size: number;
  ring?: string; ringGap?: number; hostDot?: boolean; style?: StyleProp<ViewStyle>; testID?: string;
  rig?: GearFields; slot?: DefaultPhotoSlot; shape?: AvatarShape;
}) {
  const server = useServerUrl();
  const uri = photoFor(photo, size, server);
  const gear: GearFields = rig ?? { photo };
  const photoOn = defaultRigPhotoFlagOn() && Platform.OS !== "web";
  const resolvedSlot = slot ?? defaultPhotoSlot(size, shape);
  const useDefault = !uri && usesDefaultRigPhoto(gear, { enabled: photoOn, photo });
  const defaultSrc = useDefault && resolvedSlot ? defaultRigPhotoSources?.[resolvedSlot] : null;
  const radius = slotRadius(shape === "card" || resolvedSlot === "card_64" ? "card_64" : resolvedSlot, size);
  const c = badgeColors(name);
  const outer = size + (ring ? 2 * (ringGap + 1.5) : 0);
  let body;
  if (uri) {
    body = (
      <ExpoImage source={{ uri }} placeholder={blurhash ? { blurhash } : undefined} contentFit="cover" transition={150}
        style={{ width: size, height: size, borderRadius: radius }} accessibilityIgnoresInvertColors testID={testID ? `${testID}-photo` : undefined} />
    );
  } else if (defaultSrc) {
    body = (
      <ExpoImage source={defaultSrc} contentFit="cover" transition={0}
        style={{ width: size, height: size, borderRadius: radius }} accessibilityIgnoresInvertColors testID={testID ? `${testID}-default` : undefined} />
    );
  } else {
    body = <BadgeC name={name} size={size} radius={radius} gear={gear} colors={c} testID={testID} />;
  }
  return (
    <View style={[{ width: outer, height: outer, alignItems: "center", justifyContent: "center" }, style]} testID={testID}
      accessible={false}>
      {ring ? <View style={[StyleSheet.absoluteFill, { borderRadius: outer / 2, borderWidth: 1.5, borderColor: ring }]} /> : null}
      {body}
      {hostDot ? <View style={[st.hostDot, { right: ring ? ringGap : -1, bottom: ring ? ringGap : -1 }]} testID={testID ? `${testID}-host` : undefined} /> : null}
    </View>
  );
}

function BadgeC({ name, size, radius, gear, colors: c, testID }: {
  name: string; size: number; radius: number; gear: GearFields;
  colors: { bg: string; glyph: string }; testID?: string;
}) {
  const visible = badgeCVisibleLines(size, badgeCLines(gear));
  const initial = badgeShowsInitial(size);
  const glyphFrac = !initial && visible.length ? 0.36 : 0.56;
  return (
    <View style={[st.badge, { width: size, height: size, borderRadius: radius, backgroundColor: c.bg }]} testID={testID ? `${testID}-badge` : undefined}>
      {initial ? (
        <Text style={{ color: c.glyph, fontFamily: font.xb, fontSize: size * 0.5, lineHeight: size * 0.62 }}>{initialOf(name)}</Text>
      ) : (
        <>
          <Image source={icons.telescope} style={{ width: size * glyphFrac, height: size * glyphFrac, tintColor: c.glyph }} />
          {visible[0] ? <Text numberOfLines={1} style={[st.code, { color: c.glyph, fontSize: Math.max(6, size * 0.18) }]}>{visible[0]}</Text> : null}
          {visible[1] ? <Text numberOfLines={1} style={[st.code, { color: c.glyph, fontSize: Math.max(5.5, size * 0.155), marginTop: -1 }]}>{visible[1]}</Text> : null}
        </>
      )}
    </View>
  );
}

const st = StyleSheet.create({
  badge: { alignItems: "center", justifyContent: "center", borderWidth: 1, borderColor: "rgba(255,255,255,0.10)", overflow: "hidden" },
  code: { fontFamily: font.b, textAlign: "center", width: "92%" },
  hostDot: { position: "absolute", width: 12, height: 12, borderRadius: 6, backgroundColor: colors.pri, borderWidth: 2, borderColor: "#0E1724" },
});
