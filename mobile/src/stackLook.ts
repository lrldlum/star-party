// Host display sliders for the live stack preview. Dec 6 acceptance values are the reset point.
// These numbers are display-only: they never describe the master or render_final defaults.

export type LookGroup = "stretch" | "gradient" | "colorcal" | "deconv" | "star_reduction" | "noise";

export type DisplayLook = {
  stretch: { strength: number; black_point: number; midtone: number; saturation: number };
  gradient: { strength: number; order: number; method: string };
  colorcal: { strength: number; fallback: string };
  deconv: { strength: number; iterations: number; psf_px: number };
  star_reduction: { strength: number };
  noise: { strength: number };
  applied_version: number;
  set_by: string | null;
  preset: string;
};

export type SliderSpec = {
  group: LookGroup;
  key: string;
  label: string;
  min: number;
  max: number;
  step: number;
  format: (value: number) => string;
};

export const DEC6_LOOK: DisplayLook = {
  stretch: { strength: 1, black_point: 0, midtone: 0.5, saturation: 1.15 },
  gradient: { strength: 1, order: 2, method: "polynomial" },
  colorcal: { strength: 1, fallback: "star-average" },
  deconv: { strength: 0.6, iterations: 6, psf_px: 15 },
  star_reduction: { strength: 0.45 },
  noise: { strength: 0.25 },
  applied_version: 0,
  set_by: null,
  preset: "auto",
};

export const LOOK_SLIDERS: SliderSpec[] = [
  { group: "stretch", key: "strength", label: "Stretch strength", min: 0, max: 1, step: 0.01, format: (v) => v.toFixed(2) },
  { group: "stretch", key: "black_point", label: "Black point", min: 0, max: 0.05, step: 0.0001, format: (v) => `${(v * 100).toFixed(2)} %` },
  { group: "stretch", key: "midtone", label: "Midtones · shadows", min: 0.05, max: 0.95, step: 0.01, format: (v) => v.toFixed(2) },
  { group: "stretch", key: "saturation", label: "Saturation", min: 0, max: 2, step: 0.01, format: (v) => `${v.toFixed(2)}×` },
  { group: "gradient", key: "strength", label: "Gradient", min: 0, max: 1, step: 0.01, format: (v) => v.toFixed(2) },
  { group: "colorcal", key: "strength", label: "Colour calibration", min: 0, max: 1, step: 0.01, format: (v) => v.toFixed(2) },
  { group: "deconv", key: "strength", label: "Deconvolution", min: 0, max: 1, step: 0.01, format: (v) => v.toFixed(2) },
  { group: "deconv", key: "iterations", label: "Deconv iterations", min: 1, max: 12, step: 1, format: (v) => String(Math.round(v)) },
  { group: "star_reduction", key: "strength", label: "Star reduction", min: 0, max: 1, step: 0.01, format: (v) => v.toFixed(2) },
  { group: "noise", key: "strength", label: "Noise reduction", min: 0, max: 1, step: 0.01, format: (v) => v.toFixed(2) },
];

export const PREVIEW_DEBOUNCE_MS = 400;

export function cloneLook(look: DisplayLook = DEC6_LOOK): DisplayLook {
  return JSON.parse(JSON.stringify(look)) as DisplayLook;
}

export function sliderValue(look: DisplayLook, spec: SliderSpec): number {
  const group = look[spec.group] as Record<string, number>;
  const value = group[spec.key];
  return typeof value === "number" ? value : spec.min;
}

export function withSlider(look: DisplayLook, spec: SliderSpec, value: number): DisplayLook {
  const next = cloneLook(look);
  const group = next[spec.group] as Record<string, number | string>;
  group[spec.key] = spec.step >= 1 ? Math.round(value) : Math.round(value * 1000) / 1000;
  next.preset = "custom";
  return next;
}

export function chipText(look: DisplayLook): string {
  const s = look.stretch;
  const d = look.deconv;
  return [
    "Stretch set by host",
    `sat ${s.saturation.toFixed(2)}×`,
    `black ${(s.black_point * 100).toFixed(2)}%`,
    `mid ${s.midtone.toFixed(2)}`,
    `gradient ${look.gradient.strength.toFixed(2)}`,
    `colour ${look.colorcal.strength.toFixed(2)}`,
    `deconv ${d.strength.toFixed(2)}/${Math.round(d.iterations)}`,
    `stars ${look.star_reduction.strength.toFixed(2)}`,
    `noise ${look.noise.strength.toFixed(2)}`,
  ].join(" · ");
}

/** Call `run` only after `wait` ms of quiet. Each new call drops the previous one. */
export function createDebounce(wait = PREVIEW_DEBOUNCE_MS) {
  let timer: ReturnType<typeof setTimeout> | null = null;
  return {
    push(run: () => void) {
      if (timer) clearTimeout(timer);
      timer = setTimeout(() => {
        timer = null;
        run();
      }, wait);
    },
    flush(run: () => void) {
      if (timer) clearTimeout(timer);
      timer = null;
      run();
    },
    cancel() {
      if (timer) clearTimeout(timer);
      timer = null;
    },
  };
}
