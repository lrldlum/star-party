/** Platforms that can receive Expo push notifications. Web is a no-op. */
export function pushSupported(platform: string): boolean {
  return platform === "ios" || platform === "android";
}
