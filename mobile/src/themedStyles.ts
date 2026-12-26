// Live StyleSheet proxy: color tokens are read again after Light / Dark / Night changes.
import { StyleSheet, type ImageStyle, type TextStyle, type ViewStyle } from "react-native";
import { appearanceRevision } from "./theme";

type Named = Record<string, ViewStyle | TextStyle | ImageStyle>;

export function themedSheet<T extends Named>(factory: () => T): T {
  let rev = -1;
  let cached: T | null = null;
  const current = (): T => {
    const next = appearanceRevision();
    if (!cached || rev !== next) {
      rev = next;
      cached = StyleSheet.create(factory()) as T;
    }
    return cached;
  };
  return new Proxy({} as T, {
    get(_target, prop) {
      return (current() as Record<string | symbol, unknown>)[prop];
    },
    ownKeys() {
      return Reflect.ownKeys(current());
    },
    getOwnPropertyDescriptor(_target, prop) {
      const value = (current() as Record<string | symbol, unknown>)[prop];
      if (value === undefined) return undefined;
      return { configurable: true, enumerable: true, value };
    },
  });
}
