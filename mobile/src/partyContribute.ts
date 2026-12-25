/** In-party contribute warnings and the Collect images from rig CTA. */

export const COLLECT_IMAGES_LABEL = "Collect images from rig";
export const COLLECT_IMAGES_HOWTO =
  "Start imaging on your rig first, then collect images from your rig.";
export const START_IMAGING_SESSION_LABEL = "Start imaging session";

export type ContributeWarning = {
  show: boolean;
  missingSubs: boolean;
  missingRig: boolean;
  title: string;
  body: string;
};

export function contributeWarning(input: {
  signedIn: boolean;
  isMember: boolean;
  spectator?: boolean;
  closed?: boolean;
  /** Lifetime profile total. Kept for callers; the warning uses this party's subs (partyHasMySubs). */
  profileSubCount?: number | null;
  partyHasMySubs: boolean;
  rigConnected: boolean;
}): ContributeWarning {
  const idle: ContributeWarning = {
    show: false, missingSubs: false, missingRig: false, title: "", body: "",
  };
  if (!input.signedIn || !input.isMember || input.spectator || input.closed) return idle;
  // "No subs" is about this Star Party: the member's own subs in this party (member last_sub_at or
  // this party's leaderboard), not the lifetime profile total across every party.
  const missingSubs = !input.partyHasMySubs;
  const missingRig = !input.rigConnected;
  if (!missingSubs && !missingRig) return idle;

  if (missingSubs && missingRig) {
    return {
      show: true,
      missingSubs: true,
      missingRig: true,
      title: "No subs loaded in this Star Party and rig not connected",
      body: "No subs from you are loaded in this Star Party yet, and this device is not connected to your rig. Connect to your rig, start imaging there, then collect images from your rig.",
    };
  }
  if (missingSubs) {
    return {
      show: true,
      missingSubs: true,
      missingRig: false,
      title: "No subs loaded in this Star Party yet",
      body: "Start imaging on your rig first, then collect images from your rig so your frames can join this Star Party.",
    };
  }
  return {
    show: true,
    missingSubs: false,
    missingRig: true,
    title: "Not connected to your rig",
    body: "Connect to your rig, start imaging there, then collect images from your rig.",
  };
}

export function partyHasMemberSubs(member: { last_sub_at?: string | null } | null | undefined, boardCount?: number | null): boolean {
  if (member?.last_sub_at) return true;
  return (boardCount ?? 0) > 0;
}

export function rigIsConnected(phase: string | null | undefined, watching: boolean): boolean {
  return phase === "connected" || watching;
}
