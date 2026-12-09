import catalog from "./starboard-manifest.json";

export const assetRoot = "/static/starboard/";

type Artwork = { thumbnail: string; wide?: string; detail?: string };
export const catalogArt: Record<string, Artwork> = catalog;

export function targetArtwork(name: string): Artwork | undefined {
  const designation = name.match(/^(M\s*81\s*(?:\/|[+–-])?\s*M\s*82|(?:NGC|IC|M)\s*\d+)\b/i)?.[0];
  if (!designation) return undefined;
  const key = designation.replace(/\s+/g, "").toUpperCase();
  return catalogArt[key.startsWith("M81") && key.endsWith("M82") ? "M81-M82" : key];
}
