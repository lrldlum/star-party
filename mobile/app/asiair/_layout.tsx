import { HEADER_RIGHT_INSET } from "../../src/safeArea";
import { Stack } from "expo-router";
import { View } from "react-native";
import { BackButton, backFallback } from "../../src/BackButton";
import { ReconnectChip } from "../../src/ReconnectBanner";
import { NightModeToggle } from "../../src/NightMode";
import { colors, font } from "../../src/theme";
import { isDesktopHostShell } from "../../src/hosting";

// Nested ASIAIR stack. Its header Back uses the shared helper: it pops when there is history (also out of
// the flow to the screen that opened it) and otherwise replaces to a parent. Uploads keep running either way.
export default function AsiairLayout() {
  return (
    <Stack
      screenOptions={({ route }) => ({
        headerStyle: { backgroundColor: colors.bg },
        headerTintColor: colors.ink,
        headerTitleStyle: { fontFamily: font.b, fontSize: 17 },
        headerRight: () => (
          <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
            <NightModeToggle compact />
            <ReconnectChip />
          </View>
        ),
        headerRightContainerStyle: { paddingRight: HEADER_RIGHT_INSET },
        headerShadowVisible: false,
        contentStyle: { backgroundColor: colors.bg },
        gestureEnabled: true,
        headerBackVisible: false,
        headerLeft: () => <BackButton fallback={backFallback(route.name, route.params as Record<string, unknown> | undefined)} />,
      })}
    >
      <Stack.Screen name="index" options={{ title: "Collect images from rig", headerShown: !isDesktopHostShell() }} />
      <Stack.Screen name="subs" options={{ title: "Subs" }} />
      <Stack.Screen name="transfer" options={{ title: "Upload progress" }} />
    </Stack>
  );
}
