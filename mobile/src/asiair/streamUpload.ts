// Upload a light while it is still being read from the ASIAIR: each piece the SMB read delivers is appended to a
// streamed upload on the server (POST .../subs/stream, PUT .../subs/stream/{token} with Upload-Offset, POST
// .../complete). At 0.5-1 MB/s SMB the file is fully on the server moments after the last byte is read, instead
// of after read time + upload time. Any problem (network, offset gap, too much backlog) just stops the stream;
// the file is on the phone anyway and the normal upload queue sends it whole.

export type StreamHttp = (method: "POST" | "PUT", path: string,
  init: { json?: unknown; body?: Uint8Array; headers?: Record<string, string>; timeoutMs?: number; signal?: AbortSignal }) => Promise<{ status: number; body: any; retryAfterMs?: number }>;

export type StreamInfo = { uploadId: string; filename: string; size: number; rig: string; rigId?: number; frameType?: string; jobId?: string };
export type StreamResult = { status: number; body: any; retryAfterMs?: number };

const MAX_PUT = 4 * 1024 * 1024;
/** QA 44e5528 bug 2: one wait between resume checks is at most this long, even when Retry-After asks for more. */
export const STREAM_MAX_WAIT_MS = 120_000;
/** A server that keeps answering "busy" (429/503 + Retry-After) holds the stream at most this long in total. */
export const STREAM_BUSY_BUDGET_MS = 10 * 60_000;

/** Wait before the next resume check: the linear backoff, or the server's Retry-After if longer, capped. */
export function resumeWaitMs(backoffMs: number, retryAfterMs: number | undefined, capMs = STREAM_MAX_WAIT_MS) {
  return Math.min(capMs, Math.max(backoffMs, retryAfterMs ?? 0));
}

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
  private o: { minChunk: number; maxBacklog: number; putRetries: number; retryMs: number; maxWaitMs: number; busyBudgetMs: number;
    onSent?: (sent: number, total: number) => void };
  /** QA e8cd59c P2-A: past maxBacklog the in-memory pieces are dropped and the rest is sent from the phone's copy. */
  private spilled = false;
  private readLocal: ((offset: number, n: number) => Promise<Uint8Array>) | null = null;
  resumes = 0;

  constructor(http: StreamHttp, stackId: string, info: StreamInfo,
              opts: { minChunk?: number; maxBacklog?: number; putRetries?: number; retryMs?: number; maxWaitMs?: number; busyBudgetMs?: number;
                      onSent?: (sent: number, total: number) => void } = {}) {
    this.http = http;
    this.base = `/api/stacks/${stackId}/subs/stream`;
    this.info = info;
    this.o = { minChunk: opts.minChunk ?? 1024 * 1024, maxBacklog: opts.maxBacklog ?? 16 * 1024 * 1024,
      putRetries: opts.putRetries ?? 5, retryMs: opts.retryMs ?? 1000, maxWaitMs: opts.maxWaitMs ?? STREAM_MAX_WAIT_MS,
      busyBudgetMs: opts.busyBudgetMs ?? STREAM_BUSY_BUDGET_MS, onSent: opts.onSent };
  }

  /** Where the rest can be read from once the light is on the phone (set when its read ends). */
  setLocal(read: (offset: number, n: number) => Promise<Uint8Array>) { this.readLocal = read; }
  get isSpilled() { return this.spilled; }
  /** Still holding the uplink (for the one-stream-at-a-time rule). */
  get active() { return !this.broken && !this.done; }
  private done = false;

  private ctrl = typeof AbortController !== "undefined" ? new AbortController() : undefined;
  get bytesSent() { return this.sent; }
  /** Bytes handed to push() so far (where a resumed read must continue). */
  get bytesRead() { return this.expect; }
  /** The upload id the server keeps this file's bytes under (the queue resumes from it if the stream breaks). */
  get uploadId() { return this.info.uploadId; }
  /** Waits between resume checks (tests, telemetry). */
  waits: number[] = [];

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
    if (this.spilled) return; // the rest goes from the phone's copy in finish()
    this.queue.push(bytes);
    this.queued += bytes.length;
    if (this.queued > this.o.maxBacklog) {
      // Bounded memory: the upload is slower than the read. Keep what is in flight, drop the buffer; finish() sends
      // [sent, size) from the local file (bytes already sent are never sent again).
      this.spilled = true;
      this.queue = [];
      this.queued = 0;
      return;
    }
    if (this.queued >= this.o.minChunk) this.kick();
  }

  private start(): Promise<void> {
    this.started ??= (async () => {
      const r = await this.http("POST", this.base, { json: { upload_id: this.info.uploadId, filename: this.info.filename,
        size: this.info.size, rig: this.info.rig, ...(this.info.rigId ? { rig_id: this.info.rigId } : {}), frame_type: this.info.frameType ?? "light", restart: true, job_id: this.info.jobId }, timeoutMs: 30000,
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
          await this.put(body);
        }
      } catch (e) {
        this.fail((e as Error).message);
      } finally {
        this.pumping = null;
      }
    })();
  }

  /** Append `body` at this.sent. A broken PUT (socket hang-up, timeout, 5xx, offset mismatch) is resumed from the
   * offset the server reports: only the missing bytes go again, never the whole file (QA e8cd59c P2-A).
   * QA 44e5528 bug 2: a 429/503 carrying Retry-After is honoured (wait = max(backoff, Retry-After), capped at
   * maxWaitMs) and, being the server asking for patience rather than a failure, does not use up putRetries; such
   * "busy" answers may hold the stream for busyBudgetMs in total. */
  private async put(body: Uint8Array) {
    const from = this.sent;
    let failures = 0; // counted failures (no answer, 5xx without Retry-After, ...)
    let busySince: number | null = null; // first "busy" answer of the current run of them
    let retryAfterMs: number | undefined;
    const note = (ra: number | undefined) => {
      retryAfterMs = ra;
      if (ra === undefined) { failures++; busySince = null; } else busySince ??= Date.now();
    };
    for (;;) {
      let err: string;
      try {
        const r = await this.http("PUT", `${this.base}/${this.token}`, { body: body.subarray(this.sent - from), headers: { "Upload-Offset": String(this.sent) },
          timeoutMs: Math.max(60000, ((body.length - (this.sent - from)) / (64 * 1024)) * 1000), signal: this.ctrl?.signal });
        if (r.status === 200) {
          this.sent = r.body.offset;
          this.o.onSent?.(this.sent, this.info.size);
          return;
        }
        if (r.status === 409 && typeof r.body?.offset !== "number") throw new Error(`stream append: HTTP 409 ${r.body?.detail ?? ""}`); // job cancelled
        if (r.status >= 400 && r.status < 500 && r.status !== 408 && r.status !== 409 && r.status !== 429) throw new Error(`stream append: HTTP ${r.status} ${r.body?.detail ?? ""}`);
        err = `HTTP ${r.status}`;
        // 503 and 429 are the host asking us to wait. They do not spend the hard-failure budget,
        // even when Retry-After was lost. A 500 does.
        if (r.status === 503 || r.status === 429) note(r.retryAfterMs ?? this.o.retryMs);
        else note(r.status === 409 ? undefined : r.retryAfterMs);
      } catch (e) {
        if (this.broken) throw e;
        err = (e as Error).message;
        if (/^stream append: HTTP/.test(err)) throw e;
        // A reset while we were still sending is how a busy 503 used to arrive. Treat it as busy.
        if (/reset|ECONNRESET|EPIPE|hang up|broken pipe/i.test(err)) note(this.o.retryMs);
        else note(undefined);
      }
      // Ask the server where it is (start without restart = resume, a few hundred bytes) and continue from there.
      // QA 263bb4b P2-3: the chunk goes again only once that small request answered; a failing server gets
      // small probes, not the same 4 MB again and again.
      for (;;) {
        if (failures > this.o.putRetries) throw new Error(`stream append failed ${failures} times: ${err}`);
        if (busySince !== null && Date.now() - busySince > this.o.busyBudgetMs) throw new Error(`server busy for ${Math.round((Date.now() - busySince) / 1000)} s: ${err}`);
        const wait = resumeWaitMs(this.o.retryMs * Math.max(1, failures), retryAfterMs, this.o.maxWaitMs);
        this.waits.push(wait);
        await new Promise((ok) => setTimeout(ok, wait));
        if (this.broken) throw new Error(this.broken);
        const r = await this.http("POST", this.base, { json: { upload_id: this.info.uploadId, filename: this.info.filename,
          size: this.info.size, rig: this.info.rig, ...(this.info.rigId ? { rig_id: this.info.rigId } : {}), frame_type: this.info.frameType ?? "light", restart: false, job_id: this.info.jobId },
          timeoutMs: 30000, signal: this.ctrl?.signal }).catch((e) => ({ status: 0, body: { detail: (e as Error).message }, retryAfterMs: undefined }));
        if (r.status === 200 && typeof r.body?.offset === "number") {
          const have = r.body.offset;
          if (have < from || have > from + body.length) throw new Error(`server has ${have} bytes, expected ${from}..${from + body.length}`);
          this.resumes++;
          this.sent = have;
          if (have === from + body.length) { this.o.onSent?.(this.sent, this.info.size); return; }
          break; // the server answers: PUT the rest of this chunk
        }
        if (r.status === 409) throw new Error(`stream resume: HTTP 409 ${r.body?.detail ?? ""}`);
        if (this.broken) throw new Error(this.broken);
        if (r.status === 503 || r.status === 429) note(r.retryAfterMs ?? this.o.retryMs);
        else note(r.retryAfterMs);
        err = r.status ? `resume HTTP ${r.status}` : String(r.body?.detail ?? "no answer");
      }
    }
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
    if (this.spilled && this.sent < this.info.size) {
      if (!this.readLocal) { this.fail("upload fell too far behind the read"); return null; }
      try {
        await this.start();
        while (!this.broken && this.sent < this.info.size) {
          const n = Math.min(MAX_PUT, this.info.size - this.sent);
          const bytes = await this.readLocal(this.sent, n);
          if (bytes.length !== n) throw new Error(`local copy: read ${bytes.length} of ${n} bytes at ${this.sent}`);
          await this.put(bytes);
        }
      } catch (e) {
        this.fail((e as Error).message);
        return null;
      }
    }
    if (this.broken) return null;
    if (this.sent !== this.info.size) { this.fail(`server has ${this.sent} of ${this.info.size} bytes`); return null; }
    try {
      const r = await this.http("POST", `${this.base}/${this.token}/complete`, { timeoutMs: 60000, signal: this.ctrl?.signal });
      if (r.status >= 200 && r.status < 300) { this.done = true; return r; }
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

/** QA e8cd59c P2-C: a whole-file upload over the resumable stream protocol, read from the phone's copy. A light found by
 * the live watch can pre-empt it (abort) and it continues later from the server's offset instead of starting over.
 * Used for calibration frames (52 MB each, they used to block a new light for a whole upload). */
export function resumableSend(http: StreamHttp, readRange: (path: string, offset: number, n: number) => Promise<Uint8Array>,
  item: { id: string; uploadId?: string; localPath: string; filename: string; bytes?: number; rig: string; rigId?: number; frameType?: string; jobId?: string; stackId: string },
  signal?: AbortSignal, onProgress?: (sent: number, total: number) => void): Promise<StreamResult & { resumedAt?: number }> {
  return (async () => {
    const size = item.bytes ?? 0;
    const base = `/api/stacks/${item.stackId}/subs/stream`;
    const start = await http("POST", base, { json: { upload_id: item.uploadId ?? item.id, filename: item.filename, size, rig: item.rig,
      ...(item.rigId ? { rig_id: item.rigId } : {}), frame_type: item.frameType ?? "light", restart: false, job_id: item.jobId }, timeoutMs: 30000, signal });
    if (start.status !== 200 || !start.body?.token) return start;
    const token = start.body.token as string;
    let off = Number(start.body.offset) || 0;
    const resumedAt = off;
    while (off < size) {
      if (signal?.aborted) throw new Error("aborted");
      const n = Math.min(MAX_PUT, size - off);
      const body = await readRange(item.localPath, off, n);
      if (body.length !== n) throw new Error(`local copy: read ${body.length} of ${n} bytes at ${off}`);
      const r = await http("PUT", `${base}/${token}`, { body, headers: { "Upload-Offset": String(off) },
        timeoutMs: Math.max(60000, (n / (64 * 1024)) * 1000), signal });
      if (r.status === 409 && typeof r.body?.offset === "number") { off = r.body.offset; continue; }
      if (r.status !== 200) return r;
      off = r.body.offset;
      onProgress?.(off, size);
    }
    const done = await http("POST", `${base}/${token}/complete`, { timeoutMs: 120000, signal });
    return { ...done, resumedAt };
  })();
}

/** QA 44e5528 bug 4: a light whose stream broke (5 failed resume checks, a busy server past its budget, a dropped
 * read) used to be re-sent whole by multipart, wasting what the server already had (15.7 MB in QA's run). Now the
 * queue's sender resumes it from the server's offset over the stream protocol, under the broken stream's upload id.
 * Only when the server says that upload is gone (404/410) does it fall back to `plain` (whole file). A server that has
 * no bytes under that id simply answers offset 0 and the file goes whole over the stream protocol. */
export function withStreamResume<I extends { id: string; resumeUploadId?: string; localPath: string; filename: string; bytes?: number;
                                             rig: string; rigId?: number; frameType?: string; jobId?: string; stackId: string }>(
  plain: (item: I, signal?: AbortSignal) => Promise<StreamResult>, http: StreamHttp,
  readRange: ((path: string, offset: number, n: number) => Promise<Uint8Array>) | undefined,
  hooks: { onProgress?: (item: I, sent: number, total: number) => void; onResumed?: (item: I, at: number) => void; onGone?: (item: I, status: number) => void } = {},
) {
  return async (item: I, signal?: AbortSignal): Promise<StreamResult> => {
    if (!item.resumeUploadId || !item.bytes || !readRange) return plain(item, signal);
    const r = await resumableSend(http, readRange, { ...item, uploadId: item.resumeUploadId }, signal, (sent, total) => hooks.onProgress?.(item, sent, total));
    if (r.status === 404 || r.status === 410) {
      hooks.onGone?.(item, r.status);
      delete item.resumeUploadId;
      return plain(item, signal);
    }
    if (r.status >= 200 && r.status < 300) {
      delete item.resumeUploadId;
      if (r.resumedAt) hooks.onResumed?.(item, r.resumedAt);
    }
    return r;
  };
}
