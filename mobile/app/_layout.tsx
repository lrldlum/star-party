// Root stack: real headers with Back on every screen, and the upload strip docked below the stack
// so an upload keeps showing (and keeps running in the ASIAIR controller) without overlapping screen content.
// v5: Inter (static, OFL 1.1) loaded with expo-font; GestureHandlerRootView for the UI-thread Live View gestures.
// Native waits for the fonts (max 2.5 s, never on an error) so there is no flash; web never blocks on them.
import { useFonts } from "expo-font";
import { Stack, usePathname } from "expo-router";
import * as SplashScreen from "expo-splash-screen";
import { useEffect, useState } from "react";
import { Platform, View } from "react-native";
import { GestureHandlerRootView } from "react-native-gesture-handler";
import { SafeAreaProvider } from "react-native-safe-area-context";
import { getServer, setServer, isSameOriginWeb, getToken } from "../src/api";
import { BackButton, ROOT_ROUTES, backFallback } from "../src/BackButton";
import { diag } from "../src/diag";
import { ReconnectChip } from "../src/ReconnectBanner";
import { launchServerCheck } from "../src/serverConfig";
import { isDesktopHostShell } from "../src/hosting";
import { PhoneTabBar, usePhoneInsets } from "../src/PhoneTabBar";
import { StarboardNav } from "../src/Starboard";
import { colors, font } from "../src/theme";
import { UploadBanner } from "../src/UploadBanner";
import { UploadKeepAwake, UploadPauseBanner } from "../src/UploadPauseBanner";
import { HEADER_RIGHT_INSET } from "../src/safeArea";
import { NightModeProvider, useNightMode } from "../src/NightMode";
import { NIGHT_CSS, applyNightClass, readNightPref, webStore } from "../src/nightTheme";
import { AppearanceProvider, AppearanceToggle, useAppearance } from "../src/Appearance";
import { AppearanceStatusBar } from "../src/AppearanceStatusBar";
import { applyAppearanceDom, chromeColors, readAppearancePref, resolveAppearance } from "../src/appearancePref";
import { applyPhoneAppearance } from "../src/phoneTokens";
import { applyResolvedPalette } from "../src/theme";
import { registerPushNotifications } from "../src/pushNotifications";
import { lockForPath } from "../src/landscapeLock";
import { ConnectTabBar, isConnectShellPath } from "../src/ConnectTabBar";
import { SplashIntroOverlay } from "../src/SplashIntroOverlay";
import { RootErrorBoundary } from "../src/RootErrorBoundary";

void SplashScreen.preventAutoHideAsync().catch(() => {});

const INTER_FONTS = {
  "Inter-Regular": require("../assets/fonts/Inter-Regular.ttf"),
  "Inter-Medium": require("../assets/fonts/Inter-Medium.ttf"),
  "Inter-SemiBold": require("../assets/fonts/Inter-SemiBold.ttf"),
  "Inter-Bold": require("../assets/fonts/Inter-Bold.ttf"),
  "Inter-ExtraBold": require("../assets/fonts/Inter-ExtraBold.ttf"),
};

export default function RootLayout() {
  const [fontsLoaded, fontError] = useFonts(INTER_FONTS);
  const [fontWaitOver, setFontWaitOver] = useState(Platform.OS === "web");
  useEffect(() => {
    const t = setTimeout(() => setFontWaitOver(true), 2500);
    return () => clearTimeout(t);
  }, []);
  useEffect(() => {
    // On launch: if the saved server no longer answers, switch to the one the stable config file names.
    // Served by the backend itself (unified web): nothing to hop to.
    if (!isSameOriginWeb()) void getServer().then((s) => launchServerCheck(s, setServer, { onEvent: (st, f) => diag(st, f) })).catch(() => {});
    void getToken().then((token) => { if (token) void registerPushNotifications(); }).catch(() => {});
    if (Platform.OS === "web") {
      try {
        const doc = (globalThis as any).document;
        doc.body.style.backgroundColor = colors.bg;
        doc.body.style.fontFamily = "Inter-Regular, Inter, -apple-system, system-ui, sans-serif";
        if (!doc.getElementById("sp-night-style")) {
          const style = doc.createElement("style");
          style.id = "sp-night-style";
          style.textContent = NIGHT_CSS;
          doc.head.appendChild(style);
        }
        applyNightClass(doc.documentElement, readNightPref(webStore()));
        const pref = readAppearancePref(webStore());
        const night = readNightPref(webStore());
        let system: "light" | "dark" = "dark";
        try { system = window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark"; } catch { /* no media */ }
        const resolved = resolveAppearance(pref, system, night);
        applyAppearanceDom(doc.documentElement, pref, resolved);
        applyResolvedPalette(resolved);
        applyPhoneAppearance(resolved);
        if (!doc.getElementById("sp-light-overrides")) {
          const link = doc.createElement("link");
          link.id = "sp-light-overrides";
          link.rel = "stylesheet";
          link.href = "/static/starboard/light_overrides.css";
          doc.head.appendChild(link);
        }
        // No global keyboard shortcuts: typing only ever types. Night mode is the one-tap header switch.
      } catch { /* no DOM */ }
    }
  }, []);
  useEffect(() => {
    if (!fontsLoaded && !fontError && !fontWaitOver) return;
    try { SplashScreen.hide(); } catch { /* web / already hidden */ }
    void SplashScreen.hideAsync().catch(() => {});
  }, [fontsLoaded, fontError, fontWaitOver]);
  if (!fontsLoaded && !fontError && !fontWaitOver) return null;
  return (
    <GestureHandlerRootView style={{ flex: 1, height: "100%", minHeight: 0 }}>
    <SafeAreaProvider style={{ flex: 1, height: "100%", minHeight: 0 }}>
    <NightModeProvider>
      <AppearanceProvider>
        <RootErrorBoundary>
        <View style={{ flex: 1, height: "100%", minHeight: 0 }}>
          <ThemedApp />
          <SplashIntroOverlay />
        </View>
        </RootErrorBoundary>
      </AppearanceProvider>
    </NightModeProvider>
    </SafeAreaProvider>
    </GestureHandlerRootView>
  );
}

function ThemedApp() {
  const { night } = useNightMode();
  const { resolved } = useAppearance();
  const chrome = chromeColors(resolved);
  const canvas = chrome.background;
  const path = usePathname() || "";
  const ins = usePhoneInsets();
  const live = /^\/party\/\d+/.test(path);
  const connectShell = isConnectShellPath(path);
  useEffect(() => { void lockForPath(path); }, [path]);
  return (
    <>
      <AppearanceStatusBar />
      {isDesktopHostShell() && <StarboardNav />}
      <View style={{ flex: 1, minHeight: 0, height: "100%", backgroundColor: canvas, flexDirection: connectShell ? "column" : "row" }} testID="phone-landscape-shell">
        {connectShell ? null : <PhoneTabBar />}
        <View style={{ flex: 1, minHeight: 0, minWidth: 0, paddingRight: live || isDesktopHostShell() ? 0 : ins.right }} testID="phone-main-content">
        <View style={{ flex: 1, overflow: "hidden" }}>
        <Stack
          screenOptions={({ route }) => ({
            headerStyle: { backgroundColor: chrome.background },
            headerTintColor: chrome.ink,
            headerTitleStyle: { fontFamily: font.b, fontSize: 15, color: chrome.ink },
            headerShadowVisible: false,
            contentStyle: { backgroundColor: chrome.background },
            // Every non-root screen: a Back that works even without history, plus iOS swipe-back.
            gestureEnabled: !ROOT_ROUTES.has(route.name),
            headerBackVisible: false,
            headerLeft: ROOT_ROUTES.has(route.name) ? () => null : () => <BackButton fallback={backFallback(route.name, route.params as Record<string, unknown> | undefined)} />,
            // "Reconnecting…" sits on the right of the header: it can never touch Back (QA: it used to collide).
            headerRight: () => (
              <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
                <AppearanceToggle compact />
                <ReconnectChip />
              </View>
            ),
            // CDS 75b2656 must-fix 2: 12 pt right inset, so the 36 pt avatar ends at x = 378 on 390 (SPEC header avatar).
            headerRightContainerStyle: { paddingRight: HEADER_RIGHT_INSET },
          })}
        >
          <Stack.Screen name="index" options={{ headerShown: false, title: "Welcome" }} />
          <Stack.Screen name="connect" options={{ headerShown: false, title: "Connect" }} />
          <Stack.Screen name="me" options={{ headerShown: false, title: "Me" }} />
          <Stack.Screen name="community/index" options={{ headerShown: false, title: "Community" }} />
          <Stack.Screen name="community/[id]" options={{ headerShown: false, title: "Post" }} />
          <Stack.Screen name="(tabs)/tonight" options={{ title: "Tonight", headerShown: false }} />
          <Stack.Screen name="(tabs)/capture" options={{ title: "Capture" }} />
          <Stack.Screen name="signup" options={{ title: "Create account", headerShown: false }} />
          <Stack.Screen name="login" options={{ title: "Sign in", headerShown: false }} />
          <Stack.Screen name="onboarding" options={{ title: "Set up your rig", headerShown: false }} />
          <Stack.Screen name="settings" options={{ headerShown: false }} />
          <Stack.Screen name="fields" options={{ title: "Fields", headerShown: !isDesktopHostShell() }} />
          <Stack.Screen name="party/index" options={{ title: "Star Parties", headerShown: false }} />
          <Stack.Screen name="party/create" options={{ title: "Create a party", headerShown: !isDesktopHostShell() }} />
          <Stack.Screen name="party/host" options={{ title: "I want to be a host", headerShown: !isDesktopHostShell() }} />
          <Stack.Screen name="party/vote" options={{ title: "Vote", headerShown: !isDesktopHostShell() }} />
          <Stack.Screen name="party/settings" options={{ title: "Party settings" }} />
          <Stack.Screen name="party/[id]" options={{ headerShown: false, gestureEnabled: true, fullScreenGestureEnabled: true }} />
          <Stack.Screen name="profile/index" options={{ title: "Profile" }} />
          <Stack.Screen name="profile/rig" options={{ title: "Rig" }} />
          <Stack.Screen name="asiair" options={{ headerShown: false }} />
          <Stack.Screen name="+not-found" options={{ title: "Not found" }} />
          <Stack.Screen name="master" options={{ title: "Master" }} />
          <Stack.Screen name="sky" options={{ title: "Sky view", headerShown: !isDesktopHostShell() }} />
          <Stack.Screen name="sky-checker" options={{ title: "Sky Checker" }} />
          <Stack.Screen name="library" options={{ title: "Library", headerShown: false }} />
          <Stack.Screen name="calibration" options={{ title: "Calibration", headerShown: false }} />
          <Stack.Screen name="party/join" options={{ title: "Join a party", headerShown: !isDesktopHostShell() }} />
          <Stack.Screen name="party/masters" options={{ title: "Masters" }} />
          <Stack.Screen name="party/compare" options={{ title: "Compare masters" }} />
          <Stack.Screen name="party/leaderboard" options={{ title: "Leaderboard" }} />
          <Stack.Screen name="party/score" options={{ title: "Score" }} />
        </Stack>
        </View>
        <UploadBanner />
        <UploadPauseBanner />
        <UploadKeepAwake />
        </View>
        {connectShell ? <ConnectTabBar /> : null}
      </View>
    </>
  );
}
