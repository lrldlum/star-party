// Party-wide calibration (host and members): one check or cross per kind, per camera, plus the warning when a
// camera that needs darks does not have a matching set. Same rules as backend/app/party_calibration.py.
// The per-person Flats / Darks / Bias pills stay on the join request; this is the whole party.

export const RUIN = "Missing darks from one member can ruin the shared master calibration for everyone.";

export type CalKind = "flat" | "darkflat" | "dark" | "bias";
export type KindMark = { kind: CalKind | string; label?: string; mark: "check" | "cross"; count?: number; required?: boolean };
export type CalGroup = {
  kind: string;
  gain?: number | null;
  offset?: number | null;
  exposure_s?: number | null;
  temperature_c?: number | null;
  count: number;
  members?: { display_name?: string; count: number }[];
};
export type CalGap = { detail?: string };
export type PartyCamera = {
  camera: string;
  needs_darks?: boolean;
  darks?: "required" | "not_required" | "recommended";
  reason?: string;
  status?: "insufficient" | "sufficient";
  kinds?: KindMark[];
  groups?: CalGroup[];
  gaps?: CalGap[];
};
export type PartyCalibration = {
  insufficient?: boolean;
  warning?: string | null;
  cameras?: PartyCamera[];
};

const KIND_LABEL: Record<string, string> = { flat: "Flats", darkflat: "Dark flats", dark: "Darks", bias: "Bias" };

export function cameraKey(model: string | null | undefined): string {
  if (!model) return "";
  let text = model.toUpperCase().replace(/[^A-Z0-9]/g, "");
  if (text.startsWith("ZWO")) text = text.slice(3);
  if (text.endsWith("PRO")) text = text.slice(0, -3);
  return text;
}

export function cameraNeedsDarks(model: string | null | undefined): { needs: boolean; level: "required" | "not_required" | "recommended"; reason: string } {
  const key = cameraKey(model);
  if (key === "ASI294MC" || key === "ASI294MM") return { needs: true, level: "required", reason: "amp glow" };
  if (key === "ASI2600MC") return { needs: false, level: "not_required", reason: "flats plus dark flats or bias are enough" };
  if (key === "SEESTARS50" || key === "SEESTARS30") return { needs: true, level: "recommended", reason: "Seestar lights benefit from matching darks" };
  if (!key) return { needs: false, level: "not_required", reason: "" };
  return { needs: true, level: "recommended", reason: "unknown camera" };
}

/** Short line under a join request when that person's camera needs darks and they have uploaded none. */
export function joinDarksWarning(person: { camera?: string | null; calibration?: { known?: boolean; darks?: boolean | null } | null; darks_warning?: string | null }): string | null {
  if (person.darks_warning) return person.darks_warning;
  const camera = person.camera?.trim();
  if (!camera) return null;
  const policy = cameraNeedsDarks(camera);
  if (!policy.needs) return null;
  if (person.calibration?.darks) return null;
  const lead = policy.level === "required"
    ? "Needs darks (amp glow) and has none."
    : "Darks recommended for this camera, and has none.";
  return `${lead} ${RUIN}`;
}

export function cameraSlug(name: string): string {
  return name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
}

function num(value: number | null | undefined): string | null {
  if (value == null || Number.isNaN(value)) return null;
  if (Math.abs(value - Math.round(value)) < 1e-6) return String(Math.round(value));
  return String(Math.round(value * 10000) / 10000);
}

export function groupLine(group: CalGroup): string {
  const bits = [KIND_LABEL[group.kind] || group.kind];
  const gain = num(group.gain);
  const offset = num(group.offset);
  const exposure = num(group.exposure_s);
  const temp = num(group.temperature_c);
  if (gain != null) bits.push(`gain ${gain}`);
  if (offset != null) bits.push(`offset ${offset}`);
  if (exposure != null) bits.push(`${exposure} s`);
  if (temp != null) bits.push(`${temp} °C`);
  const who = (group.members || []).map((member) => member.display_name).filter(Boolean).join(", ");
  const frames = `${group.count} ${group.count === 1 ? "frame" : "frames"}`;
  return `${bits.join(" · ")} · ${frames}${who ? ` · ${who}` : ""}`;
}

export type KindView = { kind: string; text: string; tone: "ok" | "bad" | "muted"; testID: string };
export type CameraView = { camera: string; testID: string; reason: string; status: string; kinds: KindView[]; lines: string[]; gaps: string[] };
export type PartyCalibrationView = { title: string; banner: string | null; cameras: CameraView[]; empty: string | null };

export function partyCalibrationView(calibration: PartyCalibration | null | undefined): PartyCalibrationView | null {
  if (!calibration) return null;
  const cameras = (calibration.cameras || []).map((camera) => {
    const slug = cameraSlug(camera.camera);
    const kinds = (camera.kinds || []).map((kind) => {
      const required = kind.required !== false;
      const tone: KindView["tone"] = kind.mark === "check" ? "ok" : required ? "bad" : "muted";
      const label = kind.label || KIND_LABEL[kind.kind] || kind.kind;
      const count = typeof kind.count === "number" ? ` · ${kind.count}` : "";
      return {
        kind: kind.kind,
        text: `${kind.mark === "check" ? "✓" : "✗"} ${label}${count}`,
        tone,
        testID: `party-cal-${slug}-${kind.kind}`,
      };
    });
    return {
      camera: camera.camera,
      testID: `party-cal-${slug}`,
      reason: camera.reason || "",
      status: camera.status || "sufficient",
      kinds,
      lines: (camera.groups || []).map(groupLine),
      gaps: (camera.gaps || []).map((gap) => gap.detail).filter((line): line is string => !!line),
    };
  });
  return {
    title: "Party calibration",
    banner: calibration.insufficient && calibration.warning ? calibration.warning : null,
    cameras,
    empty: cameras.length ? null : "No cameras in this party yet.",
  };
}
