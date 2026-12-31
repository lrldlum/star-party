export const PARTY_MAX_HOURS = 24;
export const DOWNLOAD_WINDOW_HOURS = 48;

export function hoursLeft(untilIso: string | null | undefined, now = new Date()): number | null {
  if (!untilIso) return null;
  const until = new Date(untilIso).getTime();
  if (!Number.isFinite(until)) return null;
  return Math.max(0, Math.ceil((until - now.getTime()) / 3600000));
}

export function downloadCountdownLabel(party: {
  downloads_expired?: boolean;
  download_hours_left?: number | null;
  download_expires_at?: string | null;
}, now = new Date()): string {
  if (party.downloads_expired) return "Downloads expired";
  const hours = party.download_hours_left ?? hoursLeft(party.download_expires_at, now);
  if (hours == null) return "";
  if (hours <= 0) return "Downloads expired";
  return `Downloads expire in ${hours}h`;
}

export function partyHasImagingData(party: {
  stack?: { accepted_count?: number; received_count?: number } | null;
}): boolean {
  const accepted = Number(party.stack?.accepted_count || 0);
  const received = Number(party.stack?.received_count || 0);
  return accepted > 0 || received > 0;
}
