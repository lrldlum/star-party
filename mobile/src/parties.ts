// Many Star Parties at once, any target (server: docs/STAR_PARTY.md).
//   GET   /api/parties?status=open        open parties: target, host, member_count, is_member
//   POST  /api/parties                    {target: {name} | {name?, ra, dec}, voting?}
//   PATCH /api/parties/{id}               host only: {target}
//   GET   /api/targets/search?q=          Messier / NGC / IC / common names / "RA Dec"
//   GET   /api/targets/guess?object=&plan=&folder=   suggestion from the ASIAIR (FITS OBJECT header, plan, folder)
import { api } from "./api";
import { sortParties, targetHints, type HintGroup } from "./partyUtils";
export { partyTitle, sortParties, targetHints } from "./partyUtils";

export type TargetCard = {
  name: string;
  designation: string | null;
  aliases: string[];
  common_name: string | null;
  ra: number;
  dec: number;
  type: string | null;
  size_arcmin: number | null;
  source: "catalog" | "coordinates";
};

export type PartySummary = {
  id: number;
  status: "voting" | "live" | "closed";
  night_label: string;
  host: { id: number; display_name: string } | null;
  is_host: boolean;
  is_member?: boolean;
  member_count?: number;
  target: { name: string; ra: number; dec: number; visibility?: { altitude: number; hours_above_30: number; up: boolean } | null } | null;
  nominations?: { id: number; name: string; votes: number }[];
  stack?: { accepted_count?: number; name?: string } | null;
};

export type TargetPick = { name?: string; ra?: number; dec?: number };

export async function listOpenParties(): Promise<PartySummary[]> {
  const r = await api("/api/parties?status=open");
  return sortParties(r.parties || []);
}

export async function searchTargets(q: string, limit = 12): Promise<TargetCard[]> {
  if (!q.trim()) return [];
  const r = await api(`/api/targets/search?q=${encodeURIComponent(q.trim())}&limit=${limit}`);
  return r.results || [];
}

export async function createParty(target: TargetPick | null, voting = false): Promise<PartySummary> {
  return api("/api/parties", { method: "POST", body: JSON.stringify({ target, voting }) });
}

export async function changePartyTarget(id: number | string, target: TargetPick): Promise<PartySummary & { change?: { message: string } }> {
  return api(`/api/parties/${encodeURIComponent(String(id))}`, { method: "PATCH", body: JSON.stringify({ target }) });
}

/** The first hint the server can name as a catalog object. */
export async function suggestTarget(groups: HintGroup[]): Promise<TargetCard | null> {
  for (const h of targetHints(groups).slice(0, 4)) {
    const qs = Object.entries(h).filter(([, v]) => v).map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`).join("&");
    try {
      const r = await api(`/api/targets/guess?${qs}`);
      if (r.suggestion) return r.suggestion;
    } catch { /* offline or old server: no suggestion */ }
  }
  return null;
}
