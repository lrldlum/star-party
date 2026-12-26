// iPhone/Android storage backends: SecureStore (keychain) plus a JSON file in the app's documents folder.
import * as SecureStore from "expo-secure-store";
import { File, Paths } from "expo-file-system";
import type { KV } from "./robustStore";

export const secureKV: KV = {
  get: (key) => SecureStore.getItemAsync(key),
  set: (key, value) => SecureStore.setItemAsync(key, value),
  del: (key) => SecureStore.deleteItemAsync(key),
};

// Created lazily so nothing touches the filesystem at import time.
function authFile() {
  return new File(Paths.document, "st-auth.json");
}
function readMap(): Record<string, string> {
  const f = authFile();
  if (!f.exists) return {};
  try {
    const parsed = JSON.parse(f.textSync());
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    return {};
  }
}
function writeMap(map: Record<string, string>) {
  const f = authFile();
  if (!f.exists) f.create({ intermediates: true } as any);
  f.write(JSON.stringify(map));
}

export const fileKV: KV = {
  async get(key) {
    return readMap()[key] ?? null;
  },
  async set(key, value) {
    writeMap({ ...readMap(), [key]: value });
  },
  async del(key) {
    const map = readMap();
    if (!(key in map)) return;
    delete map[key];
    writeMap(map);
  },
};

// Native keeps the session in the keychain; the web "Remember me" split (localStorage vs sessionStorage) does not apply.
export function setWebTokenPersistence(_remember: boolean) {}
export function clearWebTokenPersistence() {}
