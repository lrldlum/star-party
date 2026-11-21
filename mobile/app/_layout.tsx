// Root stack: real headers with Back on every screen, and the upload pill floating above all of them
// so an upload keeps showing (and keeps running in the ASIAIR controller) wherever the user goes.
import { Stack } from "expo-router";
import { View } from "react-native";
import { SafeAreaProvider } from "react-native-safe-area-context";
import { BackButton, ROOT_ROUTES, backFallback } from "../src/BackButton";
import { UploadBanner } from "../src/UploadBanner";
import { colors } from "../src/theme";

export default function RootLayout() {
  return (
    <SafeAreaProvider>
      <View style={{ flex: 1, backgroundColor: colors.bg }}>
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
          <Stack.Screen name="party/[id]" options={{ title: "Party" }} />
          <Stack.Screen name="profile/index" options={{ title: "Profile" }} />
          <Stack.Screen name="profile/rig" options={{ title: "Rig" }} />
          <Stack.Screen name="asiair" options={{ headerShown: false }} />
          <Stack.Screen name="+not-found" options={{ title: "Not found" }} />
          <Stack.Screen name="master" options={{ title: "Master" }} />
          <Stack.Screen name="sky" options={{ title: "Sky view" }} />
        </Stack>
        <UploadBanner />
      </View>
    </SafeAreaProvider>
  );
}
