// The Windows desktop window talks to its own host for the ASIAIR (the host reads the ASIAIR over SMB).
// A browser cannot open SMB, so in the desktop window the Connect, drive and folder pickers use these
// host routes. Read-only on the ASIAIR: connect, status and folder listings only.
import { api } from "./api";

export function isDesktopWindow(g: any = globalThis): boolean {
  return !!g?.window?.__STARPARTY_DESKTOP__;
}

export type HostDrive = { id: "onboard" | "usb" | "sd"; label: string; share: string };
export type HostAsiair = {
  state: string;
  address: string | null;
  share: string | null;
  shares: string[];
  drives: HostDrive[];
  last_error: string | null;
  frames_pulled: number;
};

export const hostAsiairStatus = (): Promise<HostAsiair> => api("/host/api/asiair");
export const hostAsiairConnect = (manualHost?: string): Promise<HostAsiair> =>
  api("/host/api/asiair/connect", { method: "POST", body: JSON.stringify(manualHost ? { manual_host: manualHost } : {}) });
export const hostAsiairDisconnect = (): Promise<HostAsiair> => api("/host/api/asiair/disconnect", { method: "POST" });
export const hostAsiairBrowse = (drive: string, folder: string): Promise<{ dirs: { name: string; path: string }[]; fits: number }> =>
  api(`/host/api/asiair/browse?drive=${encodeURIComponent(drive)}&folder=${encodeURIComponent(folder)}`);

/** Host drive ids to the picker's ids (onboard is eMMC). */
export const pickerDrive = (id: string): "emmc" | "usb" | "sd" | null => (id === "onboard" ? "emmc" : id === "usb" ? "usb" : id === "sd" ? "sd" : null);
