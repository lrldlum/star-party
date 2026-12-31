import { ECOSYSTEMS } from "./ecosystems";

export type ConnectDevice = {
  id: string;
  name: string;
  subtitle: string;
  art: "asiair" | "nas" | "seestar" | "scope" | "laptop";
  ecosystemId?: string;
};

export const LAST_DEVICE_KEY = "sp-last-connect-device";

export const CONNECT_DEVICES: ConnectDevice[] = [
  { id: "asiair", name: "ASIAIR", subtitle: "Read-only SMB share from the astro computer", art: "asiair", ecosystemId: "asiair" },
  { id: "smb", name: "Network share", subtitle: "Samba / SMB folder on the local network", art: "nas" },
  { id: "seestar", name: "Seestar S50 / S30", subtitle: "Individual Light_*.fit subs, never the on-device stack", art: "seestar", ecosystemId: "seestar" },
  ...ECOSYSTEMS.filter((item) => !["asiair", "seestar"].includes(item.id)).map((item) => ({
    id: item.id,
    name: item.short,
    subtitle: item.setup_prompt,
    art: (item.adapter === "folder" ? "laptop" : "scope") as ConnectDevice["art"],
    ecosystemId: item.id,
  })),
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
  } catch { /* private mode */ }
  return CONNECT_DEVICES[0].id;
}

export function writeLastDevice(id: string, store?: { setItem(key: string, value: string): void } | null): void {
  try {
    store?.setItem(LAST_DEVICE_KEY, id);
    (globalThis as { localStorage?: { setItem(key: string, value: string): void } }).localStorage?.setItem(LAST_DEVICE_KEY, id);
  } catch { /* private mode */ }
}
