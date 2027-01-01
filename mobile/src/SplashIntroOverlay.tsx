// Landscape splash overlay: first launch, 30+ minute idle resume, and post-sign-out replay.
import { useEventListener } from "expo";
import { useVideoPlayer, VideoView } from "expo-video";
import * as SplashScreen from "expo-splash-screen";
import { useCallback, useEffect, useRef, useState } from "react";
import { Animated, AppState, Pressable, StyleSheet, Text, View, type AppStateStatus } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { isDesktopHostShell } from "./hosting";
import {
  SPLASH_ACTIVE_TICK_MS, SPLASH_FADE_MS, SPLASH_TIMEOUT_MS, beginSplashFade, finishSplashIntro,
  readSplashAfterSignOut, readSplashReplayState, shouldReplaySplash, splashStores, startSplashIntro,
  subscribeSplashSignIn, writeSplashAfterSignOut, writeSplashLastActive, writeSplashSeen,
  type SplashDismissReason, type SplashIntroState,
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
      player.currentTime = 0;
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
  const [playId, setPlayId] = useState(0);
  const [state, setState] = useState<SplashIntroState>(() => startSplashIntro(false));
  const fading = useRef(false);
  const visibleRef = useRef(false);
  const deciding = useRef(false);
  const opacity = useRef(new Animated.Value(1)).current;
  const fadeRef = useRef<Animated.CompositeAnimation | null>(null);
  const appState = useRef<AppStateStatus>((AppState.currentState ?? "active") as AppStateStatus);

  const persistPlayback = useCallback(() => {
    const stores = splashStores();
    void writeSplashSeen(stores);
    void writeSplashAfterSignOut(stores, false);
    void writeSplashLastActive(stores, Date.now());
    hideNativeSplash();
  }, []);

  const dismiss = useCallback((reason: SplashDismissReason) => {
    setState((current) => beginSplashFade(current, reason));
  }, []);

  const showSplash = useCallback(() => {
    if (visibleRef.current) return;
    visibleRef.current = true;
    fading.current = false;
    opacity.setValue(1);
    setPlayId((id) => id + 1);
    setState(startSplashIntro(false));
  }, [opacity]);

  const evaluateReplay = useCallback(async (cold: boolean) => {
    if (isDesktopHostShell()) {
      visibleRef.current = false;
      setState(startSplashIntro(true));
      setReady(true);
      hideNativeSplash();
      return;
    }
    if (deciding.current || visibleRef.current) return;
    deciding.current = true;
    try {
      const stores = splashStores();
      const snapshot = await readSplashReplayState(stores);
      if (shouldReplaySplash(snapshot)) {
        showSplash();
      } else {
        visibleRef.current = false;
        setState(startSplashIntro(true));
        hideNativeSplash();
        void writeSplashLastActive(stores, Date.now());
      }
      setReady(true);
    } catch {
      if (cold) showSplash();
      setReady(true);
      hideNativeSplash();
    } finally {
      deciding.current = false;
    }
  }, [showSplash]);

  useEffect(() => {
    void evaluateReplay(true);
    const failSafe = setTimeout(() => {
      setReady(true);
      hideNativeSplash();
    }, 2500);
    return () => clearTimeout(failSafe);
  }, [evaluateReplay]);

  useEffect(() => {
    const stores = splashStores();
    const tick = () => {
      if (AppState.currentState === "active" && !visibleRef.current) {
        void writeSplashLastActive(stores, Date.now());
      }
    };
    const interval = setInterval(tick, SPLASH_ACTIVE_TICK_MS);
    const sub = AppState.addEventListener("change", (next) => {
      const prev = appState.current;
      appState.current = next;
      if (next === "background" || next === "inactive") {
        void writeSplashLastActive(stores, Date.now());
        return;
      }
      if (next === "active" && prev !== "active") {
        void evaluateReplay(false);
      }
    });
    return () => {
      clearInterval(interval);
      sub.remove();
    };
  }, [evaluateReplay]);

  useEffect(() => subscribeSplashSignIn(() => {
    void readSplashAfterSignOut(splashStores()).then((pending) => {
      if (pending) showSplash();
    }).catch(() => {});
  }), [showSplash]);

  useEffect(() => {
    if (!state.fading || fading.current) return;
    fading.current = true;
    persistPlayback();
    fadeRef.current = Animated.timing(opacity, { toValue: 0, duration: SPLASH_FADE_MS, useNativeDriver: true });
    fadeRef.current.start(() => {
      visibleRef.current = false;
      setState((current) => finishSplashIntro(current));
    });
  }, [state.fading, opacity, persistPlayback]);

  useEffect(() => () => { fadeRef.current?.stop(); }, []);

  if (!ready) {
    return <View style={[FILL, { backgroundColor: "#000000", zIndex: 100 }]} testID="splash-intro-boot" pointerEvents="auto" />;
  }
  if (!state.visible) return null;

  return (
    <Animated.View style={[FILL, { backgroundColor: "#000000", zIndex: 100, opacity }]} testID="splash-intro" pointerEvents="auto">
      <SplashIntroPlayer key={playId} onDismiss={dismiss} paused={state.fading} />
    </Animated.View>
  );
}
