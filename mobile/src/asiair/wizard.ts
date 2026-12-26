// The ASIAIR upload wizard's steps and summary, kept pure so the order and skip rules are testable.
import { labelsFor } from "../ecosystems";
import type { LightSource, RemoteSub, SubGroup } from "./listing";
import { calibrationKindOf, flatDarkMismatch, sameExposure } from "./names";

export type WizardStep = "connect" | "location" | "area" | "subs" | "flats" | "darks" | "confirm" | "join";
export const WIZARD_STEPS: WizardStep[] = ["connect", "location", "area", "subs", "flats", "darks", "confirm", "join"];
export function stepTitles(ecosystemId?: string | null): Record<WizardStep, string> {
  const connect = ecosystemId ? labelsFor(ecosystemId).connect_short : STEP_TITLES.connect;
  return { ...STEP_TITLES, connect };
}

export const STEP_TITLES: Record<WizardStep, string> = {
  connect: "Connect ASIAIR",
  location: "Location",
  area: "Select the area",
  subs: "Pick subs",
  flats: "Upload flats?",
  darks: "Upload darks or biases?",
  confirm: "Check your choices",
  join: "Join the party",
};

/** At most this many calibration frames of each type go up: a master needs a handful, not months of them. */
export const CALIBRATION_PER_KIND = 5;

export type WizardChoices = {
  sourceKeys: string[]; // empty = every location
  flats: boolean | null;
  darks: boolean | null;
  groupKeys: string[];
  /** Sync keys of the existing subs to upload; null = not chosen yet (the picker starts with all of them). */
  subKeys: string[] | null;
};

export const emptyChoices: WizardChoices = { sourceKeys: [], flats: null, darks: null, groupKeys: [], subKeys: null };

const keyOf = (s: RemoteSub) => `${s.share}/${s.path}`;

/** Lights the picker offers: the chosen areas in the chosen locations, newest first. */
export function pickerSubs(groups: SubGroup[], c: WizardChoices): RemoteSub[] {
  return groupsInSources(groups, c.sourceKeys).filter((g) => c.groupKeys.includes(g.key)).flatMap((g) => g.subs)
    .sort((a, b) => Math.max(b.mtime, b.capturedAt) - Math.max(a.mtime, a.capturedAt));
}

/** The existing lights that will be uploaded: exactly the ones ticked (all of them until the user changes it). */
export function pickedSubs(groups: SubGroup[], c: WizardChoices): RemoteSub[] {
  const offer = pickerSubs(groups, c);
  if (c.subKeys === null) return offer;
  const on = new Set(c.subKeys);
  return offer.filter((s) => on.has(keyOf(s)));
}

/**
 * Calibration to send with these lights, capped per type and newest first. Darks prefer the lights'
 * exposure (a dark only calibrates lights of the same length), flats the lights' filter.
 */
export type CalibrationLists = { flat: RemoteSub[]; dark: RemoteSub[]; bias: RemoteSub[]; darkflat?: RemoteSub[] };

export function pickCalibration(cal: CalibrationLists, lights: RemoteSub[], perKind = CALIBRATION_PER_KIND, o: { darks?: boolean } = {}) {
  const newest = (xs: RemoteSub[]) => [...xs].sort((a, b) => Math.max(b.mtime, b.capturedAt) - Math.max(a.mtime, a.capturedAt));
  const mode = <T,>(xs: (T | undefined)[]) => {
    const n = new Map<T, number>();
    for (const x of xs) if (x !== undefined) n.set(x, (n.get(x) ?? 0) + 1);
    return [...n.entries()].sort((a, b) => b[1] - a[1])[0]?.[0];
  };
  const exp = mode(lights.map((l) => l.meta.exptime));
  const filter = mode(lights.map((l) => l.meta.filter));
  const prefer = (xs: RemoteSub[], match: (s: RemoteSub) => boolean) => {
    const sorted = newest(xs);
    const hit = sorted.filter(match);
    return (hit.length ? hit : sorted).slice(0, perKind);
  };
  const flat = prefer(cal.flat, (f) => filter === undefined || f.meta.filter === filter);
  // QA P3-D: a Dark_ frame tagged as a flat dark at listing stays a DARK when it matches the exposure of the lights
  // picked here (it calibrates them). Only the selected lights count, not every light on the card.
  // QA b856fcc R3: only while darks are going up; with darks off it stays a flat dark for the flats.
  const darksOn = o.darks !== false;
  const lightExps = darksOn ? [...new Set(lights.map((l) => l.meta.exptime).filter((e): e is number => !!e))] : [];
  const backToDark = (cal.darkflat ?? []).filter((d) => calibrationKindOf(d.path) === "dark" && lightExps.some((e) => sameExposure(e, d.meta.exptime)))
    .map((d) => ({ ...d, frameType: "dark" as const }));
  const moved = new Set(backToDark.map((d) => d.path));
  // QA P2-B: flat darks must match the picked flats (exposure, gain, binning, temps, window): no fallback to any
  // flat dark. With none matching, none go up; the server then uses a saved master flat dark or the bias.
  const darkflat = newest((cal.darkflat ?? []).filter((d) => !moved.has(d.path) && flat.some((fl) => flatDarkMismatch(fl, d) === null)))
    .slice(0, perKind);
  return {
    flat,
    dark: prefer([...cal.dark, ...backToDark], (d) => exp === undefined || d.meta.exptime === exp),
    bias: newest(cal.bias).slice(0, perKind),
    darkflat,
  };
}

/** Can the user press Next on this step? */
export function canAdvance(step: WizardStep, c: WizardChoices, ctx: { connected: boolean; sources: LightSource[] }): boolean {
  switch (step) {
    case "connect": return ctx.connected;
    case "location": return ctx.sources.length <= 1 || c.sourceKeys.length > 0;
    case "area": return c.groupKeys.length > 0;
    case "subs": return true; // zero is fine: upload nothing old, only what the live watch finds
    case "flats": return c.flats !== null;
    case "darks": return c.darks !== null;
    case "confirm": return true;
    case "join": return true;
  }
}

/** Lights in the chosen locations. */
export function subsInSources(subs: RemoteSub[], sourceKeys: string[]): RemoteSub[] {
  if (!sourceKeys.length) return subs;
  return subs.filter((s) => sourceKeys.includes(`${s.share}|${s.root}`));
}

export function groupsInSources(groups: SubGroup[], sourceKeys: string[]): SubGroup[] {
  if (!sourceKeys.length) return groups;
  return groups
    .map((g) => {
      const subs = subsInSources(g.subs, sourceKeys);
      return subs.length === g.subs.length ? g : { ...g, subs, count: subs.length, bytes: subs.reduce((n, s) => n + s.size, 0), exposureSec: subs.reduce((n, s) => n + (s.meta.exptime ?? 0), 0) };
    })
    .filter((g) => g.count > 0);
}

/**
 * Exactly the calibration frames a job uploads. The wizard's counts and startUploadJob both use this, so the
 * numbers on screen always equal what goes up (CALIBRATION_PER_KIND of each type at most).
 */
export function calibrationPlan(cal: CalibrationLists, lights: RemoteSub[], o: { flats: boolean; darks: boolean }) {
  const capped = pickCalibration(cal, lights, CALIBRATION_PER_KIND, { darks: o.darks });
  const flat = o.flats ? capped.flat : [];
  const darkflat = o.flats ? capped.darkflat : []; // flat darks belong to the flats ("Upload flats?")
  const dark = o.darks ? capped.dark : [];
  const bias = o.darks ? capped.bias : [];
  return { flat, darkflat, dark, bias, files: [...flat, ...darkflat, ...dark, ...bias],
    counts: { flatCount: capped.flat.length, darkFlatCount: capped.darkflat.length, darkCount: capped.dark.length, biasCount: capped.bias.length } };
}

export function summaryLines(c: WizardChoices, ctx: { sources: LightSource[]; flatCount: number; darkFlatCount?: number; darkCount: number; biasCount: number; pickedCount?: number; offeredCount?: number }): string[] {
  const where = !ctx.sources.length
    ? "No light folders found yet"
    : c.sourceKeys.length
      ? ctx.sources.filter((s) => c.sourceKeys.includes(s.key)).map((s) => `${s.share} · ${s.root}`).join(", ")
      : ctx.sources.map((s) => `${s.share} · ${s.root}`).join(", ");
  return [
    `Location: ${where}`,
    ...(ctx.pickedCount !== undefined ? [`Existing subs: ${ctx.pickedCount} of ${ctx.offeredCount ?? ctx.pickedCount} picked`] : []),
    `Flats: ${c.flats ? `yes (${ctx.flatCount}${ctx.darkFlatCount ? ` + ${ctx.darkFlatCount} flat dark${ctx.darkFlatCount === 1 ? "" : "s"}` : ""})` : "no"}`,
    `Darks and biases: ${c.darks ? `yes (${ctx.darkCount} darks, ${ctx.biasCount} biases)` : "no"}`,
    "After joining: new subs the ASIAIR saves are uploaded as they appear.",
  ];
}

/**
 * The flats step's flat-dark lines (CDS, Nov 24 2026). The main line stays on one line at iPhone SE width (at most
 * CALIBRATION_PER_KIND flat darks go up, so it is never longer than "5 flat darks go up with them").
 */
export function flatDarkLines(count: number): { main: string; secondary: string } | null {
  if (count <= 0) return null;
  return { main: `${count} flat dark${count === 1 ? " goes" : "s go"} up with them`, secondary: "Bias frames shot at your flats' exposure" };
}
