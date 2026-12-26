// Mandatory rig / ecosystem onboarding. Pure helpers so login, signup, and first-load gating are testable.

export type OnboardingStatus = {
  required?: boolean;
  ecosystem_id?: string | null;
  has_rig?: boolean;
  reason?: string | null;
};

export function needsOnboarding(payload: unknown): boolean {
  if (!payload || typeof payload !== "object") return false;
  const body = payload as { onboarding?: OnboardingStatus; user?: { onboarding_required?: boolean; ecosystem_id?: string | null }; onboarding_required?: boolean };
  if (body.onboarding && typeof body.onboarding.required === "boolean") return body.onboarding.required;
  if (typeof body.onboarding_required === "boolean") return body.onboarding_required;
  if (body.user && typeof body.user.onboarding_required === "boolean") return body.user.onboarding_required;
  if (body.user && !body.user.ecosystem_id) return true;
  return false;
}

export function onboardingHref(next?: string | null): string {
  return next ? `/onboarding?next=${encodeURIComponent(next)}` : "/onboarding";
}

export function afterAuthPath(payload: unknown, fallback: string): string {
  return needsOnboarding(payload) ? "/onboarding" : fallback;
}
