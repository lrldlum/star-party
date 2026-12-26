// Progressive Live preview: pick the fast compressed URL, keep the previous image on screen while the
// next one loads, and compute which full-res tiles cover the zoomed viewport.

export const TILE_ZOOM_FROM = 1.5;
export const DEFAULT_TILE_SIZE = 256;

export type TileMeta = {
  width: number;
  height: number;
  tile_size?: number;
  min_zoom?: number;
  max_zoom: number;
  revision?: string | number;
  version?: number;
  url_template: string;
};

export type TileId = { z: number; x: number; y: number };

export type ViewportFrac = { left: number; top: number; width: number; height: number };

/** Prefer the host display look, then the fast compressed preview, then the legacy preview URL. */
export function livePreviewPath(stack: any): string | null {
  if (!stack) return null;
  if (stack.display_preview_url) return stack.display_preview_url;
  if (stack.progressive_preview_url) return stack.progressive_preview_url;
  return stack.preview_url ?? null;
}

export function livePreviewUri(stack: any, server: string): string | null {
  const path = livePreviewPath(stack);
  return path ? server + path : null;
}

/** Keep the previous image visible until the incoming preview has loaded (no blank flash). */
export function swapPreview(shown: string | null, incoming: string | null, incomingLoaded: boolean): string | null {
  if (!incoming) return shown;
  if (incomingLoaded) return incoming;
  return shown;
}

export function shouldLoadTiles(scale: number, from = TILE_ZOOM_FROM): boolean {
  return scale > from;
}

export function zoomScale(z: number, maxZoom: number): number {
  return 2 ** (z - maxZoom);
}

export function pickTileZoom(meta: TileMeta, scale: number, fitW: number, pixelRatio: number): number {
  const maxZ = Math.max(0, Math.floor(meta.max_zoom));
  const minZ = Math.max(0, Math.floor(meta.min_zoom ?? 0));
  const needed = Math.max(1, scale * fitW * Math.max(1, pixelRatio));
  let chosen = minZ;
  for (let z = minZ; z <= maxZ; z++) {
    const levelW = Math.max(1, Math.round(meta.width * zoomScale(z, maxZ)));
    chosen = z;
    if (levelW >= needed) break;
  }
  return chosen;
}

/** Tiles that intersect the viewport rectangle (fractions of the image, 0..1). */
export function visibleTiles(rect: ViewportFrac, meta: TileMeta, z: number): TileId[] {
  const tile = Math.max(1, meta.tile_size || DEFAULT_TILE_SIZE);
  const maxZ = Math.max(0, Math.floor(meta.max_zoom));
  const zz = Math.min(maxZ, Math.max(0, Math.floor(z)));
  const levelW = Math.max(1, Math.round(meta.width * zoomScale(zz, maxZ)));
  const levelH = Math.max(1, Math.round(meta.height * zoomScale(zz, maxZ)));
  const cols = Math.max(1, Math.ceil(levelW / tile));
  const rows = Math.max(1, Math.ceil(levelH / tile));
  const left = Math.max(0, Math.min(1, rect.left));
  const top = Math.max(0, Math.min(1, rect.top));
  const right = Math.max(left, Math.min(1, rect.left + rect.width));
  const bottom = Math.max(top, Math.min(1, rect.top + rect.height));
  const x0 = Math.max(0, Math.floor((left * levelW) / tile));
  const y0 = Math.max(0, Math.floor((top * levelH) / tile));
  const x1 = Math.min(cols - 1, Math.max(x0, Math.ceil((right * levelW) / tile) - 1));
  const y1 = Math.min(rows - 1, Math.max(y0, Math.ceil((bottom * levelH) / tile) - 1));
  const out: TileId[] = [];
  for (let y = y0; y <= y1; y++) {
    for (let x = x0; x <= x1; x++) out.push({ z: zz, x, y });
  }
  return out;
}

export function tileKey(tile: TileId, revision: string | number | undefined): string {
  return `${revision ?? ""}:${tile.z}/${tile.x}/${tile.y}`;
}

export function tileUrl(server: string, meta: TileMeta, tile: TileId): string {
  const path = meta.url_template
    .replace("{z}", String(tile.z))
    .replace("{x}", String(tile.x))
    .replace("{y}", String(tile.y));
  return path.startsWith("http") ? path : server + path;
}

export function tileLayout(tile: TileId, meta: TileMeta, viewW: number, viewH: number) {
  const size = Math.max(1, meta.tile_size || DEFAULT_TILE_SIZE);
  const maxZ = Math.max(0, Math.floor(meta.max_zoom));
  const levelW = Math.max(1, Math.round(meta.width * zoomScale(tile.z, maxZ)));
  const levelH = Math.max(1, Math.round(meta.height * zoomScale(tile.z, maxZ)));
  return {
    left: (tile.x * size / levelW) * viewW,
    top: (tile.y * size / levelH) * viewH,
    width: (Math.min(size, levelW - tile.x * size) / levelW) * viewW,
    height: (Math.min(size, levelH - tile.y * size) / levelH) * viewH,
  };
}
