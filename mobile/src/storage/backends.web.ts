// Web build: localStorage only (no keychain, no documents folder).
// Supports per-tab multi-user testing via ?profile=<name>.
import type { KV } from "./robustStore";
import { webStorageKey } from "./webProfile";

export const secureKV: KV = {
  async get(key) { return globalThis.localStorage?.getItem(webStorageKey(key)) ?? null; },
  async set(key, value) { globalThis.localStorage?.setItem(webStorageKey(key), value); },
  async del(key) { globalThis.localStorage?.removeItem(webStorageKey(key)); },
};

export const fileKV: KV | null = null;
