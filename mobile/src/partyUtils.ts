// Pure helpers for the party list and target suggestions (no React Native imports, so unit tests can load them).
import type { PartySummary } from "./parties";

/** LIVE / VOTING / ENDED. An open host party is live. vote_closes_at is not the party's end. */
export function partyPhase(p: { status?: string; state?: string } | null | undefined): "live" | "voting" | "ended" {
  const status = p?.status || "";
  const state = p?.state || "";
  if (status === "closed" || state === "ended") return "ended";
  if (status === "voting") return "voting";
  if (status === "live" || status === "open" || state === "active") return "live";
  return "ended";
}

/** The Live pill follows party status. A live party with no frames yet is still live. */
export function showLivePill(p: { status?: string; state?: string } | null | undefined): boolean {
  return partyPhase(p) === "live";
}

/** The Live page asks the host to pick a feed when none is selected, or when several parties are open. */
export function ingestPrompt(party: { is_host?: boolean; needs_ingest_choice?: boolean; ingest_choices?: unknown[] } | null | undefined): string | null {
  if (!party?.is_host) return null;
  const choices = party.ingest_choices || [];
  if (choices.length <= 1 && !party.needs_ingest_choice) return null;
  return party.needs_ingest_choice
    ? "Choose which open party receives subs. Nothing is sent until you pick."
    : "Subs from the ASIAIR go to the party you pick.";
}

/** Apply a close or reopen reply immediately, before the next party poll. */
export function partyAfterLifecycle<T extends { status?: string }>(current: T | null | undefined, response: any): T | null | undefined {
  const next = response?.party || response;
  if (!next || typeof next !== "object" || !next.status) return current;
  return { ...(current || {}), ...next };
}

/** What a party is about, for list rows and headers. */
export function partyTitle(p: Pick<PartySummary, "status" | "id" | "name"> & { target?: (Partial<NonNullable<PartySummary["target"]>> & { name: string }) | null }): string {
  if (p.name?.trim()) return p.name.trim();
  if (p.target?.name) return p.target.name;
  if (p.status === "voting") return "Voting on a target";
  return `Party ${p.id}`;
}

/** Open parties, the ones you are in first, then newest. */
export function sortParties<T extends Pick<PartySummary, "id" | "is_member">>(list: T[]): T[] {
  return [...list].sort((a, b) => Number(!!b.is_member) - Number(!!a.is_member) || b.id - a.id);
}

type HintSub = { target?: string; root?: string; capturedAt?: number; meta?: { object?: string } };
export type HintGroup = { target: string; newest?: number; subs: HintSub[] };

/** Clues for the target from what the ASIAIR shows, newest session first: FITS OBJECT header, then the
 * ASIAIR plan / target folder name ("Plan/Light/NGC7000", "Autorun/Light/M45"). Deduplicated. */
export function targetHints(groups: HintGroup[]): { object?: string; plan?: string; folder?: string }[] {
  const out: { object?: string; plan?: string; folder?: string }[] = [];
  const seen = new Set<string>();
  for (const g of [...groups].sort((a, b) => (b.newest ?? 0) - (a.newest ?? 0))) {
    const sub = g.subs.find((s) => s.meta?.object) ?? g.subs[0];
    const object = sub?.meta?.object?.trim() || undefined;
    const isPlan = (sub?.root || "").startsWith("Plan");
    const folder = g.target && g.target !== "Unsorted" ? g.target : undefined;
    const hint = { object, plan: isPlan ? folder : undefined, folder: isPlan ? undefined : folder };
    const key = `${object}|${folder}`;
    if ((object || folder) && !seen.has(key)) {
      seen.add(key);
      out.push(hint);
    }
  }
  return out;
}

