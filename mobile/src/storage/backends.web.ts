// Web build: localStorage only (no keychain, no documents folder).
import type { KV } from "./robustStore";

export const secureKV: KV = {
  async get(key) { return globalThis.localStorage?.getItem(key) ?? null; },
  async set(key, value) { globalThis.localStorage?.setItem(key, value); },
  async del(key) { globalThis.localStorage?.removeItem(key); },
};

export const fileKV: KV | null = null;
