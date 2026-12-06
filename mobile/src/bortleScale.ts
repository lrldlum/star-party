/** Chip colours from the Sky Checker mockup (`BCOL` in docs/design/sky_checker/html/common.py).
 *  Fill is 16% and the border is 50%. B5 is the scale's lime, rgb(166, 222, 107), not a flatter green. */

export const BORTLE_RGB: Record<number, string> = {
  1: "124,140,255",
  2: "91,164,255",
  3: "69,196,234",
  4: "98,214,190",
  5: "166,222,107",
  6: "246,203,98",
  7: "242,166,94",
  8: "255,122,122",
  9: "242,245,249",
};

export const BORTLE_CLASS: Record<number, { name: string; nelm: string; sqm: string; color: string }> = {
  1: { name: "Excellent dark site", nelm: "7.6–8.0", sqm: "≥ 21.99", color: `rgb(${BORTLE_RGB[1]})` },
  2: { name: "Typical dark site", nelm: "7.1–7.5", sqm: "21.89–21.99", color: `rgb(${BORTLE_RGB[2]})` },
  3: { name: "Rural sky", nelm: "6.6–7.0", sqm: "21.69–21.89", color: `rgb(${BORTLE_RGB[3]})` },
  4: { name: "Rural / suburban transition", nelm: "6.1–6.5", sqm: "21.25–21.69", color: `rgb(${BORTLE_RGB[4]})` },
  5: { name: "Suburban sky", nelm: "5.6–6.0", sqm: "20.49–21.25", color: `rgb(${BORTLE_RGB[5]})` },
  6: { name: "Bright suburban sky", nelm: "5.1–5.5", sqm: "19.50–20.49", color: `rgb(${BORTLE_RGB[6]})` },
  7: { name: "Suburban / urban transition", nelm: "4.6–5.0", sqm: "18.94–19.50", color: `rgb(${BORTLE_RGB[7]})` },
  8: { name: "City sky", nelm: "4.1–4.5", sqm: "18.38–18.94", color: `rgb(${BORTLE_RGB[8]})` },
  9: { name: "Inner-city sky", nelm: "≤ 4.0", sqm: "< 18.38", color: `rgb(${BORTLE_RGB[9]})` },
};

/** Red night: brightness only. B8 and B9 are solid red with black text. */
export const RED_FILL = ["#000000", "#080000", "#100000", "#1A0000", "#240000", "#300000", "#3E0000", "#FF0000", "#FF0000"];
export const RED_BORDER = ["#4D0000", "#5E0000", "#700000", "#880000", "#A00000", "#C00000", "#E00000", "#FF0000", "#FF0000"];

/** SPEC table. A boundary belongs to the darker class (21.69 is 3). */
export function bortleFromSqm(sqm: number): number | null {
  if (sqm < 16 || sqm > 22.5) return null;
  const v = Math.round(sqm * 100) / 100;
  const bounds: [number, number][] = [[21.99, 1], [21.89, 2], [21.69, 3], [21.25, 4], [20.49, 5], [19.5, 6], [18.94, 7], [18.38, 8]];
  for (const [lower, klass] of bounds) if (v >= lower) return klass;
  return 9;
}

export function sourceLabel(source?: string | null): string {
  if (source === "sqm") return "SQM measured";
  if (source === "manual") return "Manual";
  return "Estimated";
}

/** Party chips never include a coordinate. */
export function publicBortle(card: { bortle?: number | null; source?: string | null } | null | undefined): { bortle: number | null; source: string } | null {
  if (!card || card.bortle == null) return null;
  return { bortle: card.bortle, source: card.source === "sqm" || card.source === "manual" ? card.source : "estimated" };
}
