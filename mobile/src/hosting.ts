// Hosting: a Windows/GPU computer runs larger parties and full-resolution raw stacking.
// A phone can host a lightweight Mobile Host (2-Person) session through the Star Party backend.

export const HOST_MODE_PC = "pc";
export const HOST_MODE_MOBILE_2P = "mobile_2p";
export type HostMode = typeof HOST_MODE_PC | typeof HOST_MODE_MOBILE_2P;

export const MOBILE_2P_MAX_MEMBERS = 2;
export const MOBILE_HOST_LABEL = "Mobile Host (2-Person)";
export const PHONE_CANNOT_HOST = "A phone cannot host a full PC party. Use Mobile Host (2-Person), or start a larger party on the computer running Star Party.";
export const PC_HOST_NOTE = "PC or GPU hosting is for larger parties and full-resolution raw stacking.";
export const MOBILE_2P_NOTE =
  "Two people, preview-resolution stacking, no Windows PC required. Frames come from ASIAIR or a camera-roll / file upload.";
export const MOBILE_2P_CAP_MESSAGE =
  "This Mobile Host (2-Person) party is limited to 2 people. A third person cannot join. " + PC_HOST_NOTE;
export const MOBILE_2P_BATTERY_NOTE =
  "Keep the phone plugged in if you can. Live stacking and ASIAIR Wi-Fi drain the battery and warm the phone. Leave Star Party open, dim the screen, and pause if the phone feels hot.";
export const MOBILE_2P_KEEP_AWAKE_NOTE =
  "Star Party keeps the screen awake while this 2-person session is open so uploads and the live preview stay in sync.";

export function isDesktopHostShell(): boolean {
  const g = globalThis as { __STARPARTY_DESKTOP__?: boolean; window?: { __STARPARTY_DESKTOP__?: boolean } };
  return g.__STARPARTY_DESKTOP__ === true || g.window?.__STARPARTY_DESKTOP__ === true;
}

export function normalizeHostMode(value: string | null | undefined): HostMode {
  const text = String(value || "").trim().toLowerCase().replace(/-/g, "_");
  if (text === HOST_MODE_MOBILE_2P || text === "mobile" || text === "iphone" || text === "phone") return HOST_MODE_MOBILE_2P;
  return HOST_MODE_PC;
}

/** Desktop may host a full party. A phone may host Mobile Host (2-Person) only. */
export function phoneCanHostParty(desktopShell: boolean, hostMode: HostMode | string | null = null): boolean {
  if (desktopShell === true) return true;
  const mode = hostMode == null ? HOST_MODE_MOBILE_2P : normalizeHostMode(hostMode);
  return mode === HOST_MODE_MOBILE_2P;
}

export function partyActions(desktopShell: boolean): ("create" | "join")[] {
  return ["create", "join"];
}

export function hostModeChoices(desktopShell: boolean): { mode: HostMode; title: string; detail: string }[] {
  const mobile = {
    mode: HOST_MODE_MOBILE_2P as HostMode,
    title: MOBILE_HOST_LABEL,
    detail: `${MOBILE_2P_NOTE} ${PC_HOST_NOTE}`,
  };
  if (!desktopShell) return [mobile];
  return [
    {
      mode: HOST_MODE_PC,
      title: "PC / GPU host",
      detail: "Larger parties and full-resolution raw stacking on this computer.",
    },
    mobile,
  ];
}

export function defaultHostMode(desktopShell: boolean): HostMode {
  return desktopShell ? HOST_MODE_PC : HOST_MODE_MOBILE_2P;
}

export function assertPhoneMayHost(desktopShell: boolean, hostMode: HostMode | string | null = null): void {
  if (!phoneCanHostParty(desktopShell, hostMode)) throw new Error(PHONE_CANNOT_HOST);
}

export function isMobile2pParty(party: { host_mode?: string | null; max_members?: number | null } | null | undefined): boolean {
  if (!party) return false;
  return normalizeHostMode(party.host_mode) === HOST_MODE_MOBILE_2P || party.max_members === MOBILE_2P_MAX_MEMBERS;
}

export function mobileHostGuidance(): string[] {
  return [MOBILE_2P_NOTE, PC_HOST_NOTE, MOBILE_2P_BATTERY_NOTE, MOBILE_2P_KEEP_AWAKE_NOTE];
}
