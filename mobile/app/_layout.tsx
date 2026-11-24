// Root stack: real headers with Back on every screen, and the upload bar docked below the stack
// so an upload keeps showing (and keeps running in the ASIAIR controller) without overlapping screen content.
import { Stack } from "expo-router";
import { View } from "react-native";
import { SafeAreaProvider } from "react-native-safe-area-context";
import { BackButton, ROOT_ROUTES, backFallback } from "../src/BackButton";
import { UploadBanner } from "../src/UploadBanner";
import { ReconnectBanner } from "../src/ReconnectBanner";
import { colors } from "../src/theme";
import { useEffect } from "react";
import { getServer, setServer } from "../src/api";
import { diag } from "../src/diag";
import { launchServerCheck } from "../src/serverConfig";

export default function RootLayout() {
  useEffect(() => {
    // On launch: if the saved server no longer answers, switch to the one the stable config file names.
    void getServer().then((s) => launchServerCheck(s, setServer, { onEvent: (st, f) => diag(st, f) })).catch(() => {});
  }, []);
  return (
    <SafeAreaProvider>
      <View style={{ flex: 1, backgroundColor: colors.bg }}>
        <View style={{ flex: 1, overflow: "hidden" }}>
        <Stack
          screenOptions={({ route }) => ({
            headerStyle: { backgroundColor: colors.bg },
            headerTintColor: colors.ink,
            headerShadowVisible: false,
            contentStyle: { backgroundColor: colors.bg },
            // Every non-root screen: a Back that works even without history, plus iOS swipe-back.
            gestureEnabled: !ROOT_ROUTES.has(route.name),
            headerBackVisible: false,
            headerLeft: ROOT_ROUTES.has(route.name) ? () => null : () => <BackButton fallback={backFallback(route.name, route.params as Record<string, unknown> | undefined)} />,
          })}
        >
          <Stack.Screen name="index" options={{ headerShown: false }} />
          <Stack.Screen name="(tabs)/tonight" options={{ title: "Tonight" }} />
          <Stack.Screen name="(tabs)/capture" options={{ title: "Capture" }} />
          <Stack.Screen name="signup" options={{ title: "Create account" }} />
          <Stack.Screen name="login" options={{ title: "Log in" }} />
          <Stack.Screen name="party/index" options={{ title: "Star Parties" }} />
          <Stack.Screen name="party/vote" options={{ title: "Vote" }} />
          <Stack.Screen name="party/[id]" options={{ headerShown: false }} />
          <Stack.Screen name="profile/index" options={{ title: "Profile" }} />
          <Stack.Screen name="profile/rig" options={{ title: "Rig" }} />
          <Stack.Screen name="asiair" options={{ headerShown: false }} />
          <Stack.Screen name="+not-found" options={{ title: "Not found" }} />
          <Stack.Screen name="master" options={{ title: "Master" }} />
          <Stack.Screen name="sky" options={{ title: "Sky view" }} />
          <Stack.Screen name="library" options={{ title: "Library" }} />
          <Stack.Screen name="party/join" options={{ title: "Join a party" }} />
        </Stack>
        </View>
        <UploadBanner />
        <ReconnectBanner />
      </View>
    </SafeAreaProvider>
  );
}
