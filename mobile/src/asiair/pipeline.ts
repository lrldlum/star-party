// The wizard upload's order of work, kept pure so it can be unit-tested without React Native.
// Phase 1 copies the lights off the ASIAIR; each light is queued (and the queue pumped) the moment it lands,
// so light N uploads while light N+1 is read. Phase 2, calibration, is not even read until every light has
// been drained to the server: Live view gets its first stack without waiting on flats, darks or biases.
import { isLight } from "./job";

export type Phase = "lights" | "calibration";

export async function runLightsFirst<S extends { frameType?: string }>(
  remaining: S[],
  steps: {
    /** Copy these files off the ASIAIR (queuing each as it lands). Return false to stop (paused/disconnected). */
    copy: (subs: S[], phase: Phase) => Promise<boolean>;
    /** Wait until everything queued so far has been sent (or given up for now). */
    drain: (phase: Phase) => Promise<void>;
  },
): Promise<boolean> {
  for (const phase of ["lights", "calibration"] as Phase[]) {
    const subs = remaining.filter((s) => isLight(s) === (phase === "lights"));
    if (!subs.length) continue;
    if (!(await steps.copy(subs, phase))) return false;
    await steps.drain(phase);
  }
  return true;
}

/**
 * Calibration is copied one file at a time and gives way to a light the live watch found (QA ec77050 P2-5: a light
 * saved mid-calibration waited ~286 s behind the calibration copy in hand on a slow link). The watch makes the copy
 * in hand stop (its .part is kept); the light is copied and queued; then the SAME calibration file resumes from its
 * .part. A copy that ended "aborted" while the job was not stopped is that hand-over, not a failure.
 */
export async function copyCalibrationYielding<S, R extends { outcome?: string }>(files: S[], o: {
  /** Copy one file (resumes from its .part); an interrupted copy returns outcome "aborted". */
  copyOne: (f: S) => Promise<R[]>;
  /** Before each file: wait for a live-watch light that is being copied right now. */
  beforeEach: () => Promise<void>;
  /** The job was stopped, cancelled or replaced. */
  stopped: () => boolean;
  /** The copy in hand (the watch makes it give way), null between files. */
  onCopy?: (p: Promise<R[]> | null) => void;
  maxYieldsPerFile?: number;
}): Promise<R[]> {
  const out: R[] = [];
  let yields = 0;
  for (let i = 0; i < files.length;) {
    await o.beforeEach();
    if (o.stopped()) break;
    const p = o.copyOne(files[i]);
    o.onCopy?.(p);
    let r: R[];
    try { r = await p; } finally { o.onCopy?.(null); }
    if (!o.stopped() && r.length && r.every((x) => x.outcome === "aborted") && yields < (o.maxYieldsPerFile ?? 50)) {
      yields++;
      continue; // gave way to a light: the same file again, from its .part
    }
    out.push(...r);
    i++;
    yields = 0;
  }
  return out;
}

// ---- QA 263bb4b P2-2: interleaved calibration on a slow ASIAIR link.
// Lights first kept the stack uncalibrated for ~36 min on a 0.5-1 MB/s link (12 lights x ~110 s before the first
// calibration frame). On a slow link: the first light (first look), then 1 dark + 1 flat, then one calibration frame
// after every 3 lights, bias last. On a fast link lights-first stays (calibrated a few minutes after Join anyway).

/** Interleave when reading the remaining lights first would take longer than this. */
export const INTERLEAVE_IF_LIGHTS_TAKE_S = 300;

export function shouldInterleave(o: { readMbps: number | null; lightBytesLeft: number; calFiles: number; slowMbps?: number }): boolean {
  if (!o.calFiles || o.readMbps === null || !(o.readMbps > 0)) return false;
  if (o.readMbps >= (o.slowMbps ?? 2.0)) return false;
  return o.lightBytesLeft / (o.readMbps * 1e6) > INTERLEAVE_IF_LIGHTS_TAKE_S;
}

export type Batch<S> = { phase: Phase; files: S[] };

/**
 * The order of work after the first light: [1 dark, 1 flat], then (3 lights, 1 calibration frame) repeated, then
 * whatever is left (lights, then calibration). Calibration frames alternate dark/flat; biases go last.
 */
export function interleavePlan<S extends { frameType?: string }>(lights: S[], cal: S[], every = 3): Batch<S>[] {
  const of = (t: string) => cal.filter((c) => (c.frameType ?? "") === t);
  const darks = of("dark"), flats = of("flat"), bias = of("bias"), flatDarks = of("darkflat");
  const other = cal.filter((c) => !["dark", "flat", "bias", "darkflat"].includes(c.frameType ?? ""));
  const calOrder: S[] = [];
  // A flat dark follows each flat: a master flat with its offset removed is ready as early as possible.
  for (let i = 0; i < Math.max(darks.length, flats.length, flatDarks.length); i++) {
    if (darks[i]) calOrder.push(darks[i]);
    if (flats[i]) calOrder.push(flats[i]);
    if (flatDarks[i]) calOrder.push(flatDarks[i]);
  }
  calOrder.push(...other, ...bias);
  const out: Batch<S>[] = [];
  const firstCal = calOrder.splice(0, (darks.length ? 1 : 0) + (flats.length ? 1 : 0) || 1);
  if (firstCal.length) out.push({ phase: "calibration", files: firstCal });
  const ls = [...lights];
  while (ls.length || calOrder.length) {
    if (ls.length) out.push({ phase: "lights", files: ls.splice(0, every) });
    if (calOrder.length) out.push({ phase: "calibration", files: ls.length ? calOrder.splice(0, 1) : calOrder.splice(0) });
  }
  return out;
}

/**
 * Lights first, or interleaved on a slow link: the first light is copied (and queued) alone, then `decide()` says
 * whether the rest goes lights-first (runLightsFirst) or in interleavePlan batches. `drain` runs only after the
 * lights-first lights (interleaved batches just keep the queue pumping).
 */
export async function runAdaptive<S extends { frameType?: string; size?: number }>(
  remaining: S[],
  steps: {
    copy: (subs: S[], phase: Phase) => Promise<boolean>;
    drain: (phase: Phase) => Promise<void>;
    /** After the first light: interleave the rest? */
    decide: (rest: { lights: S[]; cal: S[] }) => boolean;
    onInterleave?: (plan: Batch<S>[]) => void;
  },
): Promise<boolean> {
  const lights = remaining.filter((s) => isLight(s));
  const cal = remaining.filter((s) => !isLight(s));
  if (!lights.length || !cal.length) return runLightsFirst(remaining, steps);
  if (!(await steps.copy(lights.slice(0, 1), "lights"))) return false;
  const rest = { lights: lights.slice(1), cal };
  if (!steps.decide(rest)) return runLightsFirst([...rest.lights, ...rest.cal], steps);
  const plan = interleavePlan(rest.lights, rest.cal);
  steps.onInterleave?.(plan);
  for (const b of plan) if (!(await steps.copy(b.files, b.phase))) return false;
  await steps.drain("calibration");
  return true;
}
