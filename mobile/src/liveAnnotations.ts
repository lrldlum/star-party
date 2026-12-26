// Live plate-solve annotation helpers: toggle persistence, labels, declutter, red-light colors.
// Fetching stays on the host API so dark-sky sites never need the public internet.

export const LABELS_PREF_KEY = "sp-live-labels";

export type PrefStore = {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
};

export type AnnotationEllipse = { rx: number; ry: number; pa_deg?: number };

export type AnnotationObject = {
  id: string;
  catalog_id: string;
  name?: string;
  common_name?: string | null;
  type?: string;
  kind?: string;
  x: number;
  y: number;
  magnitude?: number | null;
  major_arcmin?: number | null;
  minor_arcmin?: number | null;
  ellipse?: AnnotationEllipse | null;
  label?: string;
  prominence?: number;
  rank?: number;
  show_label?: boolean;
  declutter?: { priority?: number; collision?: boolean; min_sep_px?: number };
};

export type AnnotationPayload = {
  stack_id?: string;
  objects: AnnotationObject[];
  wcs?: {
    status?: string;
    approximate?: boolean;
    plate_solved?: boolean;
    source?: string;
  };
  offline?: boolean;
};

export type LabelPaint = {
  stroke: string;
  fill: string;
  text: string;
  muted: string;
  halo: string;
};

export function readLabelsPref(store: PrefStore | null | undefined): boolean {
  try {
    return store?.getItem(LABELS_PREF_KEY) === "1";
  } catch {
    return false;
  }
}

export function writeLabelsPref(store: PrefStore | null | undefined, on: boolean): void {
  try {
    store?.setItem(LABELS_PREF_KEY, on ? "1" : "0");
  } catch {
    /* preference is optional */
  }
}

export function memoryPrefStore(init: Record<string, string> = {}): PrefStore & { data: Record<string, string> } {
  const data = { ...init };
  return {
    data,
    getItem(key) { return Object.prototype.hasOwnProperty.call(data, key) ? data[key] : null; },
    setItem(key, value) { data[key] = String(value); },
  };
}

export function annotationLabel(object: AnnotationObject): string {
  if (object.label) return object.label;
  const id = object.catalog_id || object.id;
  const common = object.common_name || object.name;
  if (common && common !== id) return `${id}  ${common}`;
  return id;
}

export function annotationColors(night: boolean): LabelPaint {
  if (night) {
    return {
      stroke: "rgba(255, 48, 32, 0.72)",
      fill: "rgba(255, 36, 20, 0.06)",
      text: "#ff2414",
      muted: "rgba(255, 36, 20, 0.7)",
      halo: "rgba(0, 0, 0, 0.55)",
    };
  }
  return {
    stroke: "rgba(186, 214, 255, 0.55)",
    fill: "rgba(186, 214, 255, 0.05)",
    text: "rgba(232, 240, 255, 0.82)",
    muted: "rgba(186, 214, 255, 0.7)",
    halo: "rgba(4, 8, 16, 0.55)",
  };
}

export function nightColorsAreRedLight(paint: LabelPaint): boolean {
  const red = (value: string) => /255,\s*(36|48)|#ff2414|#ff3020/i.test(value);
  return red(paint.stroke) && red(paint.text) && !/#0f0|#00ff00|green|cyan|#0ff/i.test(paint.text + paint.stroke);
}

/** Hide colliding labels, keeping the backend rank / prominence order. */
export function declutterLabels(
  objects: AnnotationObject[],
  width: number,
  height: number,
  minSepPx = 22,
): AnnotationObject[] {
  const ranked = [...objects].sort((a, b) => (a.rank ?? 999) - (b.rank ?? 999) || (b.prominence ?? 0) - (a.prominence ?? 0));
  const placed: Array<[number, number]> = [];
  return ranked.map((object) => {
    const hinted = object.show_label !== false && !object.declutter?.collision;
    const x = object.x * width;
    const y = object.y * height;
    const sep = object.declutter?.min_sep_px ?? minSepPx;
    const blocked = placed.some(([px, py]) => Math.hypot(x - px, y - py) < sep);
    const show = hinted && !blocked;
    if (show) placed.push([x, y]);
    return { ...object, show_label: show };
  });
}

export function visibleAnnotations(objects: AnnotationObject[] | null | undefined): AnnotationObject[] {
  return (objects || []).filter((object) => Number.isFinite(object.x) && Number.isFinite(object.y));
}

export function wcsStatusLabel(payload: AnnotationPayload | null | undefined): string {
  const status = payload?.wcs?.status;
  if (status === "plate-solved") return "Plate-solved";
  if (status === "approximate") return "Approximate";
  if (status === "unavailable") return "No WCS yet";
  return "";
}

export function stackIdFrom(stack: { engine_stack_id?: string; id?: string } | null | undefined, fallback?: string | null): string | null {
  const id = stack?.engine_stack_id || stack?.id || fallback || null;
  return id ? String(id) : null;
}
