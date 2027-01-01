// Many Star Parties at once, any target (server: docs/STAR_PARTY.md).
//   GET   /api/parties                    my ACTIVE parties (Nov 22 2026; ended/idle ones are in the Library)
//   GET   /api/parties?status=open        every open party (to find one to join)
//   POST  /api/parties                    {target: {name} | {name?, ra, dec}, voting?, name?}
//   PATCH /api/parties/{id}               host only: {target} and/or {name}
//   GET   /api/library                    my finished stacks + master frames
//   GET   /api/targets/search?q=          Messier / NGC / IC / common names / "RA Dec"
//   GET   /api/targets/guess?object=&plan=&folder=   suggestion from the ASIAIR (FITS OBJECT header, plan, folder)
import { api } from "./api";
import { assertPhoneMayHost, defaultHostMode, isDesktopHostShell, type HostMode } from "./hosting";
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
  constellation?: string | null;
};

export type PartyMemberInfo = {
  id: number;
  display_name: string;
  is_host: boolean;
  role?: string | null;
  joined_at?: string | null;
  // rig-avatars SPEC 1.5 (party_members payload): active rig with photo, calibration, last sub / shooting now
  rig?: import("./avatar").PublicRig;
  calibration?: { flat?: boolean; dark?: boolean; bias?: boolean; darkflat?: boolean } | null;
  calibration_status?: string;
  last_sub_at?: string | null;
  shooting?: boolean;
};

export type PartySummary = {
  id: number;
  name?: string;
  state?: "active" | "ended";
  status: "voting" | "live" | "closed";
  night_label: string;
  host: { id: number; display_name: string } | null;
  is_host: boolean;
  my_role?: string | null;
  is_member?: boolean;
  viewer_signed_in?: boolean;
  member_count?: number;
  members?: PartyMemberInfo[];
  target: { name: string; ra: number; dec: number; visibility?: { altitude: number; hours_above_30: number; up: boolean } | null } | null;
  nominations?: { id: number; name: string; votes: number }[];
  stack?: { accepted_count?: number; name?: string; total_exposure?: number; received_count?: number; status?: string; rejected_count?: number; preview_url?: string | null; frame_notices?: { member?: string; file?: string; reason: string }[]; frame_warnings?: { member?: string; file?: string; code?: string }[] } | null;
  closed_at?: string | null;
  created_at?: string | null;
  close_reason?: string | null;
  history_label?: string;
  can_reopen?: boolean;
  rights?: { end?: boolean } | null;
  can_delete?: boolean;
  downloads_expired?: boolean;
  download_hours_left?: number | null;
  download_expires_at?: string | null;
  has_imaging_data?: boolean;
  host_mode?: HostMode | string | null;
  max_members?: number | null;
  stacking?: { mode?: string; preview_edge?: number; bin_factor?: number; full_res_raw?: boolean; note?: string } | null;
  session_starts_at?: string | null;
  session_ends_at?: string | null;
  session?: { starts_at?: string | null; ends_at?: string | null } | null;
  rsvp_count?: number;
  my_rsvp?: boolean;
};

export type PartyVisibility = "public" | "unlisted" | "invite";

export type TargetPick = { name?: string; ra?: number; dec?: number };

/** The party list: my active parties (an older server returns every party: keep mine that are not over). */
export async function listMyParties(): Promise<PartySummary[]> {
  const r = await api("/api/parties");
  const list: PartySummary[] = r.parties || [];
  return sortParties(list.filter((p) => p.status !== "closed" && p.state !== "ended" && (p.is_member || p.is_host)));
}

/** Open parties I am not in yet (Join). */
export async function listJoinable(): Promise<PartySummary[]> {
  const r = await api("/api/parties?status=open");
  return sortParties((r.parties || []).filter((p: PartySummary) => !p.is_member));
}

export async function joinParty(id: number | string) {
  return api(`/api/parties/${encodeURIComponent(String(id))}/join`, { method: "POST" });
}

export async function deleteParty(id: number | string) {
  return api(`/api/parties/${encodeURIComponent(String(id))}`, { method: "DELETE" });
}

export async function leaveParty(id: number | string, removeSubs = false) {
  return api(`/api/parties/${encodeURIComponent(String(id))}/leave`, {
    method: "POST",
    body: JSON.stringify({ remove_subs: removeSubs }),
  });
}

export async function renameParty(id: number | string, name: string): Promise<PartySummary> {
  assertPhoneMayHost(isDesktopHostShell(), defaultHostMode(isDesktopHostShell()));
  return api(`/api/parties/${encodeURIComponent(String(id))}`, { method: "PATCH", body: JSON.stringify({ name }) });
}

export type LibraryStack = { stack_id: string; party_id: number | null; party_name: string; party_state: string; target: string; date: string | null;
  subs: number; integration_s: number; rigs: number; rig_names?: string[]; thumb_url: string | null; share_url: string | null };
export type LibraryMaster = { kind: "flat" | "dark" | "bias" | "darkflat" | "wide" | "detail" | "party"; rig: string; stack_id: string; party_id?: number | null; party_name: string; date: string | null;
  frames: number | null; exptime_s: number | null; notes: string[]; integration_s?: number; thumb_url?: string | null;
  downloads?: { fits?: string; tiff?: string; png?: string; jpeg?: string } };
export type TargetMasterRow = { target_id: number; target: string | null; channel: string; subs: number; integration_s: number; date: string | null; thumb_url: string | null; fits_url?: string };
export async function getLibrary(): Promise<{ stacks: LibraryStack[]; masters: LibraryMaster[]; target_masters: TargetMasterRow[] }> {
  const r = await api("/api/library");
  return { stacks: r.stacks || [], masters: r.masters || [], target_masters: r.target_masters || [] };
}

export async function listOpenParties(): Promise<PartySummary[]> {
  const r = await api("/api/parties?status=open");
  return sortParties(r.parties || []);
}

export async function searchTargets(q: string, limit = 12): Promise<TargetCard[]> {
  if (!q.trim()) return [];
  const r = await api(`/api/targets/search?q=${encodeURIComponent(q.trim())}&limit=${limit}`);
  return r.results || [];
}

export async function createParty(target: TargetPick | null, voting = false, name?: string, access?: { visibility?: PartyVisibility; join_approval?: boolean; discovery_radius_miles?: number; reference_rig_id?: number; max_rigs?: number; host_mode?: HostMode; session_starts_at?: string | null; session_ends_at?: string | null }): Promise<PartySummary> {
  const desktop = isDesktopHostShell();
  const hostMode = access?.host_mode ?? defaultHostMode(desktop);
  assertPhoneMayHost(desktop, hostMode);
  return api("/api/parties", { method: "POST", body: JSON.stringify({ target, voting, ...access, host_mode: hostMode, tz_offset_min: new Date().getTimezoneOffset(), ...(name !== undefined ? { name } : {}) }) });
}

export async function rsvpParty(id: number | string, going?: boolean): Promise<{ going: boolean; rsvp_count: number; my_rsvp: boolean }> {
  return api(`/api/parties/${encodeURIComponent(String(id))}/rsvp`, { method: "POST", body: JSON.stringify(going === undefined ? {} : { going }) });
}

export async function changePartyTarget(id: number | string, target: TargetPick): Promise<PartySummary & { change?: { message: string } }> {
  assertPhoneMayHost(isDesktopHostShell(), defaultHostMode(isDesktopHostShell()));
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
