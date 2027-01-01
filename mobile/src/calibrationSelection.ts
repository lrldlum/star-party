import type { CalibrationKind } from "./asiair/names";
export const CALIBRATION_KINDS = ["flat", "dark", "bias", "darkflat"] as const;
export const key = (value: string | undefined) => {
  const normalized = (value ?? "").trim().toUpperCase();
  return ["NONE", "NO FILTER", "UNFILTERED", "N/A"].includes(normalized) ? "" : normalized;
};

type Source = "auto" | "local" | "asiair";
export type Selection = {
  kind: CalibrationKind;
  filter: string;
  source: Source;
  master: boolean;
  files: string[];
  warnings: string[];
  metadata?: Array<Record<string, unknown>>;
  saved_at?: string | null;
};
export function calibrationEndpoint(rigId: number) {
  return `/api/me/rigs/${rigId}/calibration`;
}

// One pick switches the entire rig to manual. Never enqueue Auto frames for the missing kinds.
export function manualKindsForRig(rows: Selection[]): CalibrationKind[] {
  return rows.length ? [...CALIBRATION_KINDS] : [];
}
