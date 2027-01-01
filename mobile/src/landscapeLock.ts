// Per-screen orientation. Connect, Me, and Community stay portrait; stacking stays landscape.
// Requests are serialized, skipped when the lock is already current, and never throw.
import { Platform } from "react-native";

import { createOrientationQueue, type OrientationKind } from "./orientationQueue";
import { isPortraitPath } from "./orientationPaths";
export { isPortraitPath } from "./orientationPaths";

type Locker = (kind: OrientationKind) => Promise<void>;

let locker: Locker | null = null;

async function nativeLock(kind: OrientationKind): Promise<void> {
  if (Platform.OS === "web") return;
  const ScreenOrientation = require("expo-screen-orientation") as {
    lockAsync(lock: number): Promise<void>;
    OrientationLock: { PORTRAIT: number; LANDSCAPE: number };
  };
  await ScreenOrientation.lockAsync(ScreenOrientation.OrientationLock[kind]);
}

const queue = createOrientationQueue(async (kind) => {
  await (locker ?? nativeLock)(kind);
});

export async function lockLandscape(): Promise<void> {
  await queue.request("LANDSCAPE");
}

export async function lockPortrait(): Promise<void> {
  await queue.request("PORTRAIT");
}

export async function lockForPath(path: string): Promise<void> {
  if (isPortraitPath(path)) await lockPortrait();
  else await lockLandscape();
}

/** Tests. */
export function _resetOrientationLock(): void {
  queue.reset();
  locker = null;
}

export function _setOrientationLocker(next: Locker | null): void {
  locker = next;
}

export function _currentOrientationLock(): OrientationKind | null {
  return queue.current();
}
