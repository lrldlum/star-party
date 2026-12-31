// Per-screen orientation. Connect, Me, and Community stay portrait; stacking stays landscape.
import { Platform } from "react-native";

import { isPortraitPath } from "./orientationPaths";
export { isPortraitPath } from "./orientationPaths";

async function lock(kind: "PORTRAIT" | "LANDSCAPE"): Promise<void> {
  if (Platform.OS === "web") return;
  try {
    const ScreenOrientation = require("expo-screen-orientation") as {
      lockAsync(lock: number): Promise<void>;
      OrientationLock: { PORTRAIT: number; LANDSCAPE: number };
    };
    await ScreenOrientation.lockAsync(ScreenOrientation.OrientationLock[kind]);
  } catch { /* Expo Go / tests may omit the native module */ }
}

export async function lockLandscape(): Promise<void> {
  await lock("LANDSCAPE");
}

export async function lockPortrait(): Promise<void> {
  await lock("PORTRAIT");
}

export async function lockForPath(path: string): Promise<void> {
  if (isPortraitPath(path)) await lockPortrait();
  else await lockLandscape();
}
