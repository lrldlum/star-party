// My Equipment on the Windows desktop. The screen calls the desktop listener.
// Find and Connect can take up to 30 seconds; the window stays responsive and Cancel stops the probe.
// A puller that is still closing (puller: "busy") is retried a few times, then the screen asks to try again.

export const EQUIPMENT_BASE = "/host/api/windows-equipment";
export const BUSY_ATTEMPTS = 3;
export const BUSY_PROMPT = "The previous ASIAIR connection is still closing. Try again.";

const MODES = "In Station mode, put this PC and the ASIAIR on the same local network. In Hotspot mode, join the ASIAIR_ Wi-Fi.";

export const EQUIPMENT_MESSAGES: Record<string, string> = {
  invalid: "Enter an IPv4 address or a device name such as asiair.local. The supported port is 445.",
  no_network: "Windows could not find an active Wi-Fi or Ethernet connection. " + MODES,
  wrong_network: "That address is outside the local network or could not be resolved. Check the address in the ASIAIR phone app. " + MODES,
  not_found: "No ASIAIR answered. Check that it is powered on and on the same network as this PC, or enter the address shown in the ASIAIR phone app. " + MODES,
  shares: "The device answered, but its ASIAIR storage could not be opened. Check the storage shown in the ASIAIR app.",
  firewall: "Windows Firewall is blocking some ASIAIR traffic. Allow Star Party on your local network and try again.",
  managed: "An administrator or an app-wide Windows Firewall rule is blocking ASIAIR traffic. Ask your Windows administrator to review the rule.",
};

export type EquipmentDevice = { name?: string; host: string };
export type EquipmentResult = {
  device?: { host?: string };
  host?: string;
  name?: string;
  devices?: EquipmentDevice[];
  error?: string;
  puller?: string;
  state?: string;
  local_error?: string;
  frames_pulled?: number;
  current_file?: string | null;
  current_bytes?: number;
  current_total?: number;
  next_retry_in_s?: number | null;
  reconnect_attempt?: number;
  ok?: boolean;
  cancelled?: boolean;
  busyExhausted?: boolean;
};

export function busyStatus(attempt: number, total = BUSY_ATTEMPTS): string {
  return `The previous connection is still closing. Trying again (${attempt} of ${total}).`;
}

export function progressLabel(action: string, elapsedS: number): string {
  const n = Math.max(0, Math.floor(elapsedS));
  return n > 0 ? `${action} ${n}s` : action;
}

/** Find must not clear a connected puller. The badge is the puller's own state. */
export function badgeAfterFind(puller: EquipmentResult | null | undefined): { label: string; online: boolean } {
  return pullerLabel(puller);
}

export function pullerLabel(body: EquipmentResult | null | undefined): { label: string; online: boolean } {
  const state = body?.state || body?.puller;
  if (state === "connected") return { label: "Connected", online: true };
  if (state === "searching") return { label: "Searching for ASIAIR…", online: false };
  if (state === "reconnecting") {
    const n = Math.max(0, Math.ceil(Number(body?.next_retry_in_s ?? 0)));
    return { label: n > 0 ? `Reconnecting in ${n} s` : "Reconnecting…", online: false };
  }
  if (state === "busy") return { label: "Busy", online: false };
  return { label: "Disconnected", online: false };
}

export function formatBytes(n: number | null | undefined): string {
  const value = Number(n) || 0;
  if (value >= 1_048_576) return `${(value / 1_048_576).toFixed(1)} MB`;
  if (value >= 1024) return `${Math.round(value / 1024)} KB`;
  return `${value} B`;
}

export function pullerDetail(body: EquipmentResult | null | undefined): string {
  if (!body) return "";
  if (body.local_error) return body.local_error;
  const parts: string[] = [];
  const pulled = Number(body.frames_pulled) || 0;
  if (pulled > 0) parts.push(`${pulled} ${pulled === 1 ? "frame" : "frames"} pulled`);
  if (body.current_file) {
    const got = formatBytes(body.current_bytes);
    const total = body.current_total ? ` of ${formatBytes(body.current_total)}` : "";
    parts.push(`${body.current_file} · ${got}${total}`);
  }
  return parts.join(" · ");
}

/** Polls own the badge and transfer detail. Find and Connect own the message. */
export function pullerUpdate(body: EquipmentResult) {
  const { label, online } = pullerLabel(body);
  const live = online || body.state === "searching" || body.state === "reconnecting";
  return { pill: label, online, detail: live ? pullerDetail(body) : "" };
}

export function equipmentMessage(error: string | undefined): string {
  if (!error) return "";
  return EQUIPMENT_MESSAGES[error] || EQUIPMENT_MESSAGES.not_found;
}

type Poster = (address: string) => Promise<EquipmentResult>;

export async function connectUntilReady(
  post: Poster,
  address: string,
  hooks: { cancelled(): boolean; onStatus(text: string): void },
  attempts = BUSY_ATTEMPTS,
): Promise<EquipmentResult> {
  let last: EquipmentResult = {};
  for (let attempt = 1; attempt <= attempts; attempt++) {
    if (hooks.cancelled()) return { cancelled: true };
    if (attempt > 1) hooks.onStatus(busyStatus(attempt, attempts));
    last = await post(address);
    if (hooks.cancelled()) return { cancelled: true };
    if (!last || last.puller !== "busy") return last;
  }
  return { ...last, busyExhausted: true };
}

export type EquipmentIo = {
  get(path: string, signal?: AbortSignal): Promise<EquipmentResult>;
  post(path: string, body: unknown, signal?: AbortSignal): Promise<EquipmentResult>;
};

export function equipmentIo(fetchImpl: typeof fetch = fetch): EquipmentIo {
  async function call(path: string, body: unknown, signal?: AbortSignal): Promise<EquipmentResult> {
    const init: RequestInit = { cache: "no-store", signal };
    if (body !== undefined) {
      init.method = "POST";
      init.headers = { "Content-Type": "application/json" };
      init.body = JSON.stringify(body);
    }
    const response = await fetchImpl(EQUIPMENT_BASE + path, init);
    if (!response.ok) throw new Error("Equipment service unavailable");
    return response.json();
  }
  return {
    get: (path, signal) => call(path, undefined, signal),
    post: (path, body, signal) => call(path, body, signal),
  };
}
