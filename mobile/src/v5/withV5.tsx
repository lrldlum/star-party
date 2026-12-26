// Wraps a backed screen in the v5 frame (Phase 1B): baked-scrim background art behind the screen, and the left /
// right safe-area insets (QA P2-M3: rotation is unlocked app-wide, so in landscape nothing may run under the notch /
// Dynamic Island). Header-less screens also pad the top inset.
import { Image as ExpoImage } from "expo-image";
import type { ComponentType } from "react";
import { StyleSheet, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { colors } from "../theme";
import { bg } from "./art";
import { useNightMode } from "../NightMode";
import { useAppearance } from "../Appearance";
import { themedSheet } from "../themedStyles";

export function withV5<P extends object>(C: ComponentType<P>, opts: { art?: keyof typeof bg; top?: boolean } = {}) {
  function V5Frame(props: P) {
    const ins = useSafeAreaInsets();
    const { night } = useNightMode();
    const { resolved } = useAppearance();
    const canvas = night ? "#000000" : resolved === "light" ? "#FFFFFF" : colors.bg;
    return (
      <View style={[st.root, { backgroundColor: canvas }]}>
        {resolved === "light" && !night ? null : <ExpoImage source={bg[opts.art ?? "app"]} contentFit="cover" style={[StyleSheet.absoluteFill, { opacity: night ? 0.08 : 0.22 }]} pointerEvents="none" />}
        <View style={[st.body, { paddingLeft: ins.left, paddingRight: ins.right, paddingTop: opts.top ? ins.top : 0 }]} testID="v5-frame">
          <C {...props} />
        </View>
      </View>
    );
  }
  V5Frame.displayName = `V5(${C.displayName || C.name || "Screen"})`;
  return V5Frame;
}

const st = themedSheet(() => ({
  root: { flex: 1, backgroundColor: colors.bg },
  body: { flex: 1 },
}));
