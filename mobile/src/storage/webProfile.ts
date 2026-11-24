// Multi-user profile isolation for web / Mac desktop testing.
// Opening ?profile=user2 stores the tag in this tab's sessionStorage so every
// Expo Router navigation inside the tab keeps its own isolated localStorage keys
// without colliding with other tabs or users.

const SESSION_KEY = "sp_active_profile";

export function sanitizeProfile(raw: string | null | undefined): string | null {
  if (!raw) return null;
  const clean = raw.trim().replace(/[^a-zA-Z0-9_-]/g, "").slice(0, 32);
  return clean || null;
}

export function resolveProfileFromUrl(search: string | null | undefined, current: string | null = null): string | null {
  if (search) {
    try {
      const p = new URLSearchParams(search).get("profile");
      if (p !== null) return sanitizeProfile(p);
    } catch {
      // ignore malformed query string
    }
  }
  return sanitizeProfile(current);
}

export function webProfileName(): string | null {
  const g: any = globalThis;
  const search: string | undefined = g.window?.location?.search;
  let stored: string | null = null;
  try { stored = g.sessionStorage?.getItem(SESSION_KEY) ?? null; } catch { /* private mode */ }
  const resolved = resolveProfileFromUrl(search, stored);
  if (resolved && resolved !== stored) {
    try { g.sessionStorage?.setItem(SESSION_KEY, resolved); } catch { /* private mode */ }
  }
  return resolved;
}

export function webStorageKey(base: string, profile: string | null = webProfileName()): string {
  const p = sanitizeProfile(profile);
  return p ? `sp_${p}_${base}` : base;
}
