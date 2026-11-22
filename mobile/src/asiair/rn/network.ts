// Wi-Fi name, phone IP, one-tap hotspot join, and Bonjour browse.
import NetInfo from "@react-native-community/netinfo";
import { Platform } from "react-native";

export type WifiInfo = { ssid: string | null; ipAddress: string | null; internet: boolean | null; type?: string | null; subnet?: string | null };

export async function wifiInfo(): Promise<WifiInfo> {
  const s = await NetInfo.fetch();
  const d: any = s.details ?? {};
  // iOS only reveals the SSID with the wifi-info entitlement + location permission;
  // without it we still probe 10.0.0.1, so a missing name is not fatal.
  return { ssid: s.type === "wifi" ? d.ssid ?? null : null, ipAddress: d.ipAddress ?? null, internet: s.isInternetReachable,
    type: Platform.OS === "web" ? null : s.type ?? null, subnet: d.subnet ?? null };
}

export function onInternetBack(cb: () => void): () => void {
  let was: boolean | null = null;
  return NetInfo.addEventListener((s) => {
    const now = !!s.isInternetReachable;
    if (now && was === false) cb();
    was = now;
  });
}

/**
 * Join the ASIAIR hotspot from inside the app (iOS NEHotspotConfiguration,
 * Android WifiNetworkSpecifier). Needs the dev build with the
 * HotspotConfiguration entitlement; falls back to "open Wi-Fi settings".
 */
export async function joinAsiairWifi(ssid: string | null, password: string | null): Promise<void> {
  const WifiManager = (await import("react-native-wifi-reborn")).default as any;
  if (Platform.OS === "ios") {
    if (ssid) await WifiManager.connectToProtectedSSID(ssid, password, false, false);
    else await WifiManager.connectToProtectedSSIDPrefix("ASIAIR_", password, false);
    return;
  }
  if (!ssid) throw new Error("Type the ASIAIR Wi-Fi name (it starts with ASIAIR_)");
  await WifiManager.connectToProtectedWifiSSID({ ssid, password, isWEP: false, isHidden: false, timeout: 20 });
}

/** Browse _smb._tcp for a few seconds. */
export async function browseSmb(timeoutMs: number): Promise<{ host: string; port?: number; name?: string }[]> {
  const Zeroconf = (await import("react-native-zeroconf")).default as any;
  const zc = new Zeroconf();
  const found: { host: string; port?: number; name?: string }[] = [];
  return new Promise((resolve) => {
    zc.on("resolved", (s: any) => {
      const host = s.ipv4?.[0] ?? s.addresses?.[0] ?? s.host;
      if (host) found.push({ host, port: s.port, name: s.name });
    });
    zc.on("error", () => {});
    try {
      zc.scan({ type: "smb", protocol: "tcp", domain: "local." });
    } catch {
      resolve(found);
      return;
    }
    setTimeout(() => {
      try { zc.stop(); zc.removeDeviceListeners?.(); } catch {}
      resolve(found);
    }, timeoutMs);
  });
}
