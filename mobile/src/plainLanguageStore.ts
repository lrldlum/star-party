import { Platform } from "react-native";
import { PLAIN_LANGUAGE_KEY, resolvePlainLanguage, type PlainLanguageRole } from "./plainLanguage";
import { webStorageKey } from "./storage/webProfile";

function storageKey(): string {
  return Platform.OS === "web" ? webStorageKey(PLAIN_LANGUAGE_KEY) : PLAIN_LANGUAGE_KEY;
}

export function readPlainLanguagePreference(): boolean | null {
  try {
    const raw = globalThis.localStorage?.getItem(storageKey());
    if (raw === "1") return true;
    if (raw === "0") return false;
  } catch {
    /* private mode or native without localStorage */
  }
  return null;
}

export function writePlainLanguagePreference(on: boolean): void {
  try {
    globalThis.localStorage?.setItem(storageKey(), on ? "1" : "0");
  } catch {
    /* keep the in-memory toggle usable */
  }
}

export function currentPlainLanguage(role: PlainLanguageRole): boolean {
  return resolvePlainLanguage(role, readPlainLanguagePreference());
}
