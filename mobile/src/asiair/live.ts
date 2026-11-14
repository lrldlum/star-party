// Live mode: every N seconds, list the active target folder, copy new
// finished subs, and push the upload queue.

import type { AsiairConnection } from "./connection";
import { listLights, RemoteSub } from "./listing";
import type { AsiairSync, FileResult } from "./sync";
import type { PumpReport, UploadQueue } from "./uploadQueue";

export type LiveTick = { at: number; listed: number; results: FileResult[]; pump?: PumpReport; error?: string };

/** The target whose newest sub is most recent: what the ASIAIR is shooting now. */
export function activeTarget(subs: RemoteSub[]): { share: string; target: string } | null {
  let best: RemoteSub | null = null;
  for (const s of subs) if (!best || Math.max(s.mtime, s.capturedAt) > Math.max(best.mtime, best.capturedAt)) best = s;
  return best ? { share: best.share, target: best.target } : null;
}

export class LiveWatcher {
  private conn: AsiairConnection;
  private sync: AsiairSync;
  private queue: UploadQueue | null;
  share: string;
  target: string;
  intervalMs: number;
  running = false;
  ticks = 0;
  private timer: any = null;
  private busy: Promise<LiveTick> | null = null;
  private onTick?: (t: LiveTick) => void;

  constructor(opts: { conn: AsiairConnection; sync: AsiairSync; queue?: UploadQueue | null; share: string; target: string; intervalMs?: number; onTick?: (t: LiveTick) => void }) {
    this.conn = opts.conn;
    this.sync = opts.sync;
    this.queue = opts.queue ?? null;
    this.share = opts.share;
    this.target = opts.target;
    this.intervalMs = opts.intervalMs ?? 10000;
    this.onTick = opts.onTick;
  }

  /** One poll. Safe to call while running; overlapping calls share a poll. */
  tick(): Promise<LiveTick> {
    if (!this.busy) {
      this.busy = (async () => {
        const t: LiveTick = { at: Date.now(), listed: 0, results: [] };
        try {
          const subs = await listLights(this.conn, this.share, { target: this.target });
          t.listed = subs.length;
          t.results = await this.sync.syncOnce(subs);
        } catch (e) {
          t.error = (e as Error).message; // hotspot dropped: next tick reconnects
        }
        if (this.queue) t.pump = await this.queue.pump();
        this.ticks++;
        this.onTick?.(t);
        return t;
      })().finally(() => { this.busy = null; });
    }
    return this.busy;
  }

  start() {
    if (this.running) return;
    this.running = true;
    const loop = async () => {
      if (!this.running) return;
      await this.tick();
      if (this.running) this.timer = setTimeout(loop, this.intervalMs);
    };
    loop();
  }

  async stop() {
    this.running = false;
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    if (this.busy) await this.busy;
  }
}
