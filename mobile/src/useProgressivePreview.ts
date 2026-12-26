// Load the fast Live preview immediately, keep the previous image while swapping, and fetch only the
// visible full-res tiles once zoomed. Stale tile fetches abort on pan, zoom, or a new revision.
import { useEffect, useMemo, useRef, useState } from "react";
import { FETCH_CREDENTIALS } from "./api";
import {
  livePreviewUri,
  pickTileZoom,
  shouldLoadTiles,
  swapPreview,
  tileKey,
  tileUrl,
  visibleTiles,
  type TileId,
  type TileMeta,
  type ViewportFrac,
} from "./progressiveTiles";

export type ProgressiveView = { scale: number; x: number; y: number };

type Args = {
  stack: any;
  server: string;
  scale: number;
  viewport: ViewportFrac;
  fitW: number;
  pixelRatio: number;
};

export function useProgressivePreview({ stack, server, scale, viewport, fitW, pixelRatio }: Args) {
  const incoming = livePreviewUri(stack, server);
  const [shown, setShown] = useState<string | null>(null);
  const [tiles, setTiles] = useState<Record<string, string>>({});
  const gen = useRef(0);
  const meta: TileMeta | null = stack?.tiles && stack.tiles.url_template ? stack.tiles : null;
  const revision = meta?.revision ?? stack?.preview_version ?? "";

  const wanted = useMemo(() => {
    if (!meta || !shouldLoadTiles(scale)) return [] as TileId[];
    const z = pickTileZoom(meta, scale, fitW, pixelRatio);
    return visibleTiles(viewport, meta, z);
  }, [meta, scale, fitW, pixelRatio, viewport.left, viewport.top, viewport.width, viewport.height]);

  useEffect(() => {
    if (!incoming) {
      setShown(null);
      return;
    }
    setShown((prev) => swapPreview(prev, incoming, false));
  }, [incoming]);

  useEffect(() => {
    const my = ++gen.current;
    const abort = new AbortController();
    if (!meta || wanted.length === 0) {
      setTiles({});
      return () => abort.abort();
    }
    const keep = new Set(wanted.map((t) => tileKey(t, revision)));
    setTiles((prev) => {
      const next: Record<string, string> = {};
      for (const [k, uri] of Object.entries(prev)) if (keep.has(k)) next[k] = uri;
      return next;
    });
    (async () => {
      for (const tile of wanted) {
        if (abort.signal.aborted || gen.current !== my) return;
        const key = tileKey(tile, revision);
        try {
          const res = await fetch(tileUrl(server, meta, tile), { signal: abort.signal, ...FETCH_CREDENTIALS });
          if (!res.ok) continue;
          const blob = await res.blob();
          if (abort.signal.aborted || gen.current !== my) return;
          const uri = await blobUri(blob);
          if (abort.signal.aborted || gen.current !== my) {
            revokeUri(uri);
            return;
          }
          setTiles((prev) => ({ ...prev, [key]: uri }));
        } catch (err: any) {
          if (err?.name === "AbortError") return;
        }
      }
    })();
    return () => {
      abort.abort();
    };
  }, [server, meta?.url_template, revision, wanted.map((t) => tileKey(t, revision)).join("|")]);

  return {
    incoming,
    shown,
    markLoaded: (uri: string) => setShown((prev) => swapPreview(prev, uri, true)),
    tiles,
    wanted,
    meta,
    revision,
  };
}

async function blobUri(blob: Blob): Promise<string> {
  if (typeof URL !== "undefined" && typeof URL.createObjectURL === "function") {
    try {
      return URL.createObjectURL(blob);
    } catch {
      /* React Native may lack object URLs */
    }
  }
  const buf = await blob.arrayBuffer();
  const bytes = new Uint8Array(buf);
  let bin = "";
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  const b64 = typeof btoa === "function" ? btoa(bin) : Buffer.from(bytes).toString("base64");
  return `data:image/jpeg;base64,${b64}`;
}

function revokeUri(uri: string) {
  if (uri.startsWith("blob:") && typeof URL !== "undefined") {
    try { URL.revokeObjectURL(uri); } catch { /* ignore */ }
  }
}
