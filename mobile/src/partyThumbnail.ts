import { useEffect, useState } from "react";
import { Platform } from "react-native";
import { fetchCredentials, getServer, getToken } from "./api";

export const PARTY_CARD_POLL_MS = 5 * 60 * 1000;

type Source = { uri: string; headers?: Record<string, string> };

/** Use the same bearer/cookie rules as the party list, including isolated desktop profiles. */
export function usePartyThumbnail(path?: string | null) {
  const [source, setSource] = useState<{ path: string; image: Source }>();
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    let objectUrl: string | undefined;
    async function load(url: string) {
      const [server, token] = await Promise.all([getServer(), getToken()]);
      const uri = server + url;
      const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
      if (controller.signal.aborted) return;
      if (Platform.OS !== "web") {
        setSource({ path: url, image: { uri, headers } });
        return;
      }
      const response = await fetch(uri, { ...fetchCredentials(), headers, signal: controller.signal, cache: "no-cache" });
      if (!response.ok) return;
      const blob = await response.blob();
      if (controller.signal.aborted) return;
      objectUrl = URL.createObjectURL(blob);
      setSource({ path: url, image: { uri: objectUrl } });
    }
    void load(path).catch(() => {});
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [path]);
  return source && source.path === path ? source.image : undefined;
}
