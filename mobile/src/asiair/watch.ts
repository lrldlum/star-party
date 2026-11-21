// Live folder watch, pure part: which light subs on the ASIAIR are NEW since the party went live.
// Read-only by construction: it only decides what to copy; listing and copying are reads.
import type { RemoteSub } from "./listing";

export type WatchStatus = "watching" | "paused" | "stopped";
export type WatchState = {
  status: WatchStatus;
  goLiveAt: number;
  /** Every sub key that existed at go-live, plus each new sub once it is copied: never picked up again. */
  seen: string[];
  /** Light folders watched: `${share}|${root}`. */
  sources: string[];
  intervalSec: number;
  lastCheckAt: number | null;
  found: number;
  lastError: string | null;
};

/**
 * Grace for the ASIAIR's clock running a little behind the phone's. Anything present at go-live is in the seen
 * set already, so this only lets in subs that appeared after go-live with a slightly early timestamp.
 */
export const CLOCK_GRACE_MS = 10 * 60 * 1000;

export const keyOf = (s: RemoteSub) => `${s.share}/${s.path}`;

export function startWatch(present: RemoteSub[], sources: string[], now = Date.now(), intervalSec = 12): WatchState {
  return { status: "watching", goLiveAt: now, seen: present.map(keyOf), sources, intervalSec, lastCheckAt: null, found: 0, lastError: null };
}

/** New lights: in a watched folder, not seen before, and written after go-live. Oldest first. */
export function newSubs(listed: RemoteSub[], w: Pick<WatchState, "seen" | "goLiveAt" | "sources">): RemoteSub[] {
  const seen = new Set(w.seen);
  const cutoff = w.goLiveAt - CLOCK_GRACE_MS;
  return listed
    .filter((s) => !s.frameType || s.frameType === "light")
    .filter((s) => !w.sources.length || w.sources.includes(`${s.share}|${s.root}`))
    .filter((s) => !seen.has(keyOf(s)) && s.mtime > cutoff)
    .sort((a, b) => a.mtime - b.mtime);
}
