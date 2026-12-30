// Landscape-only lock for iPhone and Android. Web ignores native orientation APIs.
import { Platform } from "react-native";

export async function lockLandscape(): Promise<void> {
  if (Platform.OS === "web") return;
  try {
    const ScreenOrientation = require("expo-screen-orientation") as {
      lockAsync(lock: number): Promise<void>;
      OrientationLock: { LANDSCAPE: number };
    };
    await ScreenOrientation.lockAsync(ScreenOrientation.OrientationLock.LANDSCAPE);
  } catch { /* Expo Go / tests may omit the native module */ }
}
