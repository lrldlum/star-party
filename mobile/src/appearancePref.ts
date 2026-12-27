// Light / Dark / System appearance. Default is System (tracks OS). Red Night Mode
// always wins. Live astrophotography canvases stay #03060a even in Light Mode.

import { memoryStore, type PrefStore, webStore } from "./nightTheme";

export const APPEARANCE_KEY = "sp-appearance";
export const LIVE_CANVAS = "#03060a";
export const ARTWORK_BADGE = "rgba(15,18,24,.68)";

export type AppearancePref = "system" | "light" | "dark";
export type ColorScheme = "light" | "dark";
export type ResolvedAppearance = "light" | "dark" | "night";

export const APPEARANCE_PREFS: readonly AppearancePref[] = ["system", "light", "dark"];

export function parseAppearancePref(raw: string | null | undefined): AppearancePref {
  if (raw === "light" || raw === "dark" || raw === "system") return raw;
  return "system";
}

export function readAppearancePref(store: PrefStore | null | undefined): AppearancePref {
  try { return parseAppearancePref(store?.getItem(APPEARANCE_KEY)); } catch { return "system"; }
}

export function writeAppearancePref(store: PrefStore | null | undefined, pref: AppearancePref): void {
  try { store?.setItem(APPEARANCE_KEY, parseAppearancePref(pref)); } catch { /* private mode */ }
}

export function systemSchemeFromMedia(matchesLight: boolean | null | undefined): ColorScheme {
  return matchesLight ? "light" : "dark";
}

/** Night Mode overrides Light and Dark. System follows the OS scheme. Unknown OS scheme stays dark. */
export function resolveAppearance(
  pref: AppearancePref,
  systemScheme: ColorScheme | null | undefined,
  night: boolean,
): ResolvedAppearance {
  if (night) return "night";
  if (pref === "light") return "light";
  if (pref === "dark") return "dark";
  return systemScheme === "light" ? "light" : "dark";
}

export function appearanceIsLight(resolved: ResolvedAppearance): boolean {
  return resolved === "light";
}

export function liveCanvasColor(_resolved?: ResolvedAppearance): string {
  return LIVE_CANVAS;
}

export function statusBarStyle(resolved: ResolvedAppearance, liveCanvas: boolean): "light" | "dark" {
  if (resolved === "night" || liveCanvas) return "light";
  return resolved === "light" ? "dark" : "light";
}

export function isLiveCanvasPath(path: string | null | undefined): boolean {
  const p = path || "";
  if (/^\/party\/(?!create|host|join|vote|settings|leaderboard|score)[^/]+$/.test(p)) return true;
  if (p === "/master" || p.startsWith("/master?")) return true;
  if (p === "/party/masters" || p.startsWith("/party/masters")) return true;
  if (p === "/party/compare" || p.startsWith("/party/compare")) return true;
  return false;
}

export type AppearanceRoot = {
  classList: { toggle(name: string, force?: boolean): unknown; contains?(name: string): boolean };
  dataset?: { theme?: string; appearance?: string };
  style?: { colorScheme?: string };
};

export function applyAppearanceDom(
  root: AppearanceRoot | null | undefined,
  pref: AppearancePref,
  resolved: ResolvedAppearance,
): void {
  if (!root) return;
  if (root.dataset) {
    root.dataset.appearance = pref;
    if (resolved === "night") root.dataset.theme = "night";
    else root.dataset.theme = resolved;
  }
  root.classList.toggle("light-mode", resolved === "light");
  root.classList.toggle("dark-mode", resolved === "dark");
  if (root.style) root.style.colorScheme = resolved === "light" ? "light" : "dark";
}

export function appearanceBootScript(): string {
  return (
    "(function(){try{" +
    "var n=localStorage.getItem('sp-night');" +
    "var p=localStorage.getItem('sp-appearance')||'system';" +
    "if(p!=='light'&&p!=='dark'&&p!=='system')p='system';" +
    "var sys=window.matchMedia&&window.matchMedia('(prefers-color-scheme: light)').matches?'light':'dark';" +
    "var r=n==='1'?'night':(p==='system'?sys:p);" +
    "var el=document.documentElement;" +
    "el.dataset.appearance=p;el.dataset.theme=r;" +
    "el.classList.toggle('light-mode',r==='light');" +
    "el.classList.toggle('dark-mode',r==='dark');" +
    "el.style.colorScheme=r==='light'?'light':'dark';" +
    "}catch(e){}})();"
  );
}

export { memoryStore, webStore };
export type { PrefStore };
