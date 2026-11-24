// Master downloads: which file a screen downloads, in which format, from which route, and how it is named.
// Routes (any member of the Star Party; others get 403):
//   GET /api/parties/{id}/masters/downloads                 what can be downloaded (+ why not)
//   GET /api/parties/{id}/masters/{item}/download?format=   fits (default) | tiff | png | jpeg
//   GET /api/parties/{id}/masters/download-all?format=      zip
// Items: color, L, R, G, B, Ha, OIII, SII, RGB, SHO (composites), blend-<src>_<tgt>, combine-color|rgb,
// palette-HOO|Foraxx|SHO, auto.
import type { BlendTarget, NbSource, PaletteName, TabKey } from "./masters";

export type DownloadFormat = "fits" | "tiff" | "png" | "jpeg";
export const DOWNLOAD_FORMATS: { key: DownloadFormat; label: string; detail: string; ext: string; mime: string }[] = [
  { key: "fits", label: "FITS · 32-bit float", detail: "Linear, unstretched. For PixInsight, Siril, APP.", ext: "fits", mime: "application/fits" },
  { key: "tiff", label: "TIFF · 16-bit", detail: "Linear, scaled once so nothing clips. For Photoshop, Affinity.", ext: "tif", mime: "image/tiff" },
  { key: "png", label: "PNG preview", detail: "Stretched for viewing and sharing. Not for processing.", ext: "png", mime: "image/png" },
  { key: "jpeg", label: "JPEG preview", detail: "Stretched, small. Not for processing.", ext: "jpg", mime: "image/jpeg" },
];

export type DownloadItem = { id: string; label: string; kind: "master" | "composite" | "product"; available: boolean; reason: string | null; linear: boolean; parts?: string[] };

/** The download item behind what a tab shows. */
export function downloadItemFor(key: TabKey | "auto" | "palette" | "sho", o: { hasColor?: boolean; blendSource?: NbSource; blendTarget?: BlendTarget; palette?: PaletteName } = {}): string {
  if (key === "rgb") return "RGB";
  if (key === "sho") return "SHO";
  if (key === "blend") return `blend-${o.blendSource ?? "Ha"}_${o.blendTarget ?? "R"}`;
  if (key === "palette") return `palette-${o.palette ?? "HOO"}`;
  if (key === "auto") return "auto";
  return key;
}

export function normalizeFormat(f?: string | null): DownloadFormat {
  const k = String(f ?? "fits").toLowerCase();
  return k === "tif" ? "tiff" : k === "jpg" ? "jpeg" : k === "fit" ? "fits" : (["fits", "tiff", "png", "jpeg"].includes(k) ? (k as DownloadFormat) : "fits");
}

export function downloadUrl(server: string, partyId: string | number, item: string, format: DownloadFormat = "fits"): string {
  return `${server}/api/parties/${encodeURIComponent(String(partyId))}/masters/${encodeURIComponent(item)}/download?format=${format}`;
}

export function downloadAllUrl(server: string, partyId: string | number, format: DownloadFormat = "fits"): string {
  return `${server}/api/parties/${encodeURIComponent(String(partyId))}/masters/download-all?format=${format}`;
}

const safe = (s: string) => (s || "master").replace(/[^A-Za-z0-9+._-]+/g, "_").replace(/^_+|_+$/g, "") || "master";

/** File-name label for an item, as the server names it: color → Color, blend-Ha_R → Ha-to-R, ... */
export function itemLabel(item: string): string {
  if (item === "color") return "Color";
  const b = item.match(/^blend-(Ha|OIII|SII)_(R|G|B|L)$/);
  if (b) return `${b[1]}-to-${b[2]}`;
  if (item === "combine-color") return "Color+RGB";
  if (item === "combine-rgb") return "RGB";
  if (item.startsWith("palette-")) return item.slice(8);
  if (item === "auto") return "Auto";
  return item;
}

export function downloadFileName(target: string, item: string, format: DownloadFormat = "fits"): string {
  const ext = DOWNLOAD_FORMATS.find((f) => f.key === format)!.ext;
  return `${safe(target)}_${safe(itemLabel(item))}_master.${ext}`;
}

export function downloadAllName(target: string, format: DownloadFormat = "fits"): string {
  return `${safe(target)}_masters_${format}.zip`;
}

/** Button text: "Download Ha", "Download SHO", greyed reason for a missing channel. */
export function downloadButton(item: DownloadItem | undefined, fallbackLabel: string): { text: string; enabled: boolean; reason: string | null } {
  if (!item) return { text: `Download ${fallbackLabel}`, enabled: false, reason: "Not ready yet" };
  const label = item.kind === "composite" ? item.id : item.label.replace(" (OSC)", "");
  return { text: `Download ${label}`, enabled: item.available, reason: item.available ? null : item.reason };
}

/** Send-to-ASIAIR "filter" part of target_filter_masters_date.fits. */
export function asiairFilterName(item: string): string {
  return itemLabel(item).replace(/\+/g, "_");
}

/** What "Download all" puts in the zip, counted by kind so the sheet matches the README:
 *  "7 masters + RGB composite + 4 saved products · 12 files + README". */
export function zipContents(items: DownloadItem[]): { files: number; text: string } {
  const ready = items.filter((i) => i.available);
  const n = (k: DownloadItem["kind"]) => ready.filter((i) => i.kind === k);
  const masters = n("master").length, comps = n("composite"), prods = n("product").length;
  const parts = [`${masters} master${masters === 1 ? "" : "s"}`];
  if (comps.length) parts.push(comps.length === 1 ? `${comps[0].id} composite` : `${comps.length} composites`);
  if (prods) parts.push(`${prods} saved product${prods === 1 ? "" : "s"}`);
  return { files: ready.length, text: `${parts.join(" + ")} · ${ready.length} file${ready.length === 1 ? "" : "s"} + README` };
}

/** GET /api/stacks/{id} → raw (plan step 12): raw light subs are kept until 1 day after the party ends. */
export type RawSummary = {
  state: "kept" | "partial" | "deleted" | "none"; accepted: number; kept: number; skipped_disk_low: number;
  purge_at: string | null; purged_at: string | null; disk_low: boolean; keep_after_end_hours?: number;
  /** a stack without a party: kept until 1 day after its last upload */
  solo?: boolean; frames_cleared?: boolean; can_recalibrate?: boolean;
};

const shortDate = (iso: string) => {
  const d = new Date(iso);
  return isNaN(d.getTime()) ? iso : d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
};

/** The Download sheet's raw-subs line (null when there is nothing to say). Masters are never deleted. */
export function rawLine(r: RawSummary | null | undefined): { text: string; tone: "muted" | "warn" } | null {
  if (!r) return null;
  const ended = r.solo ? "the session ended" : "the party ended";
  if (r.state === "deleted") {
    return { text: `Raw subs and calibration frames were deleted${r.purged_at ? ` on ${shortDate(r.purged_at)}` : ""}, 1 day after ${ended}. Masters are kept.`, tone: "muted" };
  }
  const until = r.purge_at ? `until ${shortDate(r.purge_at)}` : r.solo ? "until 1 day after your last upload" : "until 1 day after the party ends";
  if (r.state === "partial") {
    const now = r.disk_low ? " New raw subs aren't being saved right now." : "";
    return {
      text: `Raw subs are partial: ${r.skipped_disk_low} of ${r.accepted} weren't saved because the server disk was nearly full.${now} Masters include every sub.`,
      tone: "warn",
    };
  }
  if (r.state === "kept") return { text: `Raw subs: ${r.kept} kept ${until}, then deleted. Masters are kept.`, tone: "muted" };
  return null;
}
