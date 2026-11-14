import { Stack } from "expo-router";
import { colors } from "../../src/theme";

export default function AsiairLayout() {
  return (
    <Stack
      screenOptions={{
        headerStyle: { backgroundColor: colors.bg },
        headerTintColor: colors.ink,
        headerShadowVisible: false,
        contentStyle: { backgroundColor: colors.bg },
      }}
    >
      <Stack.Screen name="index" options={{ title: "Connect ASIAIR" }} />
      <Stack.Screen name="subs" options={{ title: "Subs" }} />
      <Stack.Screen name="transfer" options={{ title: "Transfers" }} />
    </Stack>
  );
}
