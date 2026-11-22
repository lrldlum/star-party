// Upload a light while it is still being read from the ASIAIR: each piece the SMB read delivers is appended to a
// streamed upload on the server (POST .../subs/stream, PUT .../subs/stream/{token} with Upload-Offset, POST
// .../complete). At 0.5-1 MB/s SMB the file is fully on the server moments after the last byte is read, instead
// of after read time + upload time. Any problem (network, offset gap, too much backlog) just stops the stream;
// the file is on the phone anyway and the normal upload queue sends it whole.

export type StreamHttp = (method: "POST" | "PUT", path: string,
  init: { json?: unknown; body?: Uint8Array; headers?: Record<string, string>; timeoutMs?: number; signal?: AbortSignal }) => Promise<{ status: number; body: any }>;

export type StreamInfo = { uploadId: string; filename: string; size: number; rig: string; frameType?: string; jobId?: string };
export type StreamResult = { status: number; body: any };

const MAX_PUT = 4 * 1024 * 1024;

export class LightStream {
  private http: StreamHttp;
  private base: string;
  private info: StreamInfo;
  private token: string | null = null;
  private sent = 0; // bytes the server has
  private expect = 0; // next offset push() should get
  private queue: Uint8Array[] = [];
  private queued = 0;
  private pumping: Promise<void> | null = null;
  private started: Promise<void> | null = null;
  broken: string | null = null;
  private o: { minChunk: number; maxBacklog: number; onSent?: (sent: number, total: number) => void };

  constructor(http: StreamHttp, stackId: string, info: StreamInfo,
              opts: { minChunk?: number; maxBacklog?: number; onSent?: (sent: number, total: number) => void } = {}) {
    this.http = http;
    this.base = `/api/stacks/${stackId}/subs/stream`;
    this.info = info;
    this.o = { minChunk: opts.minChunk ?? 1024 * 1024, maxBacklog: opts.maxBacklog ?? 48 * 1024 * 1024, onSent: opts.onSent };
  }

  private ctrl = typeof AbortController !== "undefined" ? new AbortController() : undefined;
  get bytesSent() { return this.sent; }
  /** Bytes handed to push() so far (where a resumed read must continue). */
  get bytesRead() { return this.expect; }

  private fail(why: string) {
    if (!this.broken) this.broken = why;
    this.ctrl?.abort();
    this.queue = [];
    this.queued = 0;
  }

  /** A piece read from the ASIAIR at `offset` (in order). Never throws: the read must not depend on the upload. */
  push(offset: number, bytes: Uint8Array) {
    if (this.broken) return;
    if (offset !== this.expect) return this.fail(`read jumped from ${this.expect} to ${offset}`);
    this.expect += bytes.length;
    this.queue.push(bytes);
    this.queued += bytes.length;
    if (this.queued > this.o.maxBacklog) return this.fail("upload fell too far behind the read");
    if (this.queued >= this.o.minChunk) this.kick();
  }

  private start(): Promise<void> {
    this.started ??= (async () => {
      const r = await this.http("POST", this.base, { json: { upload_id: this.info.uploadId, filename: this.info.filename,
        size: this.info.size, rig: this.info.rig, frame_type: this.info.frameType ?? "light", restart: true, job_id: this.info.jobId }, timeoutMs: 30000,
        signal: this.ctrl?.signal });
      if (r.status !== 200 || !r.body?.token) throw new Error(`stream start: HTTP ${r.status} ${r.body?.detail ?? ""}`);
      this.token = r.body.token;
      // A fresh read starts at 0 (restart: the server drops bytes an earlier, broken attempt left).
      if (r.body.offset !== 0) throw new Error(`server already has ${r.body.offset} bytes of this file`);
      this.sent = 0;
    })();
    return this.started;
  }

  private kick() {
    if (this.pumping || this.broken) return;
    this.pumping = (async () => {
      try {
        await this.start();
        while (!this.broken && this.queued > 0) {
          // At most MAX_PUT per request: a cancel or a dead link costs one bounded request, not the whole backlog.
          const parts: Uint8Array[] = [];
          let n = 0;
          while (this.queue.length && n + this.queue[0].length <= MAX_PUT) { const b = this.queue.shift()!; parts.push(b); n += b.length; }
          if (!parts.length) { const b = this.queue.shift()!; parts.push(b); n = b.length; }
          this.queued -= n;
          const body = new Uint8Array(n);
          let p = 0;
          for (const b of parts) { body.set(b, p); p += b.length; }
          const r = await this.http("PUT", `${this.base}/${this.token}`, { body, headers: { "Upload-Offset": String(this.sent) },
            timeoutMs: Math.max(60000, (n / (64 * 1024)) * 1000), signal: this.ctrl?.signal });
          if (r.status !== 200) throw new Error(`stream append: HTTP ${r.status} ${r.body?.detail ?? ""}`);
          this.sent = r.body.offset;
          this.o.onSent?.(this.sent, this.info.size);
        }
      } catch (e) {
        this.fail((e as Error).message);
      } finally {
        this.pumping = null;
      }
    })();
  }

  /** The read finished: send the rest and complete. null = the stream broke (send the file the normal way). */
  async finish(): Promise<StreamResult | null> {
    if (this.broken) return null;
    if (this.expect !== this.info.size) { this.fail(`read ${this.expect} of ${this.info.size} bytes`); return null; }
    while (this.pumping || (this.queued > 0 && !this.broken)) {
      if (!this.pumping) this.kick();
      await this.pumping;
    }
    if (this.broken) return null;
    if (this.sent !== this.info.size) { this.fail(`server has ${this.sent} of ${this.info.size} bytes`); return null; }
    try {
      const r = await this.http("POST", `${this.base}/${this.token}/complete`, { timeoutMs: 60000, signal: this.ctrl?.signal });
      if (r.status >= 200 && r.status < 300) return r;
      this.fail(`stream complete: HTTP ${r.status} ${r.body?.detail ?? ""}`); // the queue resends and shows the reason
      return null;
    } catch (e) {
      this.fail((e as Error).message);
      return null;
    }
  }

  abort(why = "cancelled") { this.fail(why); }
  /** Aborted by Cancel/Replace (not a network problem): nothing about this file may be sent again. */
  get cancelled() { return this.broken === "cancelled" || this.broken === "replaced"; }
}

/** The phone's live streams by file key. QA e8cd59c P1-A: a stream stays here until its finish() settles (the tail
 * PUTs and the complete happen after the READ ended), so Cancel/Replace can always abort it. */
export class StreamRegistry<E extends { stream: LightStream; jobId?: string }> extends Map<string, E> {
  /** Finish the stream under `key`; it is untracked only once that has settled (and only if it is still the same one). */
  async finishTracked(key: string): Promise<StreamResult | null> {
    const e = this.get(key);
    if (!e) return null;
    try {
      return await e.stream.finish();
    } finally {
      if (this.get(key) === e) this.delete(key);
    }
  }
  /** Abort every stream (or only one job's) and forget them. */
  abortAll(why: string, jobId?: string) {
    for (const [k, e] of this) {
      if (jobId && e.jobId && e.jobId !== jobId) continue;
      e.stream.abort(why);
      this.delete(k);
    }
  }
}
