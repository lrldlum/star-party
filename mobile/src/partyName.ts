// Party names (pure, unit-tested): optional, prefilled "<target> · <date>", trimmed, max 60.
export const NAME_MAX = 60;
export const NAME_REQUIRED = "Give your party a name";
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function cleanName(raw: string | null | undefined): string {
  return (raw ?? "").replace(/\s+/g, " ").trim().slice(0, NAME_MAX).trim();
}

export function defaultPartyName(target: string | null | undefined, when: Date = new Date()): string {
  const t = cleanName(target) || "Star party";
  return cleanName(`${t.length > 40 ? t.split(" · ")[0] : t} · ${when.getDate()} ${MONTHS[when.getMonth()]}`);
}

/** null when OK, else the message under the field. */
export function nameError(raw: string): string | null {
  return cleanName(raw) ? null : NAME_REQUIRED;
}

/** What to call a party anywhere in the app (older servers send no name). */
export function displayName(p: { name?: string | null; target?: { name?: string } | null; status?: string; id: number | string }): string {
  return cleanName(p.name) || p.target?.name || (p.status === "voting" ? "Voting on a target" : `Party ${p.id}`);
}

/** "Party 42", "#42", "42" or a pasted invite text -> 42. */
export function partyNumber(text: string): string | null {
  const m = text.match(/(?:party\s*#?|#)\s*(\d{1,7})\b/i) || text.trim().match(/^(\d{1,7})$/);
  return m ? m[1] : null;
}

/** Invite text for the share sheet. */
export function inviteText(p: { id: number | string; name?: string | null; target?: { name?: string } | null; status?: string }, server: string): string {
  return `Join my Star Party "${displayName(p)}"${p.target?.name ? ` on ${p.target.name}` : ""}: open StackTogether, tap Join and enter party #${p.id}.${server ? ` Server: ${server}` : ""}`;
}
