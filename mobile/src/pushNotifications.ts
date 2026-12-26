/** Register an Expo push token. Web and unsupported environments no-op. */
import { Platform } from "react-native";
import { api, getToken } from "./api";
import { pushSupported } from "./pushSupport";

export { pushSupported };

export type PushAdapter = {
  platform: string;
  getPermission: () => Promise<string>;
  requestPermission: () => Promise<string>;
  getExpoToken: () => Promise<string | null>;
};

async function nativeAdapter(): Promise<PushAdapter | null> {
  if (!pushSupported(Platform.OS)) return null;
  try {
    const Notifications = await import("expo-notifications");
    return {
      platform: Platform.OS,
      getPermission: async () => (await Notifications.getPermissionsAsync()).status,
      requestPermission: async () => (await Notifications.requestPermissionsAsync()).status,
      getExpoToken: async () => {
        const projectId = (await import("expo-constants")).default.easConfig?.projectId
          ?? (await import("expo-constants")).default.expoConfig?.extra?.eas?.projectId;
        const token = await Notifications.getExpoPushTokenAsync(projectId ? { projectId } : undefined);
        return token?.data ?? null;
      },
    };
  } catch {
    return null;
  }
}

export async function registerPushNotifications(adapter?: PushAdapter | null): Promise<{ registered: boolean; reason?: string }> {
  const device = adapter === undefined ? await nativeAdapter() : adapter;
  if (!device || !pushSupported(device.platform)) return { registered: false, reason: "unsupported" };
  if (device.platform === "web") return { registered: false, reason: "unsupported" };
  const auth = await getToken();
  if (!auth) return { registered: false, reason: "signed-out" };
  try {
    let status = await device.getPermission();
    if (status !== "granted") status = await device.requestPermission();
    if (status !== "granted") return { registered: false, reason: "denied" };
    const token = await device.getExpoToken();
    if (!token) return { registered: false, reason: "no-token" };
    await api("/api/push-tokens", { method: "POST", body: JSON.stringify({ token, platform: device.platform }) });
    return { registered: true };
  } catch {
    return { registered: false, reason: "offline" };
  }
}
