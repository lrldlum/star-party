/** Format persisted stack weights for the live dashboard and sub lists. */

export type WeightBreakdown = {
  noise?: number | null;
  sharpness?: number | null;
  overlap?: number | null;
  fwhm_unit?: string | null;
};

export type StackWeightFields = {
  stack_weight?: number | null;
  stack_weight_pct?: number | null;
  weight_pct?: number | null;
  weight_breakdown?: WeightBreakdown | null;
};

export function stackWeightPct(row: StackWeightFields | null | undefined): number | null {
  if (!row) return null;
  const value = row.stack_weight_pct ?? row.weight_pct;
  if (value == null || !Number.isFinite(Number(value))) return null;
  return Number(value);
}

export function formatStackWeightPct(row: StackWeightFields | null | undefined): string {
  const pct = stackWeightPct(row);
  if (pct == null) return "—";
  return `${pct.toFixed(1)}%`;
}

export function formatFactor(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(Number(value))) return "—";
  return Number(value).toFixed(2);
}

export function formatStackWeightBreakdown(breakdown: WeightBreakdown | null | undefined): string {
  if (!breakdown) return "Noise — · Sharpness — · Overlap —";
  return `Noise ${formatFactor(breakdown.noise)} · Sharpness ${formatFactor(breakdown.sharpness)} · Overlap ${formatFactor(breakdown.overlap)}`;
}

export function stackWeightTitle(row: StackWeightFields | null | undefined): string {
  const pct = formatStackWeightPct(row);
  const detail = formatStackWeightBreakdown(row?.weight_breakdown);
  return `Stack weight ${pct}. ${detail}`;
}
