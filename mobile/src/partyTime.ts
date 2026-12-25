/** Party start and end instants are UTC. The screen shows them in the viewer's zone. */

export function formatPartyTime(iso: string | null | undefined, zone?: string): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: zone,
  }).format(date);
}
