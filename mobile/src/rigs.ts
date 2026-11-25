// Rigs on the Profile: the same optics the server computes (backend/app/rigs.py), for a live preview while
// editing, plus form helpers. The server is the source of truth (POST /api/me/rigs validates again).
export type RigColor = "osc" | "mono";
export type RigSpec = {
  name: string;
  camera: { model: string; color: RigColor; pixel_um: number; width_px: number; height_px: number; sensor_w_mm?: number; sensor_h_mm?: number };
  telescope: { model: string; aperture_mm: number; focal_mm: number };
  mount: { model: string };
  reducer: { model: string; factor: number };
  binning: number;
  filter?: { model: string } | null; // rig-avatars SPEC 1.5 (optional; flats are matched per filter)
};
export type Rig = RigSpec & { id: number; is_default: boolean; computed: RigOptics };
export type RigOptics = {
  effective_focal_mm: number; f_ratio: number; image_scale_arcsec_px: number; fov_deg: [number, number]; fov_arcmin: [number, number];
  binned_px: [number, number]; label: string;
};

export function blankRig(): RigSpec {
  return {
    name: "", camera: { model: "", color: "osc", pixel_um: 0, width_px: 0, height_px: 0 },
    telescope: { model: "", aperture_mm: 0, focal_mm: 0 }, mount: { model: "" }, reducer: { model: "None", factor: 1 }, binning: 1,
  };
}

export const JUSTIN_DEFAULT: RigSpec = {
  name: "Backyard Newt",
  camera: { model: "ZWO ASI2600MC Pro", color: "osc", pixel_um: 3.76, width_px: 6248, height_px: 4176 },
  telescope: { model: "Justin's 600 mm Newtonian (150 mm f/4)", aperture_mm: 150, focal_mm: 600 },
  mount: { model: "ZWO AM5" }, reducer: { model: "None", factor: 1 }, binning: 1,
};

const r = (v: number, d: number) => Math.round(v * 10 ** d) / 10 ** d;

/** Errors per field, in the server's words; empty when the rig is valid. */
export function rigErrors(s: RigSpec): Record<string, string> {
  const e: Record<string, string> = {};
  if (!s.name.trim()) e.name = "Rig name is required";
  if (!(s.camera.pixel_um >= 0.5 && s.camera.pixel_um <= 30)) e.pixel = "Pixel size (µm) must be between 0.5 and 30";
  if (!(s.camera.width_px > 0 && s.camera.height_px > 0)) e.sensor = "Give the sensor size in mm or in pixels";
  if (!(s.telescope.aperture_mm >= 10 && s.telescope.aperture_mm <= 2000)) e.aperture = "Aperture (mm) must be between 10 and 2000";
  if (!(s.telescope.focal_mm >= 20 && s.telescope.focal_mm <= 20000)) e.focal = "Focal length (mm) must be between 20 and 20000";
  if (!(s.reducer.factor >= 0.3 && s.reducer.factor <= 3)) e.reducer = "Reducer / flattener factor must be between 0.3 and 3";
  if (![1, 2, 3, 4].includes(s.binning)) e.binning = "Binning must be 1x1, 2x2, 3x3 or 4x4";
  return e;
}

export function rigOptics(s: RigSpec): RigOptics | null {
  if (Object.keys(rigErrors({ ...s, name: s.name || "x" })).length) return null;
  const efl = s.telescope.focal_mm * s.reducer.factor;
  const b = s.binning;
  const scale = (206.265 * s.camera.pixel_um * b) / efl;
  const wmm = s.camera.sensor_w_mm ?? (s.camera.width_px * s.camera.pixel_um) / 1000;
  const hmm = s.camera.sensor_h_mm ?? (s.camera.height_px * s.camera.pixel_um) / 1000;
  const deg = (mm: number) => (2 * Math.atan(mm / (2 * efl)) * 180) / Math.PI;
  const fw = deg(wmm), fh = deg(hmm);
  return {
    effective_focal_mm: r(efl, 1), f_ratio: r(efl / s.telescope.aperture_mm, 2), image_scale_arcsec_px: r(scale, 3),
    fov_deg: [r(fw, 4), r(fh, 4)], fov_arcmin: [r(fw * 60, 1), r(fh * 60, 1)],
    binned_px: [Math.floor(s.camera.width_px / b), Math.floor(s.camera.height_px / b)],
    label: `${efl.toFixed(0)} mm f/${(efl / s.telescope.aperture_mm).toFixed(1)} · ${scale.toFixed(2)}"/px · ${(fw * 60).toFixed(0)}'×${(fh * 60).toFixed(0)}'`,
  };
}

/** "134.6′ × 90.0′" or "2.24° × 1.50°" for wide fields. */
export function fovText(o: RigOptics): string {
  const [w, h] = o.fov_arcmin;
  return w >= 120 ? `${(w / 60).toFixed(1)}° × ${(h / 60).toFixed(1)}°` : `${w.toFixed(1)}′ × ${h.toFixed(1)}′`;
}

export function rigSubtitle(s: RigSpec): string {
  const red = s.reducer.factor !== 1 ? ` · ${s.reducer.factor}×` : "";
  return `${s.camera.model || "Camera"} · ${s.telescope.model || "Scope"}${red}${s.binning > 1 ? ` · bin ${s.binning}` : ""}`;
}

/** Apply a camera preset (from GET /api/rigs/presets) to a rig being edited. */
export function withCamera(s: RigSpec, p: { model: string; color: RigColor; pixel_um: number; width_px: number; height_px: number }): RigSpec {
  return { ...s, camera: { model: p.model, color: p.color, pixel_um: p.pixel_um, width_px: p.width_px, height_px: p.height_px } };
}
export function withTelescope(s: RigSpec, p: { model: string; aperture_mm: number; focal_mm: number }): RigSpec {
  return { ...s, telescope: { model: p.model, aperture_mm: p.aperture_mm, focal_mm: p.focal_mm } };
}

/** The rig a join should use: the picked one, else the default, else none. */
export function joinRig(rigs: Pick<Rig, "id" | "is_default">[], picked?: number | null): number | null {
  if (picked && rigs.some((x) => x.id === picked)) return picked;
  return rigs.find((x) => x.is_default)?.id ?? null;
}
