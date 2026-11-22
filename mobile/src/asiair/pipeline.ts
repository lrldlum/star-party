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
