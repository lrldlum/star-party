// Web / Mac Launcher network helpers. Avoids importing native Wi-Fi/Zeroconf
// modules on web and queries the local Mac Launcher's /api/mac-discover endpoint
// when available so Find ASIAIR finds real LAN ASIAIR devices automatically.

export type WifiInfo = {
  ssid: string | null;
  ipAddress: string | null;
  internet: boolean | null;
  type?: string | null;
  subnet?: string | null;
};

export async function wifiInfo(): Promise<WifiInfo> {
  const online = typeof navigator !== "undefined" ? navigator.onLine : true;
  return { ssid: null, ipAddress: null, internet: online, type: null, subnet: null };
}

export function onInternetBack(cb: () => void): () => void {
  const g: any = globalThis;
  if (typeof g.window?.addEventListener !== "function") return () => {};
  const handler = () => cb();
  g.window.addEventListener("online", handler);
  return () => g.window.removeEventListener("online", handler);
}

export async function joinAsiairWifi(_ssid: string | null, _password: string | null): Promise<void> {
  throw new Error("On Mac, join your ASIAIR or home Wi-Fi from the macOS Wi-Fi menu bar, then tap Find again.");
}

export async function browseSmb(timeoutMs: number): Promise<{ host: string; port?: number; name?: string }[]> {
  if (typeof fetch !== "function") return [];
  const ctrl = typeof AbortController !== "undefined" ? new AbortController() : undefined;
  const timer = setTimeout(() => ctrl?.abort(), Math.max(1500, timeoutMs));
  try {
    const r = await fetch("/api/mac-discover", { credentials: "omit", signal: ctrl?.signal });
    if (!r.ok) return [];
    const d = await r.json();
    if (!Array.isArray(d?.hosts)) return [];
    return d.hosts
      .filter((h: any) => h && typeof h.host === "string")
      .map((h: any) => ({ host: h.host, port: Number(h.port) || 445, name: h.name ? String(h.name) : undefined }));
  } catch {
    return [];
  } finally {
    clearTimeout(timer);
  }
}
