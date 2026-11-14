// Per-filter master tabs and Ha blending (pure TS, no React Native imports, unit-tested).
// Mirrors backend/app/engine/channels.py: OSC subs -> "color"; mono subs by FITS FILTER.

export type Channel = "color" | "L" | "R" | "G" | "B" | "Ha" | "OIII" | "SII";
export type TabKey = Channel | "blend";

export const CHANNELS: Channel[] = ["color", "L", "R", "G", "B", "Ha", "OIII", "SII"];

export const TAB_LABELS: Record<TabKey, string> = {
  color: "Color", L: "L", R: "R", G: "G", B: "B", Ha: "Ha", OIII: "OIII", SII: "SII", blend: "Blend",
};

/** Accent dot per tab (only drawn next to the label; images stay true to the data). */
export const TAB_ACCENT: Record<TabKey, string> = {
  color: "#E8A05A", L: "#E8EEF4", R: "#F2555A", G: "#62C46B", B: "#6C7CFF",
  Ha: "#D21F6E", OIII: "#1FC8F0", SII: "#F0B85A", blend: "#E8A05A",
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
  if (key === "blend") return "Blending needs an Ha master. No Ha subs yet.";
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
  const ha = tabs.find((t) => t.key === "Ha")!;
  const hasBase = tabs.some((t) => (t.key === "color" || t.key === "R" || t.key === "L") && !t.empty);
  const blendEmpty = ha.empty || !hasBase;
  tabs.push({
    key: "blend", label: TAB_LABELS.blend, accent: TAB_ACCENT.blend, subs: ha.subs, exposureSec: ha.exposureSec,
    rigs: ha.rigs, empty: blendEmpty,
    summary: blendEmpty ? "Needs Ha + a color, R or L master" : `Ha ${ha.summary}`,
    emptyText: ha.empty ? emptyText("blend") : "Blending needs a Color, R or L master to add Ha to.",
  });
  return tabs;
}

/** Tab to open first: the primary master (color when there is OSC data), else the first with data. */
export function defaultTab(tabs: MasterTab[], primary?: string | null): TabKey {
  const p = tabs.find((t) => t.key === primary && !t.empty);
  if (p) return p.key;
  return (tabs.find((t) => !t.empty && t.key !== "blend") ?? tabs[0]).key;
}

// ------------------------------------------------------------------ blend
export type BlendTarget = "R" | "L";
export const BLEND_MODES: Record<BlendTarget, { key: string; label: string; hint: string }[]> = {
  R: [
    { key: "screen", label: "Screen", hint: "Soft lift, never clips" },
    { key: "max", label: "Max", hint: "Brighter of R and Ha" },
    { key: "add", label: "Add", hint: "R + strength × Ha signal" },
  ],
  L: [
    { key: "lighten", label: "Lighten", hint: "Brighter of L and Ha" },
    { key: "add", label: "Weighted", hint: "Weighted add: L + strength × Ha signal" },
    { key: "screen", label: "Screen", hint: "Soft lift, never clips" },
  ],
};

/** Primary action label on the Blend tab. */
export function blendSaveLabel(target: BlendTarget): string {
  return target === "R" ? "Save as HaRGB" : "Save as Ha-L RGB";
}

/** File name for a downloaded master or blend, e.g. "M42_Ha_master.fits", "M42_HaRGB.fits". */
export function masterFileName(name: string, key: TabKey, target: BlendTarget = "R"): string {
  const safe = (name || "master").replace(/[^A-Za-z0-9._-]+/g, "_").replace(/^_+|_+$/g, "") || "master";
  if (key === "blend") return `${safe}_${target === "R" ? "HaRGB" : "Ha-L_RGB"}.fits`;
  return `${safe}_${key === "color" ? "Color" : key}_master.fits`;
}

export type BlendSettings = { target: BlendTarget; strength: number; mode: string };

export function defaultBlend(target: BlendTarget = "R"): BlendSettings {
  return { target, strength: 50, mode: BLEND_MODES[target][0].key };
}

/** Clamp a 0-100 % strength to whole steps; the API takes 0..1. */
export function clampStrength(pct: number, step = 5): number {
  if (!Number.isFinite(pct)) return 0;
  return Math.min(100, Math.max(0, Math.round(pct / step) * step));
}

export function blendBody(s: BlendSettings): { target: BlendTarget; strength: number; mode: string } {
  const modes = BLEND_MODES[s.target].map((m) => m.key);
  return { target: s.target, strength: clampStrength(s.strength) / 100, mode: modes.includes(s.mode) ? s.mode : modes[0] };
}

/**
 * Per-pixel blend on 0..1 values, same math as the engine (used for the phone's
 * instant preview before the server render comes back). `ha` is already sky-matched.
 */
export function blendValue(base: number, ha: number, strength01: number, mode: string): number {
  let blended: number;
  if (mode === "add") return base + strength01 * Math.max(0, ha);
  if (mode === "max" || mode === "lighten") blended = Math.max(base, ha);
  else if (mode === "screen") {
    const b = Math.min(1, Math.max(0, base));
    const h = Math.min(1, Math.max(0, ha));
    blended = 1 - (1 - b) * (1 - h);
  } else throw new Error(`unknown blend mode ${mode}`);
  return (1 - strength01) * base + strength01 * blended;
}
