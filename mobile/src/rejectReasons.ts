// Display labels for rejection reasons the stacker already stored.
// Does not change accept/reject decisions or stacking math.

export type RejectionNotice = {
  member_id?: string;
  name?: string;
  member?: string;
  file?: string | null;
  reason?: string | null;
  label?: string | null;
  received_at?: string | null;
};

export function humanRejectReason(reason: string | null | undefined): string {
  const text = String(reason || "").replace(/\s+/g, " ").trim();
  if (!text) return "rejected";
  const lowered = text.toLowerCase();
  if (lowered.includes("trail") || lowered.includes("elongat")) return "trailed stars";
  if (lowered.includes("too few stars") || lowered.includes("few stars") || lowered.includes("no stars")) return "too few stars";
  if (lowered.includes("different target")) return "different target";
  if (lowered.includes("coordinate") || lowered.includes("plate-solve") || lowered.includes("platesolve")) return "no coordinates";
  return text;
}

export function rejectionLabel(row: RejectionNotice | null | undefined): string {
  if (!row) return "";
  return humanRejectReason(row.label || row.reason);
}

export function lastRejection(rows: readonly RejectionNotice[] | null | undefined): RejectionNotice | null {
  if (!rows?.length) return null;
  return rows[rows.length - 1] ?? null;
}

export function rejectionsByMember(rows: readonly RejectionNotice[] | null | undefined): Array<{ name: string; items: RejectionNotice[] }> {
  const groups = new Map<string, RejectionNotice[]>();
  for (const row of rows || []) {
    const name = (row.name || row.member || "A member").trim() || "A member";
    const list = groups.get(name) || [];
    list.push(row);
    groups.set(name, list);
  }
  return [...groups.entries()].map(([name, items]) => ({ name, items }));
}

export function lastRejectLine(rows: readonly RejectionNotice[] | null | undefined): string | null {
  const last = lastRejection(rows);
  if (!last) return null;
  const who = (last.name || last.member || "").trim();
  const label = rejectionLabel(last);
  return who ? `${who}: ${label}` : label;
}
