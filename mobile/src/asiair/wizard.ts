// The ASIAIR upload wizard's steps and summary, kept pure so the order and skip rules are testable.
import type { LightSource, RemoteSub, SubGroup } from "./listing";

export type WizardStep = "connect" | "location" | "flats" | "darks" | "confirm" | "area" | "join";
export const WIZARD_STEPS: WizardStep[] = ["connect", "location", "flats", "darks", "confirm", "area", "join"];
export const STEP_TITLES: Record<WizardStep, string> = {
  connect: "Connect ASIAIR",
  location: "Location",
  flats: "Upload flats?",
  darks: "Upload darks or biases?",
  confirm: "Check your choices",
  area: "Select the area",
  join: "Join the party",
};

export type WizardChoices = {
  sourceKeys: string[]; // empty = every location
  flats: boolean | null;
  darks: boolean | null;
  groupKeys: string[];
};

export const emptyChoices: WizardChoices = { sourceKeys: [], flats: null, darks: null, groupKeys: [] };

/** Can the user press Next on this step? */
export function canAdvance(step: WizardStep, c: WizardChoices, ctx: { connected: boolean; sources: LightSource[] }): boolean {
  switch (step) {
    case "connect": return ctx.connected;
    case "location": return ctx.sources.length <= 1 || c.sourceKeys.length > 0;
    case "flats": return c.flats !== null;
    case "darks": return c.darks !== null;
    case "confirm": return true;
    case "area": return c.groupKeys.length > 0;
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

export function summaryLines(c: WizardChoices, ctx: { sources: LightSource[]; flatCount: number; darkCount: number; biasCount: number }): string[] {
  const where = !ctx.sources.length
    ? "No light folders found yet"
    : c.sourceKeys.length
      ? ctx.sources.filter((s) => c.sourceKeys.includes(s.key)).map((s) => `${s.share} · ${s.root}`).join(", ")
      : ctx.sources.map((s) => `${s.share} · ${s.root}`).join(", ");
  return [
    `Location: ${where}`,
    `Flats: ${c.flats ? `yes (${ctx.flatCount} found)` : "no"}`,
    `Darks and biases: ${c.darks ? `yes (${ctx.darkCount} darks, ${ctx.biasCount} biases found)` : "no"}`,
  ];
}
