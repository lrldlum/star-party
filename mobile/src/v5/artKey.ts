// Pure (node-tested): which baked-scrim card art fits a party's target. Unknown targets get the M45 art.
export type CardArtKey = "m31" | "m42" | "m45" | "ngc7000";
export function cardArtKey(...names: (string | null | undefined)[]): CardArtKey {
  const s = names.filter(Boolean).join(" ").toLowerCase().replace(/\s+/g, " ");
  if (/\bm\s?31\b|andromeda|ngc\s?224\b/.test(s)) return "m31";
  if (/\bm\s?42\b|orion neb|ngc\s?1976\b|\bm\s?43\b/.test(s)) return "m42";
  if (/ngc\s?7000|north america|pelican|ic\s?5070/.test(s)) return "ngc7000";
  return "m45";
}
