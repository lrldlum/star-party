// True Red-Light Night Mode: persist the preference, switch theme tokens, and
// apply the html.night / RN theme class. Default Wave 2 Starboard tokens stay
// untouched while night mode is off.

export const NIGHT_KEY = "sp-night";
export const CANVAS_KEY = "sp-night-canvas";
export const NIGHT_CLASS = "night";
export const CANVAS_COLOR_CLASS = "canvas-color";
export const THEME_DAY = "theme-starboard";
export const THEME_NIGHT = "theme-night";

export type PrefStore = {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
};

export type ClassListLike = {
  toggle(name: string, force?: boolean): unknown;
  contains?(name: string): boolean;
};

export type ThemeRoot = {
  classList: ClassListLike;
  dataset?: { theme?: string };
};

/** Apple Music observatory day tokens for iPhone / Android. Night mode never writes these while off. */
export const DAY_TOKENS = {
  bg: "#101216", bg2: "#181A1F", surf: "#181A1F", surf2: "#1C1F26", surf3: "#242830",
  line: "rgba(255,255,255,0.09)", line2: "rgba(255,255,255,0.14)",
  ink: "#F5F5F7", ink2: "#D2D2D7", ink3: "#A1A1A6",
  pri: "#F2A65E", pri2: "#FFC184", priInk: "#1a1208",
  acc: "#62D6BE", accBg: "rgba(98,214,190,0.12)",
  err: "#FF6961", errBg: "rgba(255,105,97,0.10)", errLine: "rgba(255,105,97,0.55)",
  warn: "#F2A65E", warnBg: "rgba(242,166,94,0.10)",
  live: "#FF6961", track: "#242830",
  glass: "rgba(24,26,31,0.72)",
  glass2: "rgba(24,26,31,0.86)",
  hair: "rgba(255,255,255,0.09)",
  hud: "rgba(10,12,16,0.62)",
  composer: "rgba(16,18,22,0.86)",
  sheet: "#181A1F", backdrop: "rgba(0,0,0,0.55)",
  field: "rgba(24,26,31,0.72)", fieldLine: "rgba(255,255,255,0.11)",
  card: "#181A1F", muted: "#A1A1A6", amber: "#F2A65E", amberInk: "#1a1208", teal: "#62D6BE", rose: "#FF6961",
} as const;

export const STARBOARD_DAY = {
  bg: "#101216",
  panel: "rgba(255,255,255,.06)",
  raised: "rgba(255,255,255,.10)",
  border: "rgba(255,255,255,.09)",
  primary: "#F2A65E",
  text: "#F5F5F7",
  muted: "#A1A1A6",
} as const;

/** Pure red/black. Every chromatic token has G = 0 and B = 0. */
export const NIGHT_TOKENS = {
  bg: "#000000", bg2: "#0A0000", surf: "#120000", surf2: "#140000", surf3: "#2A0000",
  line: "#5A0000", line2: "#7A0000",
  ink: "#FF0000", ink2: "#F00000", ink3: "#C40000",
  pri: "#FF0000", pri2: "#FF0000", priInk: "#140000",
  acc: "#E00000", accBg: "#1A0000",
  err: "#FF0000", errBg: "rgba(255,0,0,0.12)", errLine: "rgba(255,0,0,0.55)",
  warn: "#FF0000", warnBg: "rgba(255,0,0,0.10)",
  live: "#FF0000", track: "#3A0000",
  glass: "rgba(18,0,0,0.88)",
  glass2: "rgba(20,0,0,0.90)",
  hair: "rgba(255,0,0,0.22)",
  hud: "rgba(0,0,0,0.72)",
  composer: "rgba(8,0,0,0.92)",
  sheet: "#120000", backdrop: "rgba(0,0,0,0.72)",
  field: "rgba(10,0,0,0.78)", fieldLine: "rgba(255,0,0,0.28)",
  card: "#120000", muted: "#F00000", amber: "#FF0000", amberInk: "#140000", teal: "#E00000", rose: "#FF0000",
} as const;

export const NIGHT_CSS = [
  "html.night,html.night body{background:#000!important;color:#FF0000!important}",
  "html.night::after{content:'';position:fixed;inset:0;background:#ff0000;mix-blend-mode:multiply;pointer-events:none;z-index:2147483000}",
  "html.night.canvas-color::after{display:none}",
  "html.night.canvas-color [data-testid=live-preview],html.night.canvas-color [data-testid=live-stage-image],html.night.canvas-color [data-testid=live-image],html.night.canvas-color [data-testid=fullscreen-live],html.night.canvas-color [data-testid=live-open-fullscreen],html.night.canvas-color [data-testid=theater-live],html.night.canvas-color [data-testid=theater-live-image]{filter:none!important}",
  "html.night.canvas-color [data-testid=live-preview],html.night.canvas-color [data-testid=live-image],html.night.canvas-color [data-testid=fullscreen-live] img,html.night.canvas-color [data-testid=theater-live] img,html.night.canvas-color [data-testid=theater-live-image]{filter:none!important}",
  "html.night [data-testid=live-badge]{background:transparent!important;border:1px solid #ff2414!important}",
  "html.night [data-testid=live-badge] *{color:#ff2414!important;background:transparent!important}",
  "html.night [data-testid=live-badge] > :first-child{background:#ff2414!important}",
  "html.night [data-testid=calibration-selected-choice]{border-color:red!important}",
  "html.night [data-testid=calibration-selected-choice]>*{color:red!important}",
  "html.night [data-testid=calibration-save]{background:red!important}",
  "html.night [data-testid=calibration-save]>*{color:black!important}",
].join("");

export function memoryStore(init: Record<string, string> = {}): PrefStore & { data: Record<string, string> } {
  const data = { ...init };
  return {
    data,
    getItem(key) { return Object.prototype.hasOwnProperty.call(data, key) ? data[key] : null; },
    setItem(key, value) { data[key] = String(value); },
  };
}

export function readNightPref(store: PrefStore | null | undefined): boolean {
  try { return store?.getItem(NIGHT_KEY) === "1"; } catch { return false; }
}

export function writeNightPref(store: PrefStore | null | undefined, on: boolean): void {
  try { store?.setItem(NIGHT_KEY, on ? "1" : "0"); } catch { /* private mode */ }
}

/** Canvas stays red-tinted unless the user asked to inspect colour. */
export function readCanvasColorPref(store: PrefStore | null | undefined): boolean {
  try { return store?.getItem(CANVAS_KEY) === "color"; } catch { return false; }
}

export function writeCanvasColorPref(store: PrefStore | null | undefined, inspectColor: boolean): void {
  try { store?.setItem(CANVAS_KEY, inspectColor ? "color" : "red"); } catch { /* private mode */ }
}

export function tokensFor(night: boolean): typeof DAY_TOKENS | typeof NIGHT_TOKENS {
  return night ? NIGHT_TOKENS : DAY_TOKENS;
}

export function isTrueRedChannel(value: string): boolean {
  const hex = value.trim();
  const m6 = /^#([0-9a-fA-F]{6})$/.exec(hex);
  if (m6) {
    const g = parseInt(m6[1].slice(2, 4), 16);
    const b = parseInt(m6[1].slice(4, 6), 16);
    return g === 0 && b === 0;
  }
  const rgba = /^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/.exec(hex);
  if (rgba) return Number(rgba[2]) === 0 && Number(rgba[3]) === 0;
  return false;
}

export function nightTokensAreTrueRed(tokens: Record<string, string> = NIGHT_TOKENS as unknown as Record<string, string>): boolean {
  return Object.values(tokens).every((value) => isTrueRedChannel(value));
}

export function applyNightClass(root: ThemeRoot | null | undefined, night: boolean, inspectColor = false): void {
  if (!root?.classList) return;
  root.classList.toggle(NIGHT_CLASS, !!night);
  root.classList.toggle(CANVAS_COLOR_CLASS, !!night && !!inspectColor);
  if (root.dataset) {
    if (night) root.dataset.theme = "night";
    else if (root.dataset.theme === "night" || !root.dataset.theme) root.dataset.theme = "starboard";
  }
}

export function rnThemeClass(night: boolean): typeof THEME_DAY | typeof THEME_NIGHT {
  return night ? THEME_NIGHT : THEME_DAY;
}

export function rnThemeProps(night: boolean): { testID: string; nativeID: string; accessibilityLabel: string } {
  const id = rnThemeClass(night);
  return { testID: id, nativeID: night ? NIGHT_CLASS : "starboard", accessibilityLabel: night ? "Red-light night mode" : "Starboard theme" };
}

export function canvasIsRedTinted(night: boolean, inspectColor: boolean): boolean {
  return !!night && !inspectColor;
}

export function webStore(): PrefStore | null {
  try {
    const ls = (globalThis as { localStorage?: PrefStore }).localStorage;
    return ls ?? null;
  } catch {
    return null;
  }
}
