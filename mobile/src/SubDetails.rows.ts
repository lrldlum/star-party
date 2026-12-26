// Pure rows for SubDetails.tsx (testable without react-native).
import { offsetRow, type SubOffset } from "./calibrationStatus";
import { formatStackWeightBreakdown, formatStackWeightPct } from "./stackWeight";

export type SubDetail = {
  exptime_s?: number | null; filter?: string | null; gain?: number | null; temp_c?: number | null;
  fwhm_px?: number | null; fwhm_as?: number | null; star_count?: number | null; calibrated?: string[] | null;
  offset?: SubOffset;
  stack_weight_pct?: number | null;
  weight_breakdown?: { noise?: number | null; sharpness?: number | null; overlap?: number | null } | null;
};

export function subDetailRows(s: SubDetail): { label: string; value: string; quiet?: boolean }[] {
  const rows: { label: string; value: string; quiet?: boolean }[] = [];
  if (s.exptime_s != null) rows.push({ label: "Exposure", value: s.exptime_s >= 60 ? `${+(s.exptime_s / 60).toFixed(1)} min` : `${s.exptime_s} s` });
  if (s.filter !== undefined) rows.push({ label: "Filter", value: s.filter || "None (colour)" });
  if (s.gain != null) rows.push({ label: "Gain", value: String(s.gain) });
  if (s.temp_c != null) rows.push({ label: "Sensor", value: `${s.temp_c} °C` });
  if (s.fwhm_px != null) rows.push({ label: "FWHM", value: `${s.fwhm_px.toFixed(1)} px${s.fwhm_as != null ? ` · ${s.fwhm_as.toFixed(1)}″` : ""}` });
  if (s.star_count != null) rows.push({ label: "Stars", value: String(s.star_count) });
  if (s.stack_weight_pct != null || s.weight_breakdown) {
    rows.push({ label: "Stack weight", value: formatStackWeightPct(s) });
    rows.push({ label: "Weight breakdown", value: formatStackWeightBreakdown(s.weight_breakdown), quiet: true });
  }
  if (s.calibrated) rows.push({ label: "Calibration", value: s.calibrated.length ? s.calibrated.map(calName).join(" · ") : "None" });
  const off = offsetRow(s.offset);
  // Path (c) reads "Offset estimated · 502 ADU" (the label already says estimated).
  if (off) rows.push({ label: off.label, value: off.label === "Offset estimated" ? off.value.replace(/^estimated · /, "") : off.value, quiet: true });
  return rows;
}

function calName(k: string) {
  return ({ flat: "Flats", darkflat: "Flat darks", dark: "Darks", bias: "Bias" } as Record<string, string>)[k] ?? k;
}

