// Copy for the Uncalibrated badge. Manual per-user calibration only.

export const UNCALIBRATED_BADGE = "⚠ Uncalibrated";
export const UNCALIBRATED_EXPLAIN = "Your subs are stacked without flats/darks";
export const ADD_CALIBRATION_FRAMES = "Add calibration frames";

export function showsUncalibratedBadge(labels: readonly string[]): boolean {
  return labels.some((label) => label === "Uncalibrated" || label === UNCALIBRATED_BADGE);
}
