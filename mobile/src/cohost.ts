/** Co-host badges, promote/demote, and the offline-host banner. Pure helpers for node:test. */

export const FAILOVER_BANNER = "Primary host offline — Co-host took over";

export type CohostMember = {
  id?: number | string;
  display_name?: string;
  is_host?: boolean;
  role?: string | null;
};

export type FailoverState = {
  active?: boolean;
  banner?: string | null;
  host_online?: boolean;
  you_are_acting_host?: boolean;
  you_can_take_over?: boolean;
  you_can_handback?: boolean;
  acting_host?: { id?: number; display_name?: string } | null;
  replica_revision?: number;
  rejoin_required?: boolean;
};

export function isCohost(member: CohostMember | null | undefined): boolean {
  if (!member || member.is_host) return false;
  const role = String(member.role || "").trim().toLowerCase().replace("_", "-");
  return role === "co-host";
}

export function roleBadge(member: CohostMember | null | undefined): "HOST" | "CO-HOST" | null {
  if (!member) return null;
  if (member.is_host || String(member.role || "").toLowerCase() === "host") return "HOST";
  if (isCohost(member)) return "CO-HOST";
  return null;
}

export function failoverBanner(party: { failover?: FailoverState | null } | null | undefined): string | null {
  const state = party?.failover;
  if (!state?.active) return null;
  return state.banner || FAILOVER_BANNER;
}

export function canPromote(viewer: { is_host?: boolean } | null | undefined, member: CohostMember): boolean {
  if (!viewer?.is_host || !member || member.is_host) return false;
  return !isCohost(member);
}

export function canDemote(viewer: { is_host?: boolean } | null | undefined, member: CohostMember): boolean {
  return !!viewer?.is_host && isCohost(member);
}

export function promoteBody(): { role: "co-host" } {
  return { role: "co-host" };
}

export function demoteBody(): { role: "contributor" } {
  return { role: "contributor" };
}

export function resumeKeepsProgress(plan: { rejoin_required?: boolean; already_stacked?: unknown[]; accepted_count?: number } | null | undefined): boolean {
  if (!plan) return false;
  return plan.rejoin_required !== true;
}
