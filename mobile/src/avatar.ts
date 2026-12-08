// Rig avatars (rig-avatars SPEC 1.1-1.4): pure helpers, testable without react-native.

export type RigPhoto = Record<string, string> | null | undefined; // {"96": url, "192": url, "512": url}
export type PublicRig = {
  name?: string; camera?: string; telescope?: string; mount?: string; filter?: string | null; color?: string;
  aperture_mm?: number | null; focal_mm?: number | null;
  image_scale?: number | null; fov_deg?: number[] | null; photo?: RigPhoto; blurhash?: string | null;
} | null | undefined;
export type AvatarMember = {
  id: number; display_name: string; is_host?: boolean; rig?: PublicRig; shooting?: boolean; last_sub_at?: string | null;
  calibration?: { flat?: boolean; dark?: boolean; bias?: boolean; darkflat?: boolean } | null;
  bortle?: { bortle?: number | null; source?: string | null } | null;
};

/** FNV-1a 32-bit over the UTF-8 bytes (same as the design's gen.py). */
export function fnv1a(s: string): number {
  const bytes = unescape(encodeURIComponent(s));
  let h = 0x811c9dc5;
  for (let i = 0; i < bytes.length; i++) {
    h ^= bytes.charCodeAt(i);
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h >>> 0;
}

/** hsl -> #RRGGBB, truncating like the design's colorsys conversion. */
export function hslHex(h: number, s: number, l: number): string {
  const S = s / 100, L = l / 100;
  const q = L < 0.5 ? L * (1 + S) : L + S - L * S, p = 2 * L - q;
  const ch = (t: number) => {
    t = ((t % 1) + 1) % 1;
    const v = t < 1 / 6 ? p + (q - p) * 6 * t : t < 1 / 2 ? q : t < 2 / 3 ? p + (q - p) * (2 / 3 - t) * 6 : p;
    return Math.floor(v * 255).toString(16).padStart(2, "0").toUpperCase();
  };
  return `#${ch(h / 360 + 1 / 3)}${ch(h / 360)}${ch(h / 360 - 1 / 3)}`;
}

/** Fallback badge colours (SPEC 1.4): hue = FNV-1a(name.lower()) mod 360; bg hsl(h,42%,30%); glyph hsl(h,85%,86%). */
export function badgeColors(displayName: string): { hue: number; bg: string; glyph: string } {
  const hue = fnv1a((displayName || "?").toLowerCase()) % 360;
  return { hue, bg: hslHex(hue, 42, 30), glyph: hslHex(hue, 85, 86) };
}

/** At <= 22 pt the badge shows the first initial; at >= 24 pt the telescope glyph. */
export function badgeShowsInitial(size: number): boolean {
  return size <= 22;
}
export function initialOf(name: string): string {
  const c = (name || "?").trim()[0] ?? "?";
  return c.toUpperCase();
}

/** Smallest photo that is at least 2x the drawn size (retina), else the largest. */
export function photoFor(photo: RigPhoto, size: number, server = ""): string | null {
  if (!photo) return null;
  const sizes = Object.keys(photo).map(Number).filter((n) => n > 0).sort((a, b) => a - b);
  if (!sizes.length) return null;
  const want = size * 2;
  const pick = sizes.find((n) => n >= want) ?? sizes[sizes.length - 1];
  const url = photo[String(pick)];
  return url ? (url.startsWith("http") ? url : server + url) : null;
}

/** SPEC 1.2 / design gen.py: first item (host, leftmost; the API already orders host first) has the highest zIndex and sits on top. */
export function avatarStackZIndex(index: number): number {
  return 10 - index; // 10, 9, 8, … so index 0 is on top of later members
}

/** Party card member row (SPEC 1.2): at most 4 avatars + "+N"; host first (the API already orders the list). */
export function avatarStack<T>(members: T[], max = 4): { shown: T[]; extra: number } {
  // SPEC: max 4 avatars + a "+N" disc of the same size (screen 01: 4 photos + "+3" for 7 rigs).
  if (members.length <= max) return { shown: members, extra: 0 };
  return { shown: members.slice(0, max), extra: members.length - max };
}

/** "7 rigs shooting now" when anyone shot in the last 30 min, else the first names ("Justin, Sam, Kai"). */
export function memberRowText(members: AvatarMember[]): { bold: string; rest: string } {
  const n = members.filter((m) => m.shooting).length;
  if (n > 0) return { bold: `${n} ${n === 1 ? "rig" : "rigs"}`, rest: " shooting now" };
  const names = members.map((m) => m.display_name).filter(Boolean);
  if (!names.length) return { bold: "", rest: "" };
  const [first, ...others] = names;
  const more = others.length > 3 ? `, ${others.slice(0, 2).join(", ")} +${others.length - 2}` : others.length ? `, ${others.join(", ")}` : "";
  return { bold: first, rest: more };
}

/** "ZWO ASI2600MC Pro · RedCat 51" (camera · telescope), the text that always sits next to an avatar. */
export function gearLine(rig: PublicRig): string {
  if (!rig) return "No rig yet";
  return [rig.camera, rig.telescope].filter(Boolean).join(" · ") || rig.name || "No rig yet";
}

/** "1.29″/px · 2.1° × 1.4°" for the rig sheets. */
export function opticsLine(rig: PublicRig): string | null {
  if (!rig || rig.image_scale == null) return null;
  const fov = rig.fov_deg && rig.fov_deg.length === 2 ? ` · ${rig.fov_deg[0].toFixed(1)}° × ${rig.fov_deg[1].toFixed(1)}°` : "";
  return `${rig.image_scale.toFixed(2)}″/px${fov}`;
}

/** "51 mm · 250 mm f/4.9" under the telescope name (effective focal length, reducer included). */
export function scopeDetail(rig: PublicRig): string | null {
  if (!rig?.aperture_mm || !rig?.focal_mm) return null;
  return `${Math.round(rig.aperture_mm)} mm · ${Math.round(rig.focal_mm)} mm f/${(rig.focal_mm / rig.aperture_mm).toFixed(1)}`;
}
