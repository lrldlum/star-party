// First-launch splash intro: persist a seen flag and drive a crash-safe play / skip / timeout session.

export const SPLASH_SEEN_KEY = "sp-splash-intro-seen-v3";
export const SPLASH_SEEN_VALUE = "1";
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

export function shouldShowSplashIntro(seen: string | null | undefined): boolean {
  return seen !== SPLASH_SEEN_VALUE;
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
  } catch { /* seen flag is best-effort; never trap the user */ }
}

export async function readSplashSeen(stores: Array<SplashStore | null | undefined>): Promise<boolean> {
  for (const store of stores) {
    const value = await readValue(store ?? null, SPLASH_SEEN_KEY);
    if (value === SPLASH_SEEN_VALUE) return true;
  }
  return false;
}

export async function writeSplashSeen(stores: Array<SplashStore | null | undefined>): Promise<void> {
  await Promise.all(stores.map((store) => writeValue(store ?? null, SPLASH_SEEN_KEY, SPLASH_SEEN_VALUE)));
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

export function memorySplashStore(seed: Record<string, string> = {}): SplashStore & { data: Record<string, string> } {
  const data = { ...seed };
  return {
    data,
    getItem: (key) => data[key] ?? null,
    setItem: (key, value) => { data[key] = value; },
  };
}
