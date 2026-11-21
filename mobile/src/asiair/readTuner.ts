// Adaptive SMB read size: start big (1 MB x4 in flight), step down after a timeout (256 KB x2, then 64 KB x1)
// so a slow or flaky hotspot still makes progress, and step back up after reads succeed again.
export type ReadLevel = { chunk: number; window: number };

export class ReadTuner {
  levels: ReadLevel[];
  i = 0;
  private okBytes = 0;
  private upAfter: number;

  constructor(maxChunk: number, window = 4, opts: { upAfterBytes?: number } = {}) {
    const top = { chunk: Math.min(1 << 20, maxChunk), window: Math.max(1, window) };
    const all = [top, { chunk: 256 * 1024, window: 2 }, { chunk: 64 * 1024, window: 1 }];
    this.levels = all.filter((l, k) => k === 0 || (l.chunk * l.window < top.chunk * top.window && l.chunk <= maxChunk));
    this.upAfter = opts.upAfterBytes ?? 8 * 1024 * 1024;
  }

  get level(): ReadLevel { return this.levels[this.i]; }
  label(l: ReadLevel = this.level) { return `${Math.round(l.chunk / 1024)}KBx${l.window}`; }

  /** After a timeout. Returns true when the level changed. */
  stepDown(): boolean {
    this.okBytes = 0;
    if (this.i >= this.levels.length - 1) return false;
    this.i++;
    return true;
  }

  /** After bytes arrived fine. Returns true when it stepped back up a level. */
  onSuccess(bytes: number): boolean {
    if (this.i === 0) return false;
    this.okBytes += bytes;
    if (this.okBytes < this.upAfter) return false;
    this.okBytes = 0;
    this.i--;
    return true;
  }
}
