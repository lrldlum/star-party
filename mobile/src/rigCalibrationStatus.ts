import type { CalibrationKind } from "./asiair/names";
import type { Selection } from "./calibrationSelection";

export const RIG_CALIBRATION_KINDS: Array<{ kind: CalibrationKind; title: string }> = [
  { kind: "dark", title: "Darks" },
  { kind: "flat", title: "Flats" },
  { kind: "bias", title: "Biases" },
  { kind: "darkflat", title: "Dark Flats" },
];

export type SavedCalibration = Selection & {
  metadata?: Array<Record<string, unknown>>;
  saved_at?: string | null;
};

export type RigCalibrationStatus = {
  kind: CalibrationKind;
  title: string;
  ready: boolean;
  frames: number;
  capturedAt: string | null;
  capturedLabel: string;
};

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function formatCaptureDate(raw: string | null | undefined): string {
  if (!raw) return "";
  const parsed = new Date(raw);
  if (Number.isNaN(parsed.getTime())) {
    const day = String(raw).slice(0, 10);
    const fallback = new Date(`${day}T00:00:00Z`);
    if (Number.isNaN(fallback.getTime())) return "";
    return `${MONTHS[fallback.getUTCMonth()]} ${fallback.getUTCDate()}, ${fallback.getUTCFullYear()}`;
  }
  return `${MONTHS[parsed.getUTCMonth()]} ${parsed.getUTCDate()}, ${parsed.getUTCFullYear()}`;
}

export function captureStamp(row: SavedCalibration): string | null {
  const meta = row.metadata || [];
  for (const item of meta) {
    const dateObs = item?.date_obs ?? item?.DATE_OBS ?? item?.["DATE-OBS"];
    if (typeof dateObs === "string" && dateObs.trim()) return dateObs.trim();
  }
  if (row.saved_at) return row.saved_at;
  return null;
}

export function rigCalibrationStatus(rows: SavedCalibration[], kind: CalibrationKind, title: string): RigCalibrationStatus {
  const saved = rows.filter((row) => row.kind === kind);
  const frames = saved.reduce((sum, row) => sum + (row.files?.length || 0), 0);
  const stamps = saved.map(captureStamp).filter((value): value is string => !!value).sort();
  const capturedAt = stamps[0] || null;
  return {
    kind,
    title,
    ready: saved.length > 0,
    frames: saved.length ? (frames || saved.length) : 0,
    capturedAt,
    capturedLabel: formatCaptureDate(capturedAt),
  };
}

export function calibrationChipLabel(status: RigCalibrationStatus): string {
  if (!status.ready) return `${status.title} ○`;
  return status.capturedLabel ? `${status.title} ✓ ${status.capturedLabel}` : `${status.title} ✓`;
}
