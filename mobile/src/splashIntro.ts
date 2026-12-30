// Splash intro replay rules: first launch, 30+ minutes idle, and the next launch or sign-in after Sign Out.

export const SPLASH_SEEN_KEY = "sp-splash-intro-seen-v3";
export const SPLASH_SEEN_VALUE = "1";
export const SPLASH_LAST_ACTIVE_KEY = "sp-splash-last-active";
export const SPLASH_AFTER_SIGNOUT_KEY = "sp-splash-after-signout";
export const SPLASH_AFTER_SIGNOUT_VALUE = "1";
export const SPLASH_IDLE_MS = 30 * 60 * 1000;
export const SPLASH_ACTIVE_TICK_MS = 15_000;
export const SPLASH_TIMEOUT_MS = 9500;
export const SPLASH_FADE_MS = 380;
export const SPLASH_ASSET_NAME = "splash-intro.mp4";

export type SplashStore = {
  getItem(key: string): Promise<string | null> | string | null;
  setItem(key: string, value: string): Promise<void> | void;
};

export type SplashDismissReason = "complete" | "skip" | "error" | "timeout";

export type SplashIntroState = {
  visible: boolean;
  fading: boolean;
  seen: boolean;
  reason: SplashDismissReason | null;
};

export type SplashReplayInput = {
  seen: boolean;
  lastActiveAt: number | null;
  now: number;
  afterSignOut: boolean;
};

type SplashListener = () => void;
const signOutListeners = new Set<SplashListener>();
const signInListeners = new Set<SplashListener>();

export function shouldShowSplashIntro(seen: string | null | undefined): boolean {
  return seen !== SPLASH_SEEN_VALUE;
}

export function shouldReplaySplash(input: SplashReplayInput): boolean {
  if (!input.seen) return true;
  if (input.afterSignOut) return true;
  if (input.lastActiveAt == null || !Number.isFinite(input.lastActiveAt)) return false;
  return input.now - input.lastActiveAt >= SPLASH_IDLE_MS;
}

export function startSplashIntro(alreadySeen: boolean): SplashIntroState {
  if (alreadySeen) return { visible: false, fading: false, seen: true, reason: null };
  return { visible: true, fading: false, seen: false, reason: null };
}

export function beginSplashFade(state: SplashIntroState, reason: SplashDismissReason): SplashIntroState {
  if (!state.visible || state.fading) return state;
  return { ...state, fading: true, reason };
}

export function finishSplashIntro(state: SplashIntroState): SplashIntroState {
  if (!state.visible && state.seen) return state;
  return { visible: false, fading: false, seen: true, reason: state.reason };
}

async function readValue(store: SplashStore | null, key: string): Promise<string | null> {
  if (!store) return null;
  try {
    return (await store.getItem(key)) ?? null;
  } catch {
    return null;
  }
}

async function writeValue(store: SplashStore | null, key: string, value: string): Promise<void> {
  if (!store) return;
  try {
    await store.setItem(key, value);
  } catch { /* splash prefs are best-effort; never trap the user */ }
}

async function readFirst(stores: Array<SplashStore | null | undefined>, key: string): Promise<string | null> {
  for (const store of stores) {
    const value = await readValue(store ?? null, key);
    if (value != null && value !== "") return value;
  }
  return null;
}

async function writeAll(stores: Array<SplashStore | null | undefined>, key: string, value: string): Promise<void> {
  await Promise.all(stores.map((store) => writeValue(store ?? null, key, value)));
}

export async function readSplashSeen(stores: Array<SplashStore | null | undefined>): Promise<boolean> {
  return (await readFirst(stores, SPLASH_SEEN_KEY)) === SPLASH_SEEN_VALUE;
}

export async function writeSplashSeen(stores: Array<SplashStore | null | undefined>): Promise<void> {
  await writeAll(stores, SPLASH_SEEN_KEY, SPLASH_SEEN_VALUE);
}

export async function readSplashLastActive(stores: Array<SplashStore | null | undefined>): Promise<number | null> {
  const raw = await readFirst(stores, SPLASH_LAST_ACTIVE_KEY);
  const value = raw == null ? NaN : Number(raw);
  return Number.isFinite(value) ? value : null;
}

export async function writeSplashLastActive(stores: Array<SplashStore | null | undefined>, at = Date.now()): Promise<void> {
  await writeAll(stores, SPLASH_LAST_ACTIVE_KEY, String(at));
}

export async function readSplashAfterSignOut(stores: Array<SplashStore | null | undefined>): Promise<boolean> {
  return (await readFirst(stores, SPLASH_AFTER_SIGNOUT_KEY)) === SPLASH_AFTER_SIGNOUT_VALUE;
}

export async function writeSplashAfterSignOut(stores: Array<SplashStore | null | undefined>, pending: boolean): Promise<void> {
  await writeAll(stores, SPLASH_AFTER_SIGNOUT_KEY, pending ? SPLASH_AFTER_SIGNOUT_VALUE : "0");
}

export async function readSplashReplayState(stores: Array<SplashStore | null | undefined>, now = Date.now()): Promise<SplashReplayInput> {
  const [seen, lastActiveAt, afterSignOut] = await Promise.all([
    readSplashSeen(stores),
    readSplashLastActive(stores),
    readSplashAfterSignOut(stores),
  ]);
  return { seen, lastActiveAt, now, afterSignOut };
}

export function nativeSplashStore(): SplashStore | null {
  try {
    const SecureStore = require("expo-secure-store") as {
      getItemAsync(k: string): Promise<string | null>;
      setItemAsync(k: string, v: string): Promise<void>;
    };
    return {
      getItem: (key) => SecureStore.getItemAsync(key),
      setItem: (key, value) => SecureStore.setItemAsync(key, value),
    };
  } catch {
    return null;
  }
}

export function webSplashStore(): SplashStore | null {
  try {
    const ls = (globalThis as { localStorage?: { getItem(k: string): string | null; setItem(k: string, v: string): void } }).localStorage;
    if (!ls) return null;
    return {
      getItem: (key) => ls.getItem(key),
      setItem: (key, value) => { ls.setItem(key, value); },
    };
  } catch {
    return null;
  }
}

export function splashStores(): Array<SplashStore | null> {
  return [nativeSplashStore(), webSplashStore()];
}

export function memorySplashStore(seed: Record<string, string> = {}): SplashStore & { data: Record<string, string> } {
  const data = { ...seed };
  return {
    data,
    getItem: (key) => data[key] ?? null,
    setItem: (key, value) => { data[key] = value; },
  };
}

export function subscribeSplashSignOut(listener: SplashListener): () => void {
  signOutListeners.add(listener);
  return () => { signOutListeners.delete(listener); };
}

export function subscribeSplashSignIn(listener: SplashListener): () => void {
  signInListeners.add(listener);
  return () => { signInListeners.delete(listener); };
}

export async function markSplashAfterSignOut(stores: Array<SplashStore | null | undefined> = splashStores()): Promise<void> {
  await writeSplashAfterSignOut(stores, true);
  for (const listener of signOutListeners) {
    try { listener(); } catch { /* overlay may already be gone */ }
  }
}

export function notifySplashSignIn(): void {
  for (const listener of signInListeners) {
    try { listener(); } catch { /* overlay may already be gone */ }
  }
}
