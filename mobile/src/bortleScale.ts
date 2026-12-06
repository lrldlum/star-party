/** Bortle chip colours and class names. The number is always drawn, so colour is not the only cue. */

export const BORTLE_CLASS: Record<number, { name: string; nelm: string; sqm: string; color: string }> = {
  1: { name: "Excellent dark site", nelm: "7.6–8.0", sqm: "≥ 21.99", color: "#7C8CFF" },
  2: { name: "Typical dark site", nelm: "7.1–7.5", sqm: "21.89–21.99", color: "#4C9FFF" },
  3: { name: "Rural sky", nelm: "6.6–7.0", sqm: "21.69–21.89", color: "#3ED0E0" },
  4: { name: "Rural / suburban transition", nelm: "6.1–6.5", sqm: "21.25–21.69", color: "#62D6BE" },
  5: { name: "Suburban sky", nelm: "5.6–6.0", sqm: "20.49–21.25", color: "#C6E36A" },
  6: { name: "Bright suburban sky", nelm: "5.1–5.5", sqm: "19.50–20.49", color: "#F6CB62" },
  7: { name: "Suburban / urban transition", nelm: "4.6–5.0", sqm: "18.94–19.50", color: "#F2A65E" },
  8: { name: "City sky", nelm: "4.1–4.5", sqm: "18.38–18.94", color: "#FF8A7A" },
  9: { name: "Inner-city sky", nelm: "≤ 4.0", sqm: "< 18.38", color: "#F4F7FB" },
};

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
