export type ConnectDevice = {
  id: string;
  name: string;
  subtitle: string;
  art: "asiair" | "nas" | "seestar" | "camera";
  ecosystemId?: string;
};

export const LAST_DEVICE_KEY = "sp-last-connect-device";

export const OTHER_SOURCES = [
  "StellaVita", "StellarMate", "N.I.N.A.", "APT", "EAGLE / PLAY", "KStars / Ekos", "INDIGO", "SharpCap",
];

export const CONNECT_DEVICES: ConnectDevice[] = [
  { id: "asiair", name: "ASIAIR", subtitle: "Read-only share from the astro computer", art: "asiair", ecosystemId: "asiair" },
  { id: "smb", name: "Network share", subtitle: "Samba / SMB folder on the local network", art: "nas" },
  { id: "seestar", name: "Seestar", subtitle: "S50 and S30 individual light frames", art: "seestar", ecosystemId: "seestar" },
  { id: "other", name: "Other / folder", subtitle: "N.I.N.A., APT, StellarMate, and other capture folders", art: "camera" },
];

export function deviceIndex(id: string | null | undefined): number {
  const index = CONNECT_DEVICES.findIndex((item) => item.id === id);
  return index >= 0 ? index : 0;
}

export function readLastDevice(store?: { getItem(key: string): string | null } | null): string {
  try {
    const raw = store?.getItem(LAST_DEVICE_KEY)
      ?? (globalThis as { localStorage?: { getItem(key: string): string | null } }).localStorage?.getItem(LAST_DEVICE_KEY);
    if (raw && CONNECT_DEVICES.some((item) => item.id === raw)) return raw;
    if (raw) return "other";
  } catch { /* private mode */ }
  return CONNECT_DEVICES[0].id;
}

export function writeLastDevice(id: string, store?: { setItem(key: string, value: string): void } | null): void {
  try {
    store?.setItem(LAST_DEVICE_KEY, id);
    (globalThis as { localStorage?: { setItem(key: string, value: string): void } }).localStorage?.setItem(LAST_DEVICE_KEY, id);
  } catch { /* private mode */ }
}
