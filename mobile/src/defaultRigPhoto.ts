// Layout B default rig picture and drawn badge C fallback.
// The pictures are our own generated stills (no manufacturer photographs).
// EXPO_PUBLIC_DEFAULT_RIG_PHOTO=1 turns them on; the flag is off by default and
// set only on the EAS preview profile until Justin OKs it for a public release.
// A member's own uploaded rig photo always wins. Anyone who does not match
// ASI2600MC (MC / MC Pro / MC Air) + a Newtonian at 550–650 mm keeps badge C.
//
// Focal source (SPEC: "Newtonian at 550–650 mm"): the telescope's native/tube
// focal length, never public_rig's effective focal (raw × reducer). Profile and
// the editor pass telescope: { model, focal_mm }. Header / leaderboard / other
// members only have the model string + effective focal_mm; we parse the model
// (or apply known aliases such as Quattro 150P → 600) and ignore top-level
// focal_mm so a 0.8× reducer cannot flip the picture on some screens and not others.

import type { RigPhoto } from "./avatar";

export type DefaultPhotoSlot = "profile_112" | "card_64" | "switcher_44" | "header_36" | "stack_32";
export type AvatarShape = "circle" | "card";

export type GearFields = {
  camera?: string | { model?: string } | null;
  telescope?: string | { model?: string; focal_mm?: number } | null;
  focal_mm?: number | null;
  photo?: RigPhoto;
} | null | undefined;

export function defaultRigPhotoFlagOn(): boolean {
  return process.env.EXPO_PUBLIC_DEFAULT_RIG_PHOTO === "1";
}

export function gearCamera(g: GearFields): string {
  if (!g?.camera) return "";
  return typeof g.camera === "string" ? g.camera : g.camera.model || "";
}

export function gearTelescope(g: GearFields): string {
  if (!g?.telescope) return "";
  return typeof g.telescope === "string" ? g.telescope : g.telescope.model || "";
}

export function gearFocalMm(g: GearFields): number | null {
  if (!g) return null;
  // Raw tube focal on the telescope object (profile / editor / /api/me/rigs).
  if (g.telescope && typeof g.telescope !== "string") {
    const raw = g.telescope.focal_mm;
    if (typeof raw === "number" && Number.isFinite(raw) && raw > 0) return raw;
  }
  const parsed = parseFocalMm(gearTelescope(g));
  if (parsed != null) return parsed;
  const alias = aliasNativeFocalMm(gearTelescope(g));
  if (alias != null) return alias;
  // Do not fall back to top-level g.focal_mm: on PublicRig that field is
  // effective focal (after reducer), which is the wrong source for this match.
  return null;
}

export function hasUploadedPhoto(photo: RigPhoto): boolean {
  if (!photo) return false;
  return Object.values(photo).some((u) => typeof u === "string" && u.length > 0);
}

/** Normalise a camera string for matching: lowercase, no spaces/dashes, vendor stripped later. */
export function isAsi2600mc(camera: string | undefined | null): boolean {
  const s = (camera || "").toLowerCase().replace(/[\s\-_]/g, "");
  // ASI2600MC, MC Pro, MC Air, MC-P, plus descriptive suffixes (Pro Cooled,
  // Pro Color, Pro Astro Camera) and trailing junk such as "(USB3)", ", USB 3",
  // "USB3.0", or "/ ASI174MM". Spaces are stripped, so "Pro USB3" becomes
  // "prousb3" — allow any remainder except Duo. MM does not match.
  const m = s.match(/(?:^|[^a-z0-9])(?:zwo)?(?:asi)?2600mc(?:pro|air|p|cooled|color|colour|astro|camera)*/);
  if (!m || m.index === undefined) return false;
  const after = s.slice(m.index + m[0].length);
  return !/^duo/.test(after);
}

const NEWT_RE = /newt|newtonian|quattro|150pds|\b150p\b|6f4n|carbonstar|\b6["″']\s*f\/?4|imaging\s*newt/;

export function parseFocalMm(text: string): number | null {
  const m = (text || "").match(/(\d{2,5})\s*(?:mm\b|\/)/i);
  if (m) {
    const n = Number(m[1]);
    return Number.isFinite(n) ? n : null;
  }
  return null;
}

/** Native tube focal for well-known 150/600 f/4 imaging Newts when the model has no number. */
export function aliasNativeFocalMm(telescope: string): number | null {
  if (/quattro\s*150|150pds|\b150p\b|6f4n|carbonstar\s*150/i.test(telescope || "")) return 600;
  return null;
}

export function isNewtonian550to650(telescope: string | undefined | null, focalMm?: number | null): boolean {
  const t = telescope || "";
  let focal = focalMm ?? parseFocalMm(t);
  // Known 150/600 f/4 imaging Newts when the model is given without a number.
  if (focal == null && /quattro\s*150|150pds|\b150p\b|6f4n|carbonstar\s*150/i.test(t)) focal = 600;
  if (!Number.isFinite(focal as number) || (focal as number) < 550 || (focal as number) > 650) return false;
  return NEWT_RE.test(t.toLowerCase());
}

export function matchesJustinsDefaultGear(g: GearFields): boolean {
  return isAsi2600mc(gearCamera(g)) && isNewtonian550to650(gearTelescope(g), gearFocalMm(g));
}

/** Photos only when the preview flag is on, there is no upload, and the gear matches. */
export function usesDefaultRigPhoto(g: GearFields, opts?: { enabled?: boolean; photo?: RigPhoto }): boolean {
  const on = opts?.enabled ?? defaultRigPhotoFlagOn();
  if (!on) return false;
  const photo = opts?.photo ?? g?.photo;
  if (hasUploadedPhoto(photo)) return false;
  return matchesJustinsDefaultGear(g);
}

/** Pick the pre-masked asset slot. There is no 64 pt circle — chips clip, use the rounded-14 card. */
export function defaultPhotoSlot(size: number, shape?: AvatarShape): DefaultPhotoSlot | null {
  if (size <= 22) return null;
  if (shape === "card") return "card_64";
  if (size >= 80) return "profile_112";
  if (size >= 54 && size <= 70) return "card_64";
  if (size >= 40 && size <= 52) return "switcher_44";
  if (size >= 35 && size <= 38) return "header_36";
  if (size >= 30 && size <= 34) return "stack_32";
  if (size > 70) return "profile_112";
  if (size > 22) return "switcher_44";
  return null;
}

export function slotRadius(slot: DefaultPhotoSlot | null, size: number): number {
  return slot === "card_64" ? 14 : size / 2;
}

// --- Drawn badge C short codes (default_gear NOTES). Used when the photo default does not apply. ---

const VENDOR_RE = /^(zwo|player\s*one|qhy|canon|sony|nikon|atik|svbony|altair|moravian)\s+/i;
const SUFFIX_RE = /\s*[,\-]?\s*(pro|plus|cooled|air)\b/ig;

export function cameraShort(model: string): string {
  let s = (model || "").trim().replace(VENDOR_RE, "");
  s = s.replace(SUFFIX_RE, "").replace(/-p\b/i, "").replace(/\s+/g, " ").trim();
  if (!s) return "";
  if (/^asi\s*/i.test(s)) {
    const rest = s.replace(/^asi\s*/i, "").replace(/\s+/g, "");
    return rest.length <= 8 ? rest.toUpperCase() : rest.slice(0, 7).toUpperCase();
  }
  if (s.length <= 7) return s;
  const colour = (s.match(/[-]?(mc|mm|c|m)$/i) || [""])[0].toUpperCase();
  const core = s.replace(/[-]?(mc|mm|c|m)$/i, "").replace(/[^A-Za-z0-9]/g, "");
  return (core.slice(0, 4) + colour).toUpperCase();
}

export function scopeTypeLetter(telescope: string): string | null {
  const t = (telescope || "").toLowerCase();
  if (/rasa/.test(t)) return "RA";
  if (/newt|newtonian|quattro|150p|6f4n|carbonstar/.test(t)) return "N";
  if (/\bsct\b|schmidt|edge[\s-]?hd|\bc[89]\b|\bc1[14]\b/.test(t)) return "S";
  if (/\bmak|maksutov/.test(t)) return "M";
  if (/\blens\b|rokinon|samyang|\bef[\s-]?\d|\br[f6][\s-]/.test(t)) return "L";
  if (/ref|frac|redcat|petzval|apo|triplet|doublet/.test(t)) return "R";
  return null;
}

export function scopeShort(telescope: string, focalMm?: number | null): string {
  const t = telescope || "";
  const focal = focalMm ?? parseFocalMm(t);
  const letter = scopeTypeLetter(t);
  if (/^\s*c8\b/i.test(t) || (focal != null && focal >= 1900 && focal <= 2200 && letter === "S")) return "C8";
  if (/^\s*c11\b/i.test(t) || (focal != null && focal >= 2600 && focal <= 3000 && letter === "S")) return "C11";
  if (/rasa\s*8/i.test(t)) return "RASA 8";
  if (focal != null && letter) return `${Math.round(focal)} ${letter}`;
  if (letter) return letter;
  if (focal != null) return `${Math.round(focal)}`;
  return "";
}

export type BadgeCLines = { cam: string; scope: string };

export function badgeCLines(g: GearFields): BadgeCLines {
  return { cam: cameraShort(gearCamera(g)), scope: scopeShort(gearTelescope(g), gearFocalMm(g)) };
}

/** Which short-code lines Badge C actually draws at this size.
 *  32 pt party-card stack (and smaller): glyph only — two lines of text do not fit (CDS nit 1).
 *  36+ keeps the short codes. Size <= 22 uses the initial, not these lines. */
export function badgeCVisibleLines(size: number, lines: BadgeCLines): string[] {
  if (size <= 32) return [];
  return [lines.cam, lines.scope].filter(Boolean);
}

export function badgeCShowsText(size: number): boolean {
  return size > 32;
}

/** Copy under the rig editor / empty-state preview when no upload is present. */
export function noPhotoAvatarHint(g: GearFields, opts?: { enabled?: boolean }): string {
  if (usesDefaultRigPhoto(g, { enabled: opts?.enabled ?? defaultRigPhotoFlagOn() })) {
    return "No photo? We'll use a default picture like the one above.";
  }
  return "No photo? We'll use a badge like the one above.";
}
