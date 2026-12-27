// Light / Dark / System appearance. Default is System (tracks OS). Red Night Mode
// always wins. Live astrophotography canvases stay true-black even in Light Mode.

import { memoryStore, type PrefStore, webStore } from "./nightTheme";

export const APPEARANCE_KEY = "sp-appearance";
export const LIVE_CANVAS = "#000000";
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

/** True-black fullscreen viewers only. Live Party chrome follows Light / Dark. */
export function isLiveCanvasPath(path: string | null | undefined): boolean {
  const p = path || "";
  if (p === "/master" || p.startsWith("/master?")) return false;
  if (p === "/party/compare" || p.startsWith("/party/compare")) return false;
  if (p.includes("theater") || p.includes("fullscreen")) return true;
  return false;
}

export type ChromeColors = {
  background: string;
  ink: string;
  muted: string;
  line: string;
  tabBar: string;
  tabActive: string;
  tabInactive: string;
  tabActiveFill: string;
  tabActiveInk: string;
  statusBar: string;
};

/** Header, tab bar, and StatusBar colors derived from the resolved appearance. */
export function chromeColors(resolved: ResolvedAppearance): ChromeColors {
  if (resolved === "night") {
    return {
      background: "#000000",
      ink: "#FF0000",
      muted: "#C40000",
      line: "#5A0000",
      tabBar: "#000000",
      tabActive: "#FF0000",
      tabInactive: "#FF4D4D",
      tabActiveFill: "rgba(255,0,0,.18)",
      tabActiveInk: "#FF0000",
      statusBar: "#000000",
    };
  }
  if (resolved === "light") {
    return {
      background: "#FFFFFF",
      ink: "#1D1D1F",
      muted: "#3A3A3C",
      line: "rgba(0,0,0,.12)",
      tabBar: "#F2F2F7",
      tabActive: "#A8540C",
      tabInactive: "#1D1D1F",
      tabActiveFill: "rgba(168,84,12,.14)",
      tabActiveInk: "#1D1D1F",
      statusBar: "#FFFFFF",
    };
  }
  return {
    background: "#101216",
    ink: "#F5F5F7",
    muted: "#A1A1A6",
    line: "rgba(255,255,255,0.12)",
    tabBar: "#181A1F",
    tabActive: "#F2A65E",
    tabInactive: "#D2D2D7",
    tabActiveFill: "rgba(242,166,94,.16)",
    tabActiveInk: "#F5F5F7",
    statusBar: "#101216",
  };
}

export function statusBarBackground(resolved: ResolvedAppearance, liveCanvas: boolean): string {
  if (liveCanvas || resolved === "night") return "#000000";
  return chromeColors(resolved).statusBar;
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
