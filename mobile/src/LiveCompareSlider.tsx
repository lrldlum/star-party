// Template B Observatory Glass wipe: Sub #1 / Raw on the left, Group Stack / Processed on the right.
import { useEffect, useRef, useState } from "react";
import { Image, PanResponder, Platform, Pressable, StyleSheet, Text, View } from "react-native";
import { compareToken, ensureCompareCss, webClass } from "./liveCompare";
import { colors, font } from "./theme";
import { themedSheet } from "./themedStyles";

type Props = {
  left: string | null;
  right: string | null;
  leftLabel: string;
  rightLabel: string;
  width: number;
  height: number;
  split: number;
  onSplit: (value: number) => void;
  onPointer: (clientX: number, left: number, width: number) => void;
  onDrag: (startSplit: number, dx: number, width: number) => void;
  onKey: (key: string) => void;
  testID?: string;
};

const SF = Platform.OS === "web" ? "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", Inter, sans-serif" : font.m;

export function LiveCompareSlider({
  left, right, leftLabel, rightLabel, width, height, split, onPointer, onDrag, onKey,
  testID = "live-compare-slider",
}: Props) {
  const start = useRef(split);
  const box = useRef({ left: 0, width });
  const splitRef = useRef(split);
  const widthRef = useRef(width);
  const pointerRef = useRef(onPointer);
  const dragRef = useRef(onDrag);
  const [active, setActive] = useState(false);
  splitRef.current = split;
  widthRef.current = width;
  pointerRef.current = onPointer;
  dragRef.current = onDrag;
  useEffect(() => { ensureCompareCss(); }, []);

  const pan = useRef(PanResponder.create({
    onStartShouldSetPanResponder: () => true,
    onMoveShouldSetPanResponder: () => true,
    onPanResponderGrant: (evt) => {
      setActive(true);
      start.current = splitRef.current;
      const widthNow = widthRef.current;
      const locationX = evt.nativeEvent.locationX;
      box.current = { left: 0, width: widthNow };
      if (Number.isFinite(locationX)) {
        pointerRef.current(locationX, 0, widthNow);
        return;
      }
      dragRef.current(start.current, 0, widthNow);
    },
    onPanResponderMove: (_evt, gesture) => {
      dragRef.current(start.current, gesture.dx, box.current.width || widthRef.current);
    },
    onPanResponderRelease: () => { setActive(false); },
    onPanResponderTerminate: () => { setActive(false); },
  })).current;

  const handle = Math.max(28, Math.min(32, Number.parseFloat(compareToken("--sp-compare-handle-size", "30")) || 30));
  const line = compareToken("--sp-compare-line", "rgba(255,255,255,.55)");
  const handleBg = compareToken("--sp-compare-handle-bg", "rgba(16,18,24,.72)");
  const ring = compareToken("--sp-compare-handle-ring", "#F2A65E");
  const labelBg = compareToken("--sp-compare-label-bg", "rgba(16,18,24,.58)");
  const labelFg = compareToken("--sp-compare-label-fg", "#F4F6FB");
  const hair = compareToken("--sp-compare-label-hair", "rgba(255,255,255,.10)");
  const stageBg = compareToken("--sp-compare-stage-bg", "#080C16");
  const x = Math.round((Math.max(1, width) * split) / 100);
  const img = { position: "absolute" as const, left: 0, top: 0, width, height };
  const pill = {
    height: 26, borderRadius: 13, paddingHorizontal: 10, justifyContent: "center" as const,
    backgroundColor: labelBg, borderWidth: 1, borderColor: hair,
  };

  const webKeys = Platform.OS === "web" ? {
    tabIndex: 0,
    onFocus: () => setActive(true),
    onBlur: () => setActive(false),
    onKeyDown: (event: { key: string; preventDefault?: () => void }) => {
      if (event.key === "ArrowLeft" || event.key === "ArrowRight" || event.key === "Home" || event.key === "End") {
        event.preventDefault?.();
        onKey(event.key);
      }
    },
  } : {};

  return (
    <View
      style={{ width, height, overflow: "hidden", backgroundColor: stageBg }}
      testID={testID}
      accessibilityRole="adjustable"
      accessibilityLabel={`${leftLabel} versus ${rightLabel}`}
      accessibilityValue={{ min: 0, max: 100, now: Math.round(split) }}
      {...pan.panHandlers}
      {...(webKeys as object)}
      {...(Platform.OS === "web" ? webClass("sp-compare-slider") : {})}
    >
      {right ? <Image source={{ uri: right }} style={img} resizeMode="contain" /> : null}
      <View style={{ position: "absolute", left: 0, top: 0, width: x, height, overflow: "hidden" }} testID="live-compare-left">
        {left ? <Image source={{ uri: left }} style={img} resizeMode="contain" /> : null}
      </View>
      <View
        style={[st.line, { left: x, height, backgroundColor: line }]}
        testID="live-compare-handle"
        {...(Platform.OS === "web" ? webClass("sp-compare-line") : {})}
      />
      <View
        style={[st.handle, {
          left: x - handle / 2, top: height / 2 - handle / 2, width: handle, height: handle, borderRadius: handle / 2,
          backgroundColor: handleBg, borderWidth: active ? 2 : 1, borderColor: active ? ring : hair,
        }]}
        {...(Platform.OS === "web" ? { ...webClass("sp-compare-handle"), dataSet: { active: active ? "1" : "0" } } : {})}
      />
      <View style={[st.tag, pill, { left: 12 }]} {...(Platform.OS === "web" ? webClass("sp-compare-pill") : {})}>
        <Text style={[st.tagText, { color: labelFg, fontFamily: SF }]} testID="live-compare-left-label">{leftLabel}</Text>
      </View>
      <View style={[st.tag, pill, { right: 12 }]} {...(Platform.OS === "web" ? webClass("sp-compare-pill") : {})}>
        <Text style={[st.tagText, { color: labelFg, fontFamily: SF }]} testID="live-compare-right-label">{rightLabel}</Text>
      </View>
    </View>
  );
}

export function LiveCompareToggle({ on, onPress, disabled }: { on: boolean; onPress: () => void; disabled?: boolean }) {
  const fg = compareToken(on ? "--sp-compare-toggle-on" : "--sp-compare-toggle-fg", on ? "#F2A65E" : "#F4F6FB");
  const bg = compareToken("--sp-compare-toggle-bg", "rgba(16,18,24,.58)");
  const hair = compareToken("--sp-compare-label-hair", "rgba(255,255,255,.10)");
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled}
      testID="live-stack-compare-toggle"
      accessibilityRole="switch"
      accessibilityState={{ checked: on, disabled: !!disabled }}
      accessibilityLabel="Compare"
      style={[st.toggle, { backgroundColor: bg, borderColor: on ? fg : hair, opacity: disabled ? 0.45 : 1 }]}
      {...(Platform.OS === "web" ? { ...webClass("sp-compare-toggle"), dataSet: { on: on ? "1" : "0" } } : {})}
    >
      <Text style={[st.toggleText, { color: fg, fontFamily: SF }]}>{on ? "Compare on" : "Compare"}</Text>
    </Pressable>
  );
}

const st = themedSheet(() => ({
  line: { position: "absolute", top: 0, width: 1 },
  handle: { position: "absolute", alignItems: "center", justifyContent: "center" },
  tag: { position: "absolute", top: 12 },
  tagText: { fontSize: 12, fontVariant: ["tabular-nums"], letterSpacing: -0.1 },
  toggle: { height: 26, borderRadius: 13, borderWidth: 1, paddingHorizontal: 11, justifyContent: "center" },
  toggleText: { fontSize: 12, fontVariant: ["tabular-nums"] },
}));
