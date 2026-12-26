// Before/after (15) and master compare (18): two images, a draggable divider with a round handle, a label each side.
import { useRef, useState } from "react";
import { Image, PanResponder, Text, View, type ImageStyle, type StyleProp } from "react-native";
import { colors, font } from "./theme";
import { Icon } from "./v5/ui";
import { themedSheet } from "./themedStyles";

export function CompareSlider({ left, right, leftLabel, rightLabel, width, height, headers, leftIcon, rightIcon, testID = "compare-slider", start = 0.5, labelsTop = true }: {
  left: string | null; right: string | null; leftLabel: React.ReactNode; rightLabel: React.ReactNode; width: number; height: number;
  headers?: Record<string, string>; leftIcon?: React.ReactNode; rightIcon?: React.ReactNode; testID?: string; start?: number; labelsTop?: boolean;
}) {
  const [x, setX] = useState(Math.round(width * start));
  const base = useRef(x);
  const pan = useRef(PanResponder.create({
    onStartShouldSetPanResponder: () => true,
    onMoveShouldSetPanResponder: () => true,
    onPanResponderGrant: () => { base.current = xRef.current; },
    onPanResponderMove: (_e, g) => { const nx = Math.max(16, Math.min(width - 16, base.current + g.dx)); xRef.current = nx; setX(nx); },
  })).current;
  const xRef = useRef(x);
  const img: StyleProp<ImageStyle> = { position: "absolute", left: 0, top: 0, width, height };
  return (
    <View style={{ width, height, overflow: "hidden", backgroundColor: "#080C16" }} testID={testID} {...pan.panHandlers}>
      {right ? <Image source={{ uri: right, headers }} style={img} resizeMode="cover" /> : null}
      <View style={{ position: "absolute", left: 0, top: 0, width: x, height, overflow: "hidden" }}>
        {left ? <Image source={{ uri: left, headers }} style={img} resizeMode="cover" /> : null}
      </View>
      <View style={[st.line, { left: x - 1, height }]} />
      <View style={[st.handle, { left: x - 17, top: height / 2 - 17 }]}><Icon name="tabs" size={16} color="#0B1520" /></View>
      <View style={[st.tag, labelsTop ? { top: 12 } : { bottom: 12 }, { left: 12 }]}>{leftIcon}<Text style={st.tagText}>{leftLabel}</Text></View>
      <View style={[st.tag, labelsTop ? { top: 12 } : { bottom: 12 }, { right: 12 }]}>{rightIcon}<Text style={[st.tagText]}>{rightLabel}</Text></View>
    </View>
  );
}

const st = themedSheet(() => ({
  line: { position: "absolute", top: 0, width: 2, backgroundColor: "rgba(255,255,255,0.9)" },
  handle: { position: "absolute", width: 34, height: 34, borderRadius: 17, backgroundColor: "#fff", alignItems: "center", justifyContent: "center" },
  tag: { position: "absolute", flexDirection: "row", alignItems: "center", gap: 6, backgroundColor: colors.hud, borderRadius: 12, paddingHorizontal: 9, paddingVertical: 4 },
  tagText: { color: colors.ink, fontFamily: font.b, fontSize: 12 },
}));
