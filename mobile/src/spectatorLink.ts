/** Spectator Link helpers: public watch URLs and host-only copy/share labels. */

export const SPECTATOR_COPY = "Copy Spectator Link";
export const SPECTATOR_SHARE = "Share Spectator Link";
export const SPECTATOR_REVOKE = "Revoke Spectator Link";

export type SpectatorLinkStatus = {
  enabled?: boolean;
  url?: string | null;
  path?: string | null;
  token?: string | null;
};

export function spectatorWatchPath(token: string): string {
  return `/watch/${encodeURIComponent(token)}`;
}

export function spectatorWatchUrl(server: string, token: string): string {
  const base = (server || "").replace(/\/$/, "");
  return `${base}${spectatorWatchPath(token)}`;
}

export function spectatorActionLabel(platform: "desktop" | "mobile"): string {
  return platform === "mobile" ? SPECTATOR_SHARE : SPECTATOR_COPY;
}

export function spectatorShareMessage(partyName: string, url: string): string {
  const name = (partyName || "Star Party").trim() || "Star Party";
  return `Watch ${name} live: ${url}`;
}

/** Public spectator payloads must never carry these keys. */
export const SPECTATOR_PRIVATE_KEYS = [
  "latitude", "longitude", "email", "token", "site", "location",
  "stack_id", "engine_stack_id", "lan", "ip",
] as const;

export function spectatorPayloadIsPublic(payload: unknown): boolean {
  const seen = JSON.stringify(payload ?? {}).toLowerCase();
  if (seen.includes("@") && seen.includes(".com")) return false;
  return SPECTATOR_PRIVATE_KEYS.every((key) => !new RegExp(`"${key}"\\s*:`).test(seen));
}
