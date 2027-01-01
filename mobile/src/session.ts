import { api, ApiError, clearTokenPersistence, getToken, setToken } from "./api";
import { markSplashAfterSignOut } from "./splashIntro";
import { STARTUP_TIMEOUT_MS } from "./startupTimeout";
import { restoreStartupSession as restoreLocalSession } from "./startupSession";

export { startupDestination } from "./startupSession";

function clearBrowserSession() {
  try {
    const doc = (globalThis as { document?: Document }).document;
    if (!doc) return;
    doc.cookie = "st_boot=; Max-Age=0; path=/";
    doc.cookie = "st_session=; Max-Age=0; path=/";
    const storage = doc.defaultView?.localStorage;
    storage?.removeItem("st_token");
    try { doc.defaultView?.sessionStorage?.removeItem("st_token"); } catch { /* private mode */ }
    clearTokenPersistence();
  } catch {
    /* private mode */
  }
}

/** True when a stored token or same-origin session cookie still belongs to a signed-in user. */
export async function hasValidSession(opts: { timeoutMs?: number } = {}): Promise<boolean> {
  try {
    await api("/api/me", { timeoutMs: opts.timeoutMs ?? STARTUP_TIMEOUT_MS, recover: false });
    return true;
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      try { await setToken(null); } catch { /* memory clear is enough */ }
      clearBrowserSession();
      return false;
    }
    // Unreachable or timed out: keep a local token so Connect can open offline.
    try { return !!(await getToken()); } catch { return false; }
  }
}

/** Local restore only. Never waits on the API, so the first screen can render. */
export async function restoreStartupSession(): Promise<{ authed: boolean }> {
  return restoreLocalSession({ restoreCookie: restoreTokenFromCookie, getToken });
}

/** Drop the server cookie and every local copy of the session, then the caller returns to Home + Login. */
export async function signOut(): Promise<void> {
  try { await api("/api/auth/logout", { method: "POST" }); } catch { /* still clear local state */ }
  try { await setToken(null); } catch { /* kept in memory by setToken */ }
  clearBrowserSession();
  try { await markSplashAfterSignOut(); } catch { /* splash replay is optional */ }
}

export async function restoreTokenFromCookie(): Promise<void> {
  try {
    const doc = (globalThis as { document?: Document }).document;
    const match = String(doc?.cookie || "").match(/(?:^|; )st_boot=([^;]*)/);
    if (match?.[1] && !(await getToken())) await setToken(decodeURIComponent(match[1]));
  } catch {
    /* optional */
  }
}
