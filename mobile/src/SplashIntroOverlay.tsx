// First-launch landscape splash: full-bleed muted video, tap/Skip to dismiss, fade into the app.
import { useEventListener } from "expo";
import { useVideoPlayer, VideoView } from "expo-video";
import * as SplashScreen from "expo-splash-screen";
import { useCallback, useEffect, useRef, useState } from "react";
import { Animated, Platform, Pressable, StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { isDesktopHostShell } from "./hosting";
import {
  SPLASH_FADE_MS, SPLASH_TIMEOUT_MS, beginSplashFade, finishSplashIntro, nativeSplashStore,
  readSplashSeen, startSplashIntro, webSplashStore, writeSplashSeen, type SplashDismissReason, type SplashIntroState,
} from "./splashIntro";

const SPLASH_VIDEO = require("../assets/splash-intro.mp4");
const FILL = { position: "absolute" as const, top: 0, right: 0, bottom: 0, left: 0 };

function hideNativeSplash() {
  try { SplashScreen.hide(); } catch { /* web / already hidden */ }
  void SplashScreen.hideAsync().catch(() => {});
}

function SplashIntroPlayer({ onDismiss, paused }: { onDismiss: (reason: SplashDismissReason) => void; paused: boolean }) {
  const insets = useSafeAreaInsets();
  const player = useVideoPlayer(SPLASH_VIDEO, (instance) => {
    instance.loop = false;
    instance.muted = true;
    instance.volume = 0;
    instance.audioMixingMode = "mixWithOthers";
  });

  useEffect(() => {
    if (paused) {
      try { player.pause(); } catch { /* already stopped */ }
      return;
    }
    try {
      player.muted = true;
      player.volume = 0;
      player.audioMixingMode = "mixWithOthers";
      player.play();
    } catch {
      onDismiss("error");
    }
    hideNativeSplash();
    const timer = setTimeout(() => onDismiss("timeout"), SPLASH_TIMEOUT_MS);
    return () => {
      clearTimeout(timer);
      try { player.pause(); } catch { /* unmount cleanup */ }
    };
  }, [player, onDismiss, paused]);

  useEventListener(player, "playToEnd", () => onDismiss("complete"));
  useEventListener(player, "statusChange", ({ status }) => {
    if (status === "error") onDismiss("error");
  });

  return (
    <>
      <Pressable style={StyleSheet.absoluteFill} onPress={() => onDismiss("skip")} accessibilityRole="button" accessibilityLabel="Skip intro" testID="splash-intro-tap">
        <VideoView
          player={player}
          style={StyleSheet.absoluteFill}
          contentFit="cover"
          nativeControls={false}
          allowsPictureInPicture={false}
          testID="splash-intro-video"
        />
      </Pressable>
      <Pressable
        onPress={() => onDismiss("skip")}
        style={{
          position: "absolute",
          right: Math.max(12, insets.right + 8),
          bottom: Math.max(12, insets.bottom + 8),
          minHeight: 28,
          paddingHorizontal: 12,
          borderRadius: 14,
          backgroundColor: "rgba(0,0,0,0.38)",
          borderWidth: StyleSheet.hairlineWidth,
          borderColor: "rgba(255,255,255,0.28)",
          alignItems: "center",
          justifyContent: "center",
        }}
        accessibilityRole="button"
        accessibilityLabel="Skip"
        testID="splash-intro-skip"
      >
        <Text style={{ color: "rgba(255,255,255,0.88)", fontSize: 12, fontWeight: "600" }}>Skip</Text>
      </Pressable>
    </>
  );
}

export function SplashIntroOverlay() {
  const [ready, setReady] = useState(false);
  const [state, setState] = useState<SplashIntroState>(() => startSplashIntro(false));
  const fading = useRef(false);
  const opacity = useRef(new Animated.Value(1)).current;
  const fadeRef = useRef<Animated.CompositeAnimation | null>(null);

  const persistAndHideNative = useCallback(() => {
    void writeSplashSeen([nativeSplashStore(), webSplashStore()]);
    hideNativeSplash();
  }, []);

  const dismiss = useCallback((reason: SplashDismissReason) => {
    setState((current) => beginSplashFade(current, reason));
  }, []);

  useEffect(() => {
    let alive = true;
    if (isDesktopHostShell()) {
      setState(startSplashIntro(true));
      setReady(true);
      hideNativeSplash();
      return;
    }
    void readSplashSeen([
      Platform.OS === "web" ? webSplashStore() : nativeSplashStore(),
      webSplashStore(),
    ]).then((seen) => {
      if (!alive) return;
      setState(startSplashIntro(seen));
      setReady(true);
      if (seen) hideNativeSplash();
    }).catch(() => {
      if (!alive) return;
      setState(startSplashIntro(false));
      setReady(true);
    });
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    if (!state.fading || fading.current) return;
    fading.current = true;
    persistAndHideNative();
    fadeRef.current = Animated.timing(opacity, { toValue: 0, duration: SPLASH_FADE_MS, useNativeDriver: true });
    fadeRef.current.start(() => {
      setState((current) => finishSplashIntro(current));
    });
  }, [state.fading, opacity, persistAndHideNative]);

  useEffect(() => () => { fadeRef.current?.stop(); }, []);

  if (!ready) {
    return <View style={[FILL, { backgroundColor: "#000000", zIndex: 100 }]} testID="splash-intro-boot" pointerEvents="auto" />;
  }
  if (!state.visible) return null;

  return (
    <Animated.View style={[FILL, { backgroundColor: "#000000", zIndex: 100, opacity }]} testID="splash-intro" pointerEvents="auto">
      <SplashIntroPlayer onDismiss={dismiss} paused={state.fading} />
    </Animated.View>
  );
}
