/** Club-night start/end times. The API stores UTC; the screen uses the viewer's zone. */

export function formatStartsAt(iso: string | null | undefined, now: Date = new Date(), zone?: string): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime()) || date.getTime() <= now.getTime()) return "";
  const weekday = new Intl.DateTimeFormat(undefined, { weekday: "short", timeZone: zone }).format(date);
  const time = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit", timeZone: zone }).format(date);
  return `Starts ${weekday} ${time}`;
}

export function toLocalInput(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function fromLocalInput(value: string | null | undefined): string | null {
  const text = (value || "").trim();
  if (!text) return null;
  const date = new Date(text);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

export function scheduleError(startLocal: string, endLocal: string): string {
  const start = fromLocalInput(startLocal);
  const end = fromLocalInput(endLocal);
  if (startLocal.trim() && !start) return "Enter a valid start time.";
  if (endLocal.trim() && !end) return "Enter a valid end time.";
  if (start && end && new Date(end).getTime() <= new Date(start).getTime()) return "End time must be after the start time.";
  return "";
}

export function sessionStartIso(party: { session_starts_at?: string | null; session?: { starts_at?: string | null } | null } | null | undefined): string | null {
  return party?.session_starts_at || party?.session?.starts_at || null;
}
