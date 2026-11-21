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
