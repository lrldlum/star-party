// Web build: localStorage, except a session token from a sign-in with "Remember me" unchecked,
// which lives only in sessionStorage so closing the browser ends that session.
// Supports per-tab multi-user testing via ?profile=<name>.
import type { KV } from "./robustStore";
import { webStorageKey } from "./webProfile";

const TOKEN_KEY = "st_token";
const SESSION_ONLY_KEY = "st_token_session_only";

function isTokenKey(key: string) {
  return key === TOKEN_KEY;
}

function sessionOnly(key: string) {
  try {
    return globalThis.sessionStorage?.getItem(webStorageKey(SESSION_ONLY_KEY)) === "1" && isTokenKey(key);
  } catch {
    return false;
  }
}

/** Choose where the web session token is kept. false = sessionStorage only (and drop any localStorage copy). */
export function setWebTokenPersistence(remember: boolean) {
  const flag = webStorageKey(SESSION_ONLY_KEY);
  const token = webStorageKey(TOKEN_KEY);
  try {
    if (remember) {
      globalThis.sessionStorage?.removeItem(flag);
      // Move a session-only token into localStorage if one is being upgraded (normally called before the token is stored).
      const held = globalThis.sessionStorage?.getItem(token);
      if (held) {
        globalThis.localStorage?.setItem(token, held);
        globalThis.sessionStorage?.removeItem(token);
      }
    } else {
      globalThis.sessionStorage?.setItem(flag, "1");
      globalThis.localStorage?.removeItem(token);
    }
  } catch {
    /* private mode */
  }
}

/** Sign out: forget the session-only marker along with the token. */
export function clearWebTokenPersistence() {
  try {
    globalThis.sessionStorage?.removeItem(webStorageKey(SESSION_ONLY_KEY));
    globalThis.sessionStorage?.removeItem(webStorageKey(TOKEN_KEY));
  } catch {
    /* private mode */
  }
}

export const secureKV: KV = {
  async get(key) {
    const k = webStorageKey(key);
    if (isTokenKey(key)) {
      try {
        const held = globalThis.sessionStorage?.getItem(k);
        if (held) return held;
      } catch {
        /* private mode */
      }
      if (sessionOnly(key)) return null;
    }
    return globalThis.localStorage?.getItem(k) ?? null;
  },
  async set(key, value) {
    const k = webStorageKey(key);
    if (sessionOnly(key)) {
      globalThis.sessionStorage?.setItem(k, value);
      globalThis.localStorage?.removeItem(k);
      return;
    }
    if (isTokenKey(key)) {
      try { globalThis.sessionStorage?.removeItem(k); } catch { /* private mode */ }
    }
    globalThis.localStorage?.setItem(k, value);
  },
  async del(key) {
    const k = webStorageKey(key);
    globalThis.localStorage?.removeItem(k);
    if (isTokenKey(key)) {
      try { globalThis.sessionStorage?.removeItem(k); } catch { /* private mode */ }
    }
  },
};

export const fileKV: KV | null = null;
