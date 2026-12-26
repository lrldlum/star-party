// Incremental, resumable, read-only copy of ASIAIR subs onto the phone.
//
// - Tracks every sub by share/path with its size and mtime; a sub already
//   copied with the same size and mtime is never pulled again.
// - Skips a sub whose size is still changing (the ASIAIR is writing it):
//   it must look the same across two looks, be a whole number of 2880-byte
//   FITS blocks, and match the size its own header promises.
// - Resumes a half-copied sub from the bytes already on the phone, as long as
//   the remote size and mtime did not change.
// - Only ever opens files for reading. Nothing is written, renamed or deleted
//   on the ASIAIR.

import type { AsiairConnection } from "./connection";
import { expectedFitsSize, FITS_BLOCK, parseFitsHeader } from "./fits";
import type { RemoteSub } from "./listing";
import { joinPath } from "./names";
import { ReadTuner } from "./readTuner";
import { SmbError, SmbLinkError, SmbTimeoutError } from "./smb/client";

export type SyncState = "seen" | "partial" | "done";
export type SyncEntry = {
  key: string;
  share: string;
  path: string;
  size: number;
  mtime: number;
  state: SyncState;
  bytes: number;
  localPath?: string;
  seenSize: number;
  seenMtime: number;
  seenAt: number;
  doneAt?: number;
};

export interface SyncStore {
  get(key: string): SyncEntry | undefined;
  set(entry: SyncEntry): void;
  entries(): SyncEntry[];
  flush(): Promise<void>;
}

/** Where copied subs land. Paths are absolute, "/" separated. */
export interface FileSink {
  size(path: string): Promise<number>; // -1 when missing
  append(path: string, bytes: Uint8Array): Promise<void>;
  remove(path: string): Promise<void>;
  rename(from: string, to: string): Promise<void>;
  mkdirp(dir: string): Promise<void>;
  /** First n bytes of a local file (for the pre-upload FITS check). Optional: without it only the size is checked. */
  readHead?(path: string, n: number): Promise<Uint8Array>;
  /** n bytes at offset of a local file (a streamed light that fell behind sends the rest from the phone's copy). */
  readRange?(path: string, offset: number, n: number): Promise<Uint8Array>;
}

/**
 * Is the local copy whole? Size must equal the ASIAIR's size and, when the header parses as FITS, what the header
 * promises (NAXIS x BITPIX + padding). Returns null when fine, else the real reason (shown to the user).
 */
export async function verifyLocalCopy(sink: FileSink, path: string, sourceSize: number | undefined, name = path.split("/").pop()): Promise<string | null> {
  const mb = (n: number) => (n / 1e6).toFixed(1);
  const have = await sink.size(path);
  if (have < 0) return `${name} is missing on the phone; re-copying it from the ASIAIR`;
  if (sourceSize && have !== sourceSize) return `${name} is truncated on the phone (${mb(have)} of ${mb(sourceSize)} MB); re-copying it from the ASIAIR`;
  if (sink.readHead) {
    try {
      const want = expectedFitsSize(parseFitsHeader(await sink.readHead(path, FITS_BLOCK * 2)));
      if (want !== undefined && want !== have) return `${name} is truncated (the FITS header promises ${mb(want)} MB, the phone has ${mb(have)} MB); re-copying it from the ASIAIR`;
    } catch { /* not parseable as FITS: the size check stands */ }
  }
  return null;
}

export type Outcome = "downloaded" | "resumed" | "already" | "growing" | "error" | "aborted";
export type FileResult = { sub: RemoteSub; outcome: Outcome; entry?: SyncEntry; detail?: string };
export type Progress = { sub: RemoteSub; bytes: number; total: number; fileIndex: number; fileCount: number };

export type SyncOptions = {
  localRoot: string;
  settleMs?: number;
  requireFitsBlocks?: boolean;
  window?: number;
  onProgress?: (p: Progress) => void;
  /** A file's bulk copy is starting (from = bytes already on the phone). */
  onFileStart?: (sub: RemoteSub, from: number) => void;
  onFileDone?: (entry: SyncEntry, sub: RemoteSub) => Promise<void> | void;
  /** Each piece as it lands on the phone (offset in the file), e.g. to upload while the read goes on. */
  onBytes?: (sub: RemoteSub, offset: number, bytes: Uint8Array) => void;
  signal?: { aborted: boolean };
  /** Telemetry: smb_timeout, smb_link_error, smb_stepdown, smb_stepup, smb_reconnect, read_file_mbps. */
  onEvent?: (stage: string, fields: Record<string, unknown>) => void;
  /** Reconnect + resume tries per file after a link error or timeout (default 5), with backoff. */
  linkRetries?: number;
  /** Backoff before reconnect attempt n (ms). Default 1 s, 2 s, 4 s, 8 s, 16 s. */
  backoffMs?: (attempt: number) => number;
  now?: () => number;
  sleep?: (ms: number) => Promise<void>;
};

export class MemorySyncStore implements SyncStore {
  map = new Map<string, SyncEntry>();
  get(key: string) { return this.map.get(key); }
  set(e: SyncEntry) { this.map.set(e.key, { ...e }); }
  entries() { return [...this.map.values()]; }
  async flush() {}
}

export const subKey = (s: { share: string; path: string }) => `${s.share}/${s.path}`;

export class AsiairSync {
  private conn: AsiairConnection;
  store: SyncStore;
  private sink: FileSink;
  private o: SyncOptions;

  constructor(conn: AsiairConnection, store: SyncStore, sink: FileSink, opts: SyncOptions) {
    this.conn = conn;
    this.store = store;
    this.sink = sink;
    this.o = opts;
  }

  /** Phone-side path. Each segment is made URI-safe ("EMMC Images" -> "EMMC_Images"). */
  localPathFor(sub: RemoteSub) {
    const safe = joinPath(sub.share, sub.path).split("/").map((seg) => seg.replace(/[^A-Za-z0-9._-]/g, "_")).join("/");
    return `${this.o.localRoot.replace(/\/$/, "")}/${safe}`;
  }

  private now() { return this.o.now ? this.o.now() : Date.now(); }
  private sleep(ms: number) { return this.o.sleep ? this.o.sleep(ms) : new Promise<void>((r) => setTimeout(r, ms)); }

  /** First pass of the stability rule, using only what the listing told us. */
  classify(sub: RemoteSub): "already" | "stable" | "maybe" | "growing" {
    const prev = this.store.get(subKey(sub));
    if (prev?.state === "done" && prev.size === sub.size && prev.mtime === sub.mtime) return "already";
    if (sub.size <= 0) return "growing";
    const fitsBlocks = (this.o.requireFitsBlocks ?? true) && !/\.(xisf|tif|tiff)$/i.test(sub.name || sub.path || "");
    if (fitsBlocks && sub.size % FITS_BLOCK !== 0) return "growing";
    if (prev && prev.seenSize === sub.size && prev.seenMtime === sub.mtime && prev.seenAt < this.now()) return "stable";
    return "maybe";
  }

  private remember(sub: RemoteSub, patch: Partial<SyncEntry> = {}) {
    const key = subKey(sub);
    const prev = this.store.get(key);
    const e: SyncEntry = {
      key,
      share: sub.share,
      path: sub.path,
      size: prev?.size ?? sub.size,
      mtime: prev?.mtime ?? sub.mtime,
      state: prev?.state ?? "seen",
      bytes: prev?.bytes ?? 0,
      localPath: prev?.localPath,
      seenSize: sub.size,
      seenMtime: sub.mtime,
      seenAt: this.now(),
      doneAt: prev?.doneAt,
      ...patch,
    };
    this.store.set(e);
    return e;
  }

  /** Copy every new, finished sub in `subs`. */
  async syncOnce(subs: RemoteSub[]): Promise<FileResult[]> {
    const results: FileResult[] = [];
    const maybe: RemoteSub[] = [];
    const ready: RemoteSub[] = [];
    for (const s of subs) {
      const c = this.classify(s);
      if (c === "already") results.push({ sub: s, outcome: "already", entry: this.store.get(subKey(s)) });
      else if (c === "growing") {
        this.remember(s);
        results.push({ sub: s, outcome: "growing", detail: "size not a whole FITS block yet" });
      } else if (c === "stable") ready.push(s);
      else maybe.push(s);
    }
    // Look twice: one shared pause, then re-stat the unknowns.
    if (maybe.length) {
      const settle = this.o.settleMs ?? 1500;
      if (settle > 0) await this.sleep(settle);
      for (const s of maybe) {
        let st;
        try {
          st = await this.conn.withTree(s.share, (t) => t.stat(s.path));
        } catch (e) {
          results.push({ sub: s, outcome: "error", detail: (e as Error).message });
          continue;
        }
        if (settle > 0 && (st.size !== s.size || st.mtime !== s.mtime)) {
          s.size = st.size;
          s.mtime = st.mtime;
          this.remember(s);
          results.push({ sub: s, outcome: "growing", detail: "size changed while we looked" });
        } else ready.push(s);
      }
    }
    for (let i = 0; i < ready.length; i++) {
      if (this.o.signal?.aborted) {
        results.push({ sub: ready[i], outcome: "aborted" });
        continue;
      }
      results.push(await this.download(ready[i], i, ready.length));
    }
    await this.store.flush();
    return results;
  }

  tuner: ReadTuner | null = null;
  private ev(stage: string, fields: Record<string, unknown>) { try { this.o.onEvent?.(stage, fields); } catch { /* telemetry never breaks a copy */ } }

  /**
   * Copy one file. A dropped link or a timed-out READ does not end the pass: step the read size down (after a
   * timeout), reconnect with backoff and resume from the .part offset, up to linkRetries times.
   */
  private async download(sub: RemoteSub, fileIndex: number, fileCount: number): Promise<FileResult> {
    const tries = this.o.linkRetries ?? 5;
    const t0 = this.now();
    let startBytes = -1;
    let lastFailAt = -1; // .part bytes at the previous failure
    let reconnects = 0;
    for (let attempt = 0; ; attempt++) {
      const r = await this.downloadOnce(sub, fileIndex, fileCount, (from) => { if (startBytes < 0) startBytes = from; });
      // "About 5 tries" means 5 failures in a row without progress: a long file on a link that drops every
      // minute or so keeps going as long as each connection moves at least 1 MB.
      const at = r.entry?.bytes ?? 0;
      if (r.link && lastFailAt >= 0 && at - lastFailAt >= 1024 * 1024) attempt = 0;
      if (r.link) lastFailAt = at;
      if (r.outcome === "downloaded" || r.outcome === "resumed") {
        const secs = (this.now() - t0) / 1000;
        const bytes = sub.size - Math.max(0, startBytes);
        this.ev("read_file_mbps", { file: sub.name, bytes, seconds: Math.round(secs * 10) / 10, mbps: secs > 0 ? Math.round((bytes / 1e6 / secs) * 100) / 100 : null, retries: reconnects, level: this.tuner?.label() });
      }
      if (!r.link || attempt >= tries || this.o.signal?.aborted) {
        const { link: _l, ...out } = r;
        if (r.link && attempt >= tries) out.detail = `${r.detail} (gave up after ${tries} reconnects; will resume from the copied part)`;
        return out;
      }
      const timeout = r.link === "timeout";
      this.ev(timeout ? "smb_timeout" : "smb_link_error", { file: sub.name, attempt: attempt + 1, error: r.detail, bytes: r.entry?.bytes ?? null, level: this.tuner?.label() });
      if (timeout && this.tuner) {
        const from = this.tuner.label();
        if (this.tuner.stepDown()) this.ev("smb_stepdown", { file: sub.name, from, to: this.tuner.label() });
      }
      const wait = this.o.backoffMs ? this.o.backoffMs(attempt) : Math.min(16000, 1000 * 2 ** attempt);
      this.conn.drop();
      await this.sleep(wait);
      if (this.o.signal?.aborted) return { sub, outcome: "aborted", detail: "aborted" };
      reconnects++;
      this.ev("smb_reconnect", { file: sub.name, attempt: attempt + 1, delayMs: wait });
    }
  }

  private async downloadOnce(sub: RemoteSub, fileIndex: number, fileCount: number, onStart: (from: number) => void): Promise<FileResult & { link?: "timeout" | "drop" }> {
    const key = subKey(sub);
    const finalPath = this.localPathFor(sub);
    const partPath = finalPath + ".part";
    try {
      let tree;
      try {
        tree = await this.conn.tree(sub.share);
      } catch (e) {
        if (e instanceof SmbError) throw e; // a real SMB answer (no such share, access denied): not a link problem
        throw new SmbLinkError(`could not reach the ASIAIR: ${(e as Error).message}`);
      }
      return await (async () => {
        const prev = this.store.get(key);
        const f = await tree.openRead(sub.path);
        try {
          if (f.size !== sub.size || f.mtime !== sub.mtime) {
            sub.size = f.size;
            sub.mtime = f.mtime;
            this.remember(sub);
            return { sub, outcome: "growing" as Outcome, detail: "changed since listing" };
          }
          await this.sink.mkdirp(finalPath.slice(0, finalPath.lastIndexOf("/")));
          let have = await this.sink.size(partPath);
          const sameVersion = prev && prev.size === f.size && prev.mtime === f.mtime;
          if (have < 0 || !sameVersion || have > f.size) {
            if (have >= 0) await this.sink.remove(partPath);
            have = 0;
          }
          const resumedFrom = have;
          this.remember(sub, { size: f.size, mtime: f.mtime, state: "partial", bytes: have, localPath: finalPath });
          // Header check before the bulk copy: the header says how big a finished file is.
          const head = await f.read(0, FITS_BLOCK * 2);
          try {
            const want = expectedFitsSize(parseFitsHeader(head));
            if (want !== undefined && want !== f.size) {
              this.remember(sub, { state: resumedFrom ? "partial" : "seen" });
              return { sub, outcome: "growing" as Outcome, detail: `header promises ${want} bytes, ${f.size} written so far` };
            }
          } catch {
            /* not parseable as FITS: copy it anyway, the engine will judge */
          }
          let written = have;
          let lastSave = 0;
          this.o.onFileStart?.(sub, have);
          onStart(have);
          if (!this.tuner) this.tuner = new ReadTuner((tree as any).client?.maxRead ?? 1 << 20, this.o.window ?? 4);
          const tuner = this.tuner;
          // In segments, so a step back up (after reads succeed again) applies within the same file.
          while (written < f.size) {
            const lvl = tuner.level;
            const segEnd = Math.min(f.size, written + Math.max(4 * 1024 * 1024, lvl.chunk * lvl.window * 4));
            const before = written;
            const pos = await f.readRange(written, segEnd, async (bytes) => {
              if (this.o.signal?.aborted) throw new Error("aborted");
              await this.sink.append(partPath, bytes);
              try { this.o.onBytes?.(sub, written, bytes); } catch { /* the copy never depends on the upload */ }
              written += bytes.length;
              this.o.onProgress?.({ sub, bytes: written, total: f.size, fileIndex, fileCount });
              if (written - lastSave > 4 * 1024 * 1024) {
                lastSave = written;
                this.remember(sub, { state: "partial", bytes: written });
              }
              const from = tuner.label();
              if (tuner.onSuccess(bytes.length)) this.ev("smb_stepup", { file: sub.name, from, to: tuner.label() });
            }, lvl.window, lvl.chunk);
            if (pos < segEnd || written === before) break; // file ended early
          }
          const got = await this.sink.size(partPath);
          if (got !== f.size) {
            this.remember(sub, { state: "partial", bytes: Math.max(0, got) });
            return { sub, outcome: "error" as Outcome, detail: `copied ${got} of ${f.size} bytes; will resume` };
          }
          if ((await this.sink.size(finalPath)) >= 0) await this.sink.remove(finalPath);
          await this.sink.rename(partPath, finalPath);
          const entry = this.remember(sub, { state: "done", bytes: f.size, size: f.size, mtime: f.mtime, localPath: finalPath, doneAt: this.now() });
          await this.store.flush();
          await this.o.onFileDone?.(entry, sub);
          return { sub, outcome: (resumedFrom > 0 ? "resumed" : "downloaded") as Outcome, entry };
        } finally {
          await f.close().catch(() => {});
        }
      })();
    } catch (e) {
      const msg = (e as Error).message;
      const got = await this.sink.size(partPath);
      this.remember(sub, { state: got > 0 ? "partial" : "seen", bytes: Math.max(0, got) });
      await this.store.flush();
      const link = e instanceof SmbTimeoutError ? "timeout" as const : e instanceof SmbLinkError ? "drop" as const : undefined;
      // A stop asked for while the read was in flight (QA 263bb4b P2-1: the connection is dropped to stop a calibration
      // read at once) is an abort, not a link problem: the .part is kept and resumes later.
      const stopped = msg === "aborted" || !!this.o.signal?.aborted;
      return { sub, outcome: stopped ? "aborted" : "error", detail: msg, entry: this.store.get(key), link: stopped ? undefined : link };
    }
  }
}
