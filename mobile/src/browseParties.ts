/** Available Star Parties browse helpers. Pure functions so unit tests can load them. */
import { catalogPhotoUrl, PHOTO_FALLBACK, searchImagingCatalog } from "./imagingCatalog";
import { partyTitle } from "./partyUtils";
import { sessionStartIso } from "./partySchedule";
import { assetRoot, targetArtwork } from "./starboardCatalog";

export type BrowseMember = {
  shooting?: boolean;
  bortle?: { bortle?: number | null } | null;
};

export type BrowseParty = {
  id: number;
  status?: string;
  state?: string;
  name?: string;
  target?: { name?: string } | null;
  host?: { display_name?: string } | null;
  member_count?: number;
  members?: BrowseMember[];
  stack?: { accepted_count?: number; total_exposure?: number; preview_url?: string | null } | null;
  session_starts_at?: string | null;
  session?: { starts_at?: string | null } | null;
  distance_band_miles?: number | null;
  rsvp_count?: number;
};

export function isScheduledClubNight(party: BrowseParty, now: Date = new Date()): boolean {
  if (party.status === "closed" || party.state === "ended") return false;
  const iso = sessionStartIso(party);
  if (!iso) return false;
  const start = new Date(iso).getTime();
  return Number.isFinite(start) && start > now.getTime();
}

export function browseBucket(party: BrowseParty, now: Date = new Date()): "live" | "scheduled" | "past" {
  if (party.status === "closed" || party.state === "ended") return "past";
  if (isScheduledClubNight(party, now)) return "scheduled";
  return "live";
}

export function groupBrowseParties<T extends BrowseParty>(parties: T[], now: Date = new Date()) {
  const live: T[] = [];
  const scheduled: T[] = [];
  const past: T[] = [];
  for (const party of parties) {
    const bucket = browseBucket(party, now);
    if (bucket === "past") past.push(party);
    else if (bucket === "scheduled") scheduled.push(party);
    else live.push(party);
  }
  return { live, scheduled, past };
}

export function onlineRigCount(party: BrowseParty): number {
  if (party.members?.length) return party.members.filter((row) => row.shooting).length;
  return party.member_count ?? 0;
}

export function hoursLabel(seconds?: number | null): string {
  const value = Number(seconds) || 0;
  if (value < 60) return "0 min";
  const hours = value / 3600;
  return hours >= 1 ? `${hours.toFixed(1)} hr` : `${Math.round(value / 60)} min`;
}

export function hostLine(name?: string | null): string {
  const value = (name || "Unknown").trim();
  return /^host\b/i.test(value) ? value : `Host ${value}`;
}

export function distanceLabel(band?: number | null): string {
  if (band == null) return "";
  return band > 500 ? "500+ mi" : `Within ${band} mi`;
}

export function bortleLabel(party: BrowseParty): string {
  const values = (party.members || [])
    .map((row) => row.bortle?.bortle)
    .filter((value): value is number => typeof value === "number");
  if (!values.length) return "";
  return `Bortle ${Math.min(...values)}`;
}

export function browseMetaLine(party: BrowseParty): string {
  const subs = party.stack?.accepted_count ?? 0;
  return [
    hostLine(party.host?.display_name),
    `${subs} ${subs === 1 ? "sub" : "subs"}`,
    hoursLabel(party.stack?.total_exposure),
    bortleLabel(party),
    distanceLabel(party.distance_band_miles),
  ].filter(Boolean).join(" · ");
}

export function browseCoverUrl(party: BrowseParty): string {
  const preview = party.stack?.preview_url;
  if (preview) return preview;
  const name = party.target?.name || partyTitle(party as never);
  const art = targetArtwork(name);
  if (art) return assetRoot + (art.wide || art.thumbnail);
  if (name.trim()) {
    const hit = searchImagingCatalog(name)[0];
    if (hit) return catalogPhotoUrl(hit);
  }
  return PHOTO_FALLBACK;
}

export function nebulaCoverUrl(parties: BrowseParty[]): string {
  const featured = featuredBrowseParty(parties);
  return featured ? browseCoverUrl(featured) : PHOTO_FALLBACK;
}

export function featuredBrowseParty<T extends BrowseParty>(parties: T[], now: Date = new Date()): T | undefined {
  return parties.find((party) => browseBucket(party, now) === "live")
    || parties.find((party) => browseBucket(party, now) === "scheduled")
    || parties[0];
}

export function tileActionLabel(party: BrowseParty & { is_member?: boolean; is_host?: boolean }, mine = false, now: Date = new Date()): string {
  if (mine || party.is_member || party.is_host) return "Resume";
  if (browseBucket(party, now) === "scheduled") return "Reserve";
  if (party.status === "voting") return "Join";
  if (browseBucket(party, now) === "past") return "View";
  return "Join";
}

export function shelfTimeLabel(party: BrowseParty): string {
  const iso = sessionStartIso(party);
  if (!iso) return party.status === "voting" ? "Voting" : "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" }).format(date);
}

export function targetHostLine(party: BrowseParty): string {
  const target = party.target?.name || "Target pending";
  return `${target} · ${hostLine(party.host?.display_name)}`;
}
