// Per-filter master tabs, RGB combine, narrowband blending and Auto (pure TS, no React Native imports, unit-tested).
// Mirrors backend/app/engine/channels.py: OSC subs -> "color"; mono subs by FITS FILTER.

export type Channel = "color" | "L" | "R" | "G" | "B" | "Ha" | "OIII" | "SII";
export type TabKey = Channel | "rgb" | "blend";

export const CHANNELS: Channel[] = ["color", "L", "R", "G", "B", "Ha", "OIII", "SII"];

export const TAB_LABELS: Record<TabKey, string> = {
  color: "Color", L: "L", R: "R", G: "G", B: "B", Ha: "Ha", OIII: "OIII", SII: "SII", rgb: "RGB", blend: "Blend",
};

/** Accent dot per tab (only drawn next to the label; images stay true to the data). */
export const TAB_ACCENT: Record<TabKey, string> = {
  color: "#E8A05A", L: "#E8EEF4", R: "#F2555A", G: "#62C46B", B: "#6C7CFF",
  Ha: "#D21F6E", OIII: "#1FC8F0", SII: "#F0B85A", rgb: "#E8EEF4", blend: "#E8A05A",
};

const ALIASES: Record<Channel, string[]> = {
  color: [],
  L: ["l", "lum", "luminance", "clear", "c", "uvir", "uvircut", "uvir cut", "lpro", "irc", "ir cut", "ircut", "none", "nofilter", "no filter"],
  R: ["r", "red"],
  G: ["g", "green"],
  B: ["b", "blue"],
  Ha: ["ha", "h", "halpha", "h alpha", "hydrogen alpha", "h a"],
  OIII: ["oiii", "o3", "o iii", "o", "oxygen", "oxygen iii"],
  SII: ["sii", "s2", "s ii", "s", "sulfur", "sulphur", "sulfur ii", "sulphur ii"],
};
const LOOKUP = new Map<string, Channel>();
for (const ch of CHANNELS) for (const a of ALIASES[ch]) LOOKUP.set(a, ch);

/** FILTER card value -> mono channel, or null when blank/unknown. */
export function normalizeFilter(name: string | null | undefined): Channel | null {
  if (name == null) return null;
  let s = String(name).trim().toLowerCase();
  if (!s) return null;
  s = s.replace(/[_\-/]+/g, " ");
  s = s.replace(/\(?\s*\d+(\.\d+)?\s*(nm|mm|")\s*\)?/g, " ");
  s = s.replace(/\s+/g, " ").replace(/^[ .()]+|[ .()]+$/g, "");
  const direct = LOOKUP.get(s) ?? LOOKUP.get(s.replace(/ /g, ""));
  if (direct) return direct;
  const first = s.split(" ")[0];
  if (first && !["c", "o", "s", "h"].includes(first) && LOOKUP.has(first)) return LOOKUP.get(first)!;
  return null;
}

/** Channel a sub goes to. OSC (BAYERPAT present) is always color, whatever FILTER says. */
export function classifySub(meta: { filter?: string; bayer?: string }): Channel | "other" {
  if (meta.bayer) return "color";
  if (!meta.filter || !meta.filter.trim()) return "L";
  return normalizeFilter(meta.filter) ?? "other";
}

export type MasterRow = {
  channel: string;
  subs: number;
  exposure_s: number;
  members?: string[];
  contributor_count?: number;
  has_master?: boolean;
  primary?: boolean;
  empty?: boolean;
};

export type MasterTab = {
  key: TabKey;
  label: string;
  accent: string;
  subs: number;
  exposureSec: number;
  rigs: number;
  empty: boolean;
  summary: string; // "12 subs · 1h 00m"
  emptyText: string;
};

/** "45m", "1h 05m", "0m" */
export function formatIntegration(seconds: number): string {
  const total = Math.max(0, Math.round((seconds || 0) / 60));
  const h = Math.floor(total / 60);
  const m = total % 60;
  return h ? `${h}h ${String(m).padStart(2, "0")}m` : `${m}m`;
}

export function emptyText(key: TabKey): string {
  if (key === "color") return "No subs yet for Color. One-shot-color (OSC) subs land here.";
  if (key === "blend") return "Blending needs a narrowband master (Ha, OIII or SII). No narrowband subs yet.";
  if (key === "rgb") return "RGB combine needs mono R, G and B masters.";
  return `No subs yet for the ${TAB_LABELS[key]} filter.`;
}

/** Server rows (engine /masters or target.masters) -> the 8 channel tabs + Blend, always in order. */
export function buildTabs(rows: MasterRow[] | null | undefined): MasterTab[] {
  const byChannel = new Map((rows ?? []).map((r) => [r.channel, r]));
  const tabs: MasterTab[] = CHANNELS.map((ch) => {
    const r = byChannel.get(ch);
    const subs = r?.subs ?? 0;
    const exposureSec = r?.exposure_s ?? 0;
    const rigs = r?.members?.length ?? r?.contributor_count ?? 0;
    const empty = subs === 0;
    return {
      key: ch, label: TAB_LABELS[ch], accent: TAB_ACCENT[ch], subs, exposureSec, rigs, empty,
      summary: empty ? "No subs yet" : `${subs} ${subs === 1 ? "sub" : "subs"} · ${formatIntegration(exposureSec)}`,
      emptyText: emptyText(ch),
    };
  });
  const has = (k: TabKey) => !!tabs.find((t) => t.key === k && !t.empty);
  const rgbMissing = missingRgb(tabs);
  const rgbSubs = ["R", "G", "B"].reduce((n, k) => n + (tabs.find((t) => t.key === k)?.subs ?? 0), 0);
  const rgbExp = ["R", "G", "B"].reduce((n, k) => n + (tabs.find((t) => t.key === k)?.exposureSec ?? 0), 0);
  tabs.push({
    key: "rgb", label: TAB_LABELS.rgb, accent: TAB_ACCENT.rgb, subs: rgbSubs, exposureSec: rgbExp,
    rigs: 0, empty: rgbMissing.length > 0,
    summary: rgbMissing.length ? `Missing ${rgbMissing.join(", ")}` : `${rgbSubs} subs · ${formatIntegration(rgbExp)}`,
    emptyText: rgbMissing.length ? combineDisabledText(rgbMissing) : emptyText("rgb"),
  });
  const nb = (NB_SOURCES as TabKey[]).filter(has);
  const hasBase = (["color", "R", "G", "B", "L"] as TabKey[]).some(has);
  const nbTabs = tabs.filter((t) => nb.includes(t.key));
  const blendEmpty = nb.length === 0 || !hasBase;
  const nbSubs = nbTabs.reduce((n, t) => n + t.subs, 0);
  const nbExp = nbTabs.reduce((n, t) => n + t.exposureSec, 0);
  tabs.push({
    key: "blend", label: TAB_LABELS.blend, accent: TAB_ACCENT.blend, subs: nbSubs, exposureSec: nbExp,
    rigs: 0, empty: blendEmpty,
    summary: blendEmpty ? "Needs Ha, OIII or SII + a color, RGB or L master" : `${nb.join(" + ")} · ${formatIntegration(nbExp)}`,
    emptyText: nb.length === 0 ? emptyText("blend") : "Blending needs a Color, R, G, B or L master to add narrowband to.",
  });
  return tabs;
}

/** Tab to open first: the primary master (color when there is OSC data), else the first with data. */
export function defaultTab(tabs: MasterTab[], primary?: string | null): TabKey {
  const p = tabs.find((t) => t.key === primary && !t.empty);
  if (p) return p.key;
  return (tabs.find((t) => !t.empty && t.key !== "blend" && t.key !== "rgb") ?? tabs[0]).key;
}

// ------------------------------------------------------------------ RGB combine
/** Mono R, G, B channels without a master, in order. */
export function missingRgb(tabs: MasterTab[]): ("R" | "G" | "B")[] {
  return (["R", "G", "B"] as const).filter((k) => !tabs.find((t) => t.key === k && !t.empty));
}

/** "Needs a B master. No B subs yet." / "Needs G and B masters. ..." */
export function combineDisabledText(missing: string[]): string {
  if (!missing.length) return "";
  const names = missing.length === 1 ? missing[0] : `${missing.slice(0, -1).join(", ")} and ${missing[missing.length - 1]}`;
  const one = missing.length === 1;
  return `RGB combine needs ${one ? "a " : ""}${names} master${one ? "" : "s"}. No ${names} subs yet.`;
}

export const COMBINE_MODES = [
  { key: "average", label: "Weighted", hint: "Weighted average of color and RGB" },
  { key: "lighten", label: "Lighten", hint: "Keeps the brighter of color and RGB" },
] as const;

export type CombineSettings = { weights: [number, number, number]; strength: number; mode: string };

export function defaultCombine(): CombineSettings {
  return { weights: [1, 1, 1], strength: 50, mode: "average" };
}

export function combineBody(s: CombineSettings): { weights: number[]; strength: number; mode: string } {
  const w = s.weights.map((x) => Math.min(4, Math.max(0, Math.round((Number.isFinite(x) ? x : 1) * 100) / 100)));
  const mode = COMBINE_MODES.some((m) => m.key === s.mode) ? s.mode : "average";
  return { weights: w, strength: clampStrength(s.strength) / 100, mode };
}

// ------------------------------------------------------------------ blend
export type NbSource = "Ha" | "OIII" | "SII";
export type BlendTarget = "R" | "G" | "B" | "L";
export const NB_SOURCES: NbSource[] = ["Ha", "OIII", "SII"];
export const BLEND_TARGETS: BlendTarget[] = ["R", "G", "B", "L"];
export const TARGET_LABEL: Record<BlendTarget, string> = { R: "R", G: "G", B: "B", L: "Lum" };
/** Matching channel for each line: Ha / SII are red, OIII is teal (G; B is the other choice). */
export const NATURAL_TARGET: Record<NbSource, BlendTarget> = { Ha: "R", SII: "R", OIII: "G" };

const CHANNEL_MODES = [
  { key: "screen", label: "Screen", hint: "Soft lift, never clips" },
  { key: "max", label: "Max", hint: "Brighter of the channel and the line" },
  { key: "add", label: "Add", hint: "Channel + strength × line signal" },
];
export const BLEND_MODES: Record<BlendTarget, { key: string; label: string; hint: string }[]> = {
  R: CHANNEL_MODES, G: CHANNEL_MODES, B: CHANNEL_MODES,
  L: [
    { key: "lighten", label: "Lighten", hint: "Brighter of L and the line" },
    { key: "add", label: "Weighted", hint: "Weighted add: L + strength × line signal" },
    { key: "screen", label: "Screen", hint: "Soft lift, never clips" },
  ],
};

/** Astro product name, same as the engine: HaRGB, HaLRGB, OIIILRGB, RGB+OIII→G. */
export function productName(source: NbSource, target: BlendTarget): string {
  if (target === "L") return `${source}LRGB`;
  if (source === "Ha" && target === "R") return "HaRGB";
  return `RGB+${source}→${target}`;
}

/** Primary action label on the Blend tab. */
export function blendSaveLabel(target: BlendTarget, source: NbSource = "Ha"): string {
  return `Save as ${productName(source, target)}`;
}

/** File name for a downloaded master or product: "M42_Ha_master.fits", "M42_HaLRGB.fits", "M42_RGB+OIII-to-G.fits". */
export function masterFileName(name: string, key: TabKey | "auto", target: BlendTarget = "R", source: NbSource = "Ha",
                               recipe?: string): string {
  const safe = (name || "master").replace(/[^A-Za-z0-9._-]+/g, "_").replace(/^_+|_+$/g, "") || "master";
  if (key === "blend") return `${safe}_${productName(source, target).replace("→", "-to-")}.fits`;
  if (key === "rgb") return `${safe}_OSC+RGB.fits`;
  if (key === "auto") return `${safe}_${(recipe || "Auto").replace(/[^A-Za-z0-9+._-]+/g, "_")}.fits`;
  return `${safe}_${key === "color" ? "Color" : key}_master.fits`;
}

export type BlendSettings = { source: NbSource; target: BlendTarget; strength: number; mode: string };

export function defaultBlend(target: BlendTarget = "R", source: NbSource = "Ha"): BlendSettings {
  return { source, target, strength: 50, mode: BLEND_MODES[target][0].key };
}

/** Which sources can be picked: disabled (with a reason) when that filter has no master. */
export function blendSources(tabs: MasterTab[]): { key: NbSource; enabled: boolean; reason?: string }[] {
  return NB_SOURCES.map((k) => {
    const t = tabs.find((x) => x.key === k);
    return t && !t.empty ? { key: k, enabled: true } : { key: k, enabled: false, reason: `No ${k} subs yet` };
  });
}

/** Clamp a 0-100 % strength to whole steps; the API takes 0..1. */
export function clampStrength(pct: number, step = 5): number {
  if (!Number.isFinite(pct)) return 0;
  return Math.min(100, Math.max(0, Math.round(pct / step) * step));
}

export function blendBody(s: BlendSettings): { source: NbSource; target: BlendTarget; strength: number; mode: string } {
  const modes = BLEND_MODES[s.target].map((m) => m.key);
  return { source: s.source, target: s.target, strength: clampStrength(s.strength) / 100,
           mode: modes.includes(s.mode) ? s.mode : modes[0] };
}

/**
 * Per-pixel blend on 0..1 values, same math as the engine (used for the phone's
 * instant preview before the server render comes back). `nb` is already sky-matched.
 */
export function blendValue(base: number, nb: number, strength01: number, mode: string): number {
  let blended: number;
  if (mode === "add") return base + strength01 * Math.max(0, nb);
  if (mode === "max" || mode === "lighten") blended = Math.max(base, nb);
  else if (mode === "screen") {
    const b = Math.min(1, Math.max(0, base));
    const h = Math.min(1, Math.max(0, nb));
    blended = 1 - (1 - b) * (1 - h);
  } else throw new Error(`unknown blend mode ${mode}`);
  return (1 - strength01) * base + strength01 * blended;
}

// ------------------------------------------------------------------ Auto
export type AutoResult = {
  recipe: string; label: string; reason: string; summary: string; score: number; target: string; compared: number;
  references: { title: string; url: string; palette: string | null; source: string }[];
  candidates: { recipe: string; label: string; params: Record<string, unknown>; score: number | null }[];
  params: Record<string, unknown>; provider: string; notice: string;
};

/** "Compared to 3 AstroBin images of M42" (or the mock wording when no AstroBin key is set). */
export function autoComparedText(r: Pick<AutoResult, "compared" | "target" | "provider">): string {
  if (!r.compared) return `No reference images of ${r.target} found`;
  const n = `${r.compared} ${r.compared === 1 ? "image" : "images"}`;
  return r.provider === "astrobin" ? `Compared to ${n} of ${r.target} on AstroBin`
    : `Compared to ${n} of ${r.target} (sample reference stats; add an AstroBin API key for real ones)`;
}

/** Manual Blend settings that reproduce an Auto pick, for "Tweak". Null when the recipe is a palette (HOO/SHO). */
export function tweakFromAuto(r: Pick<AutoResult, "recipe" | "params">): BlendSettings | null {
  const scale = Number((r.params as { scale?: number }).scale ?? 0.5);
  const pct = clampStrength(Math.min(1, scale / 1.4) * 100);
  if (r.recipe === "HaRGB") return { source: "Ha", target: "R", strength: pct, mode: "screen" };
  if (r.recipe === "HaLRGB") return { source: "Ha", target: "L", strength: pct, mode: "lighten" };
  const m = /^RGB\+(Ha|OIII|SII)/.exec(r.recipe);
  if (m) { const src = m[1] as NbSource; return { source: src, target: NATURAL_TARGET[src], strength: pct, mode: "screen" }; }
  return null;
}
