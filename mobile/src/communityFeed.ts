export type CommunityMember = {
  userId: number;
  name: string;
  role: "host" | "co-host" | "contributor";
  rig: string;
  subs: number;
  integrationH: number;
};

export type CommunityPost = {
  id: string;
  sample: boolean;
  title: string;
  target: string;
  author: string;
  likes: number;
  createdAt: string;
  category: "deep-sky" | "planetary" | "wide";
  partyId?: number | null;
  partyName?: string;
  rank?: number;
  image: "m42" | "m31" | "m45" | "ngc7000" | "starfield";
  integrationH: number;
  members: CommunityMember[];
};

const TEAM: CommunityMember[] = [
  { userId: 1, name: "North pier", role: "host", rig: "Backyard Newt", subs: 42, integrationH: 2.1 },
  { userId: 2, name: "East pier", role: "contributor", rig: "Deck OSC", subs: 28, integrationH: 1.4 },
  { userId: 3, name: "Connect QA", role: "contributor", rig: "Backyard Newt", subs: 16, integrationH: 0.8 },
];

export const SAMPLE_POSTS: CommunityPost[] = [
  { id: "sample-1", sample: true, title: "Orion ridge stack", target: "M42", author: "North pier", likes: 128, createdAt: "2026-12-30T04:10:00Z", category: "deep-sky", partyId: 1, partyName: "Orion ridge", rank: 1, image: "m42", integrationH: 4.3, members: TEAM },
  { id: "sample-2", sample: true, title: "Andromeda deck", target: "M31", author: "East pier", likes: 96, createdAt: "2026-12-29T03:40:00Z", category: "deep-sky", partyId: 2, partyName: "Andromeda deck", rank: 2, image: "m31", integrationH: 3.1, members: TEAM },
  { id: "sample-3", sample: true, title: "Pleiades watch", target: "M45", author: "South pier", likes: 74, createdAt: "2026-12-28T05:02:00Z", category: "deep-sky", partyId: 3, partyName: "Pleiades watch", rank: 3, image: "m45", integrationH: 2.2, members: TEAM.slice(0, 2) },
  { id: "sample-4", sample: true, title: "Jupiter at opposition", target: "Jupiter", author: "Porch scope", likes: 61, createdAt: "2026-12-27T01:12:00Z", category: "planetary", rank: 4, image: "starfield", integrationH: 0.6, members: TEAM.slice(2) },
  { id: "sample-5", sample: true, title: "Milky Way from the ridge", target: "Cygnus", author: "Wide field", likes: 44, createdAt: "2026-12-31T02:20:00Z", category: "wide", rank: 5, image: "starfield", integrationH: 1.1, members: TEAM.slice(0, 1) },
  { id: "sample-6", sample: true, title: "Rosette east", target: "NGC 2244", author: "Sam", likes: 39, createdAt: "2026-12-26T06:00:00Z", category: "deep-sky", partyId: 4, partyName: "Rosette east", rank: 6, image: "ngc7000", integrationH: 2.8, members: TEAM },
];

export type CommunitySort = "top" | "new";
export type CommunityChip = "all" | "deep-sky" | "planetary" | "wide";

export function sortCommunityPosts(posts: CommunityPost[], sort: CommunitySort, chip: CommunityChip = "all"): CommunityPost[] {
  const filtered = chip === "all" ? posts : posts.filter((post) => post.category === chip);
  return [...filtered].sort((a, b) => sort === "top" ? b.likes - a.likes : Date.parse(b.createdAt) - Date.parse(a.createdAt));
}

export function taggedPosts(name: string): CommunityPost[] {
  const needle = name.trim().toLowerCase();
  if (!needle) return SAMPLE_POSTS.filter((post) => post.members.some((member) => member.name === "Connect QA"));
  const mine = SAMPLE_POSTS.filter((post) => post.members.some((member) => member.name.toLowerCase() === needle));
  return mine.length ? mine : SAMPLE_POSTS.filter((post) => post.members.some((member) => member.name === "Connect QA"));
}

export const COMMUNITY_DRAFT_KEY = "sp-community-draft";

export type CommunityDraft = {
  partyId: number;
  partyName: string;
  target: string;
  createdAt: string;
};

export function writeCommunityDraft(draft: CommunityDraft): void {
  try {
    (globalThis as { localStorage?: { setItem(key: string, value: string): void } }).localStorage?.setItem(COMMUNITY_DRAFT_KEY, JSON.stringify(draft));
  } catch { /* private mode */ }
}

export function readCommunityDraft(): CommunityDraft | null {
  try {
    const raw = (globalThis as { localStorage?: { getItem(key: string): string | null } }).localStorage?.getItem(COMMUNITY_DRAFT_KEY);
    return raw ? JSON.parse(raw) as CommunityDraft : null;
  } catch {
    return null;
  }
}
