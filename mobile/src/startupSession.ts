/** Local restore only. Never waits on the API, so the first screen can render. */
export async function restoreStartupSession(deps: {
  restoreCookie?: () => Promise<void>;
  getToken: () => Promise<string | null | undefined>;
}): Promise<{ authed: boolean }> {
  try { await deps.restoreCookie?.(); } catch { /* cookie restore is optional */ }
  try {
    const token = await deps.getToken();
    return { authed: !!token };
  } catch {
    return { authed: false };
  }
}

/** Signed-in phone launch always lands on Connect, including when the API is offline. */
export function startupDestination(authed: boolean, desktopShell: boolean): "connect" | "login" | "desktop" {
  if (!authed) return "login";
  return desktopShell ? "desktop" : "connect";
}
