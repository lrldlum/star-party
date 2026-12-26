// Offline-first upload queue: subs copied off the ASIAIR wait here until the
// phone can reach StackTogether again, then go to the party stack through the
// engine's existing API (POST /api/stacks/{id}/subs, multipart file + rig).

/** 0 for lights, then bias, dark, flat: the order uploads go in. */
export function frameRankOf(i: { frameType?: string }) {
  const t = i.frameType;
  return !t || t === "light" ? 0 : t === "bias" ? 1 : t === "dark" ? 2 : 3;
}

export type UploadState = "queued" | "uploading" | "done" | "failed" | "skipped";
export type UploadItem = {
  id: string;
  sourceKey: string;
  localPath: string;
  filename: string;
  stackId: string;
  rig: string;
  rigId?: number;
  /** light (default) or a calibration type; sent as frame_type so the server files it correctly. */
  frameType?: "light" | "flat" | "dark" | "bias" | "darkflat";
  /** The wizard upload this item belongs to (for the progress banner). */
  jobId?: string;
  state: UploadState;
  attempts: number;
  nextAt: number;
  addedAt: number;
  error?: string;
  /** Why the last attempt failed (classifyUploadError). */
  errorKind?: UploadErrorKind;
  subId?: string;
  subStatus?: string;
  /** File size, when known: sets the upload timeout and the MB/s shown while sending. */
  bytes?: number;
  /** Being uploaded by a stream while it is read off the ASIAIR (streamUpload.ts); the queue does not send it. */
  streaming?: boolean;
  /** QA 44e5528 bug 4: its light stream broke with bytes possibly on the server under this upload id; the sender
   * resumes from the server's offset (resumableSend) instead of sending the whole file again by multipart. */
  resumeUploadId?: string;
  /** User asked to upload a sub the pre-upload gate skipped. */
  forceUpload?: boolean;
};

export interface QueueStore {
  load(): Promise<UploadItem[]>;
  save(items: UploadItem[]): Promise<void>;
}

export type SendResult = { status: number; body: any; retryAfterMs?: number };

/** Retry-After (seconds or an HTTP date) in ms, capped at 10 minutes; undefined when absent/garbage. */
export function parseRetryAfter(v: string | null | undefined, now = Date.now()): number | undefined {
  if (!v) return undefined;
  const t = v.trim();
  if (/^\d+(\.\d+)?$/.test(t)) return Math.min(600000, Math.round(Number(t) * 1000));
  const d = Date.parse(t);
  return Number.isFinite(d) ? Math.min(600000, Math.max(0, d - now)) : undefined;
}
/** Throws on a network failure (offline); resolves with any HTTP answer. */
export type Sender = (item: UploadItem, signal?: AbortSignal) => Promise<SendResult>;

export type QueueOptions = {
  baseDelayMs?: number;
  maxDelayMs?: number;
  /** Jitter source (tests). */
  random?: () => number;
  now?: () => number;
  join?: (stackId: string) => Promise<void>;
  onChange?: (items: UploadItem[]) => void;
  /** Telemetry/progress hooks around each send. */
  onSendStart?: (item: UploadItem) => void;
  onSendEnd?: (item: UploadItem, r: { status?: number; body?: any; error?: string; ms: number }) => void;
  /** Is this phone on the internet right now (NetInfo)? Used to tell "offline" from "server unreachable". */
  online?: () => Promise<boolean | null> | boolean | null;
  /** Every failed attempt, classified (telemetry: upload_error). */
  onUploadError?: (item: UploadItem, e: ClassifiedUploadError) => void;
  /** Right before a send: null when the local file is whole, else the reason (truncated, missing). Never upload a partial. */
  verify?: (item: UploadItem) => Promise<string | null>;
  /** The item failed verify and was dropped from the queue: delete the bad copy and re-copy it. */
  onVerifyFail?: (item: UploadItem, reason: string) => Promise<void> | void;
  /** Local quality gate. Return a skip message to keep the light off the network; null lets it upload. */
  preupload?: (item: UploadItem) => Promise<string | null>;
  /** Hold calibration back while this says so (lights still being read / streamed): lights land first. */
  holdCalibration?: () => boolean;
  /** QA e8cd59c P2-A: a light is streaming (uploading while it is read): hold every other upload so it gets the
   * whole uplink (parallel uploads split it and made the first real light 4x slower). */
  holdUploads?: () => boolean;
  /** QA 263bb4b P2-2: while interleaving on a slow ASIAIR link a light stream uses only the SMB read rate (0.5-1 MB/s)
   * of the uplink: calibration may go beside it instead of waiting for a gap that never comes. */
  calibrationBesideStream?: () => boolean;
  /** cancelJob() dropped a streaming item: stop its stream. */
  onCancelStream?: (item: UploadItem) => void;
  /** QA 263bb4b P2-3: after the server failed (5xx/429/408 or online-but-no-answer), a cheap check (GET /api/health)
   * runs when the pause ends; only when it answers does a file go again. Without it the "probe" was the next whole
   * file (6 rounds x 52 MB = 313 MB sent to a failing server). True / {ok: true} = the server answers.
   * QA 44e5528 bug 1: a failed probe may carry the server's Retry-After (429/503); the next probe waits at least that. */
  probe?: () => Promise<boolean | { ok: boolean; retryAfterMs?: number }>;
  /** Telemetry for each probe. */
  onProbe?: (ok: boolean, ms: number, retryAfterMs?: number) => void;
};

export type PumpReport = { uploaded: number; failed: number; offline: boolean; waiting: number };

export class MemoryQueueStore implements QueueStore {
  items: UploadItem[] = [];
  async load() { return this.items.map((i) => ({ ...i })); }
  async save(items: UploadItem[]) { this.items = items.map((i) => ({ ...i })); }
}

let seq = 0;

export class UploadQueue {
  items: UploadItem[] = [];
  private store: QueueStore;
  private send: Sender;
  private o: QueueOptions;
  private pumping: Promise<PumpReport> | null = null;
  private again = false;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private inflight = new Map<string, AbortController>();
  private stopped = false;

  constructor(store: QueueStore, send: Sender, opts: QueueOptions = {}) {
    this.store = store;
    this.send = send;
    this.o = opts;
  }

  private now() { return this.o.now ? this.o.now() : Date.now(); }

  async init() {
    this.items = await this.store.load();
    // An upload cut off by the app closing goes back in line.
    for (const i of this.items) {
      if (i.state === "uploading") i.state = "queued";
      delete i.streaming; // a stream does not survive a relaunch: the queue sends the file
    }
    await this.persist();
  }

  /** Queue an item that a stream is already uploading (shown as uploading; the pump skips it). */
  async enqueueStreaming(x: Parameters<UploadQueue["enqueue"]>[0]) {
    const item = await this.enqueue(x);
    if (item.state === "queued") {
      item.state = "uploading";
      item.streaming = true;
      item.attempts++;
      await this.persist();
    }
    return item;
  }

  /** The stream finished: done with the server's answer, or (res null) back in line for a normal upload. */
  async streamDone(id: string, res: SendResult | null, resumeUploadId?: string) {
    const item = this.items.find((i) => i.id === id);
    if (!item || !item.streaming) return;
    delete item.streaming;
    if (resumeUploadId && !(res && res.status >= 200 && res.status < 300)) item.resumeUploadId = resumeUploadId;
    if (res && res.status >= 200 && res.status < 300) {
      item.state = "done";
      item.error = undefined;
      item.subId = res.body?.sub?.id ?? res.body?.sub?.sub_id;
      item.subStatus = res.body?.sub?.status;
    } else {
      item.state = "queued";
      item.nextAt = 0;
    }
    await this.persist();
    void this.pump();
  }

  private async persist() {
    await this.store.save(this.items);
    this.o.onChange?.(this.items.map((i) => ({ ...i })));
  }

  async enqueue(x: { sourceKey: string; localPath: string; filename: string; stackId: string; rig?: string; rigId?: number; frameType?: UploadItem["frameType"]; jobId?: string; bytes?: number; resumeUploadId?: string }) {
    const dup = this.items.find((i) => i.sourceKey === x.sourceKey && i.stackId === x.stackId && i.state !== "failed");
    if (dup) return dup;
    const item: UploadItem = {
      id: `${this.now().toString(36)}-${(seq++).toString(36)}`,
      sourceKey: x.sourceKey,
      localPath: x.localPath,
      filename: x.filename,
      stackId: x.stackId,
      rig: x.rig ?? "asiair",
      ...(x.rigId ? { rigId: x.rigId } : {}),
      ...(x.frameType && x.frameType !== "light" ? { frameType: x.frameType } : {}),
      ...(x.jobId ? { jobId: x.jobId } : {}),
      ...(x.bytes ? { bytes: x.bytes } : {}),
      ...(x.resumeUploadId ? { resumeUploadId: x.resumeUploadId } : {}),
      state: "queued",
      attempts: 0,
      nextAt: 0,
      addedAt: this.now(),
    };
    this.items.push(item);
    await this.persist();
    this.scheduleNext(); // restart on every queue change, even if nobody calls pump()
    return item;
  }

  stats() {
    const c = { queued: 0, uploading: 0, done: 0, failed: 0 };
    for (const i of this.items) if (i.state in c) c[i.state as keyof typeof c]++;
    return c;
  }

  skipped() {
    return this.items.filter((i) => i.state === "skipped");
  }

  async forceSkipped(id?: string) {
    for (const i of this.items) {
      if (i.state !== "skipped") continue;
      if (id && i.id !== id) continue;
      i.forceUpload = true;
      i.state = "queued";
      i.nextAt = 0;
      i.error = undefined;
    }
    await this.persist();
    return this.pump();
  }

  /** Exponential backoff with jitter (0.75-1.25x), so phones and files do not retry in lockstep every 2-4 s. */
  private delay(attempts: number) {
    const base = this.o.baseDelayMs ?? 2000;
    const d = Math.min(this.o.maxDelayMs ?? 30000, base * 2 ** Math.max(0, attempts - 1));
    return Math.round(d * (0.75 + 0.5 * (this.o.random ?? Math.random)()));
  }

  // QA e8cd59c P2-B: when the server is down (5xx/429/network with the phone online) the WHOLE queue pauses; after
  // the pause exactly one request goes (the probe); only its success lets the rest go. Retry-After is honoured.
  // (Before, each round re-sent every queued 52 MB file to the failing server.)
  private pausedUntil = 0;
  private preempted = new Set<string>();

  /** QA e8cd59c P2-C: a new light is waiting: stop the calibration upload in flight (it resumes later from the server's
   * offset, see resumableSend) so the light goes now. Returns how many were stopped. */
  preemptCalibration(): number {
    let n = 0;
    for (const i of this.items) {
      if (i.state !== "uploading" || i.streaming || frameRankOf(i) === 0) continue;
      const c = this.inflight.get(i.id);
      if (!c) continue;
      this.preempted.add(i.id);
      c.abort();
      n++;
    }
    return n;
  }
  private failStreak = 0;
  /** The server failed: the next send waits for probe() to answer (P2-3). */
  private needsProbe = false;
  /** Probes made / failed (tests, telemetry). */
  probes = { sent: 0, failed: 0 };
  get pausedForMs() { return Math.max(0, this.pausedUntil - this.now()); }
  /** QA 44e5528 bug 1: the server's own Retry-After (from an upload or a probe). wake() does not cut it short, except
   * when the server changed (a new tunnel has not asked us to wait). */
  private retryAfterUntil = 0;
  private pauseQueue(retryAfterMs?: number) {
    this.failStreak++;
    this.needsProbe = true;
    const wait = Math.max(retryAfterMs ?? 0, this.delay(this.failStreak));
    this.pausedUntil = this.now() + wait;
    if (retryAfterMs) this.retryAfterUntil = Math.max(this.retryAfterUntil, this.now() + retryAfterMs);
    return this.pausedUntil;
  }

  /** Retry everything now (e.g. the phone just got internet back), but not before a Retry-After the same server gave.
   * serverChanged: the app moved to another server (tunnel follow), so the old server's Retry-After no longer applies. */
  async wake(opts: { serverChanged?: boolean } = {}) {
    if (opts.serverChanged) this.retryAfterUntil = 0;
    const hold = this.retryAfterUntil > this.now() ? this.retryAfterUntil : 0;
    this.pausedUntil = hold;
    for (const i of this.items) if (i.state === "queued") i.nextAt = Math.min(i.nextAt, hold);
    return this.pump();
  }

  /** Send due items one at a time. Stops at the first sign of being offline. */
  pump(): Promise<PumpReport> {
    if (this.pumping) {
      this.again = true; // something changed mid-pass: go round once more when it ends
      return this.pumping;
    }
    this.pumping = (async () => {
      let r: PumpReport;
      do {
        this.again = false;
        r = await this.run();
      } while (this.again && !r.offline);
      return r;
    })().finally(() => { this.pumping = null; this.scheduleNext(); });
    return this.pumping;
  }

  /**
   * Never stall: after every pass, if anything is still queued (a retry backing off, the server or tunnel down,
   * offline), come back at its retry time, at least every 15 s. Before this only the app coming to the front or
   * the network returning restarted the queue, which froze the banner at "50% · 0 of N".
   */
  private scheduleNext() {
    if (this.stopped) return;
    if (this.timer) { clearTimeout(this.timer); this.timer = null; }
    const due = this.items.filter((i) => i.state === "queued").map((i) => i.nextAt);
    if (!due.length) return;
    const floor = this.o.holdUploads?.() ? 1000 : this.o.holdCalibration?.() ? 2000 : 500; // calibration held back: check again in a moment
    const wait = Math.min(15000, Math.max(floor, Math.min(...due) - this.now(), this.pausedUntil - this.now()));
    this.timer = setTimeout(() => { this.timer = null; void this.pump(); }, wait);
    (this.timer as any)?.unref?.();
  }

  /** Stop the retry timer (tests, logout). */
  stop() {
    this.stopped = true;
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
  }

  /**
   * Cancel a job's uploads: abort the one in flight (the server never stores a half-sent file), and drop
   * everything of that job still waiting. Uploads already done stay done. Returns how many were dropped.
   */
  async cancelJob(jobId: string) {
    let dropped = 0;
    for (const i of this.items) {
      if (i.jobId !== jobId) continue;
      if (i.state === "uploading") this.inflight.get(i.id)?.abort();
      if (i.streaming) this.o.onCancelStream?.(i);
    }
    const before = this.items.length;
    this.items = this.items.filter((i) => !(i.jobId === jobId && (i.state === "queued" || i.state === "uploading" || i.state === "failed")));
    dropped = before - this.items.length;
    await this.persist();
    return dropped;
  }

  async retryFailed() {
    for (const i of this.items) if (i.state === "failed") { i.state = "queued"; i.nextAt = 0; i.error = undefined; }
    await this.persist();
  }

  private async run(): Promise<PumpReport> {
    const r: PumpReport = { uploaded: 0, failed: 0, offline: false, waiting: 0 };
    const tried = new Set<string>();
    for (;;) {
      if (this.now() < this.pausedUntil) { // server down: nothing goes until the pause ends, then one probe
        r.waiting += this.items.filter((i) => i.state === "queued").length;
        r.offline = true;
        break;
      }
      if (this.needsProbe && this.o.probe && this.items.some((i) => i.state === "queued" && i.nextAt <= this.now())) {
        // P2-3: the pause is over. Ask the server with a few bytes first; a file goes only once it answers.
        const t0 = Date.now();
        let ok = false;
        let probeRetryAfter: number | undefined;
        this.probes.sent++;
        try {
          const p = await this.o.probe();
          if (typeof p === "boolean") ok = p;
          else { ok = !!p?.ok; probeRetryAfter = p?.retryAfterMs; }
        } catch { ok = false; }
        this.o.onProbe?.(ok, Date.now() - t0, probeRetryAfter);
        if (!ok) {
          this.probes.failed++;
          const until = this.pauseQueue(probeRetryAfter);
          for (const i of this.items) if (i.state === "queued" && i.nextAt < until) i.nextAt = until;
          r.waiting += this.items.filter((i) => i.state === "queued").length;
          r.offline = true;
          await this.persist();
          break;
        }
        this.needsProbe = false;
      }
      // Lights always go before calibration, even a light queued after calibration (the live watch),
      // then oldest first. Items added while this pump runs are picked up on the next pass.
      let item: UploadItem | undefined;
      let waiting = 0;
      const holdCal = this.o.holdCalibration?.() ?? false;
      const holdAll = this.o.holdUploads?.() ?? false;
      const calBeside = holdAll && (this.o.calibrationBesideStream?.() ?? false);
      for (const i of this.items) {
        if (holdAll && i.state === "queued" && !(calBeside && frameRankOf(i) > 0)) { waiting++; continue; }
        if (i.state !== "queued" || tried.has(i.id)) continue;
        if (i.nextAt > this.now()) { waiting++; continue; }
        if (holdCal && frameRankOf(i) > 0) { waiting++; continue; } // lights first: calibration waits
        if (!item || frameRankOf(i) < frameRankOf(item)) item = i;
      }
      if (!item) { r.waiting += waiting; break; }
      tried.add(item.id);
      if (this.o.preupload && !item.forceUpload) {
        let skip: string | null = null;
        try { skip = await this.o.preupload(item); } catch { skip = null; }
        if (skip) {
          item.state = "skipped";
          item.error = skip;
          r.failed++;
          await this.persist();
          continue;
        }
      }
      if (this.o.verify) {
        let bad: string | null = null;
        try { bad = await this.o.verify(item); } catch (e) { bad = `could not check ${item.filename} on the phone: ${(e as Error).message}`; }
        if (bad) {
          // Never upload (or let the server parse) a partial: drop it here; onVerifyFail re-copies it.
          this.items = this.items.filter((x) => x !== item);
          r.failed++;
          await this.persist();
          await this.o.onVerifyFail?.({ ...item, state: "failed", error: bad }, bad);
          continue;
        }
      }
      item.state = "uploading";
      item.attempts++;
      await this.persist();
      let res: SendResult;
      const t0 = Date.now();
      this.o.onSendStart?.(item);
      const ctrl = typeof AbortController !== "undefined" ? new AbortController() : undefined;
      if (ctrl) this.inflight.set(item.id, ctrl);
      try {
        res = await this.send(item, ctrl?.signal);
        if (res.status === 403 && /join/i.test(String(res.body?.detail ?? "")) && this.o.join) {
          await this.o.join(item.stackId);
          res = await this.send(item, ctrl?.signal);
        }
      } catch (e) {
        this.inflight.delete(item.id);
        this.o.onSendEnd?.(item, { error: (e as Error).message, ms: Date.now() - t0 });
        if (!this.items.includes(item)) continue; // cancelled while in flight: already removed
        if (this.preempted.delete(item.id)) { // gave way to a light: back in line, no error, no backoff
          item.state = "queued";
          item.nextAt = 0;
          item.attempts = Math.max(0, item.attempts - 1);
          await this.persist();
          tried.delete(item.id);
          continue;
        }
        let online: boolean | null = null;
        try { online = (await this.o.online?.()) ?? null; } catch { /* unknown */ }
        const c = classifyUploadError(e, online);
        this.o.onUploadError?.(item, c);
        item.error = c.message;
        item.errorKind = c.kind;
        if (!c.retry) {
          // A bug in this build (e.g. an unsupported upload body): retrying cannot help, say so.
          item.state = "failed";
          r.failed++;
          await this.persist();
          continue;
        }
        // Not a dead end: the retry timer (scheduleNext) brings it back at nextAt.
        item.state = "queued";
        item.nextAt = this.now() + this.delay(item.attempts);
        if (c.kind === "server_unreachable") item.nextAt = this.pauseQueue(); // online but the server is not answering
        r.offline = true;
        await this.persist();
        break; // no point trying the rest right now
      }
      this.inflight.delete(item.id);
      this.o.onSendEnd?.(item, { status: res.status, body: res.body, ms: Date.now() - t0 });
      if (!this.items.includes(item)) continue; // cancelled meanwhile
      if (res.status >= 200 && res.status < 300) {
        this.failStreak = 0;
        this.needsProbe = false;
        this.retryAfterUntil = 0;
        item.state = "done";
        item.error = undefined;
        item.subId = res.body?.sub?.id ?? res.body?.sub?.sub_id;
        item.subStatus = res.body?.sub?.status;
        r.uploaded++;
      } else if (res.status === 408 || res.status === 429 || res.status >= 500) {
        // The server (or Cloudflare / a proxy in front of it) is down or overloaded: same as not answering.
        // Classified + reported (upload_error), backed off, and the rest of the queue waits too (no hammering).
        const c = classifyHttpStatus(res.status, res.body?.detail);
        this.o.onUploadError?.(item, c);
        item.state = "queued";
        item.error = c.message;
        item.errorKind = c.kind;
        item.nextAt = this.pauseQueue(res.retryAfterMs);
        r.waiting++;
        r.offline = true;
        await this.persist();
        break;
      } else if (res.status === 401) {
        item.state = "queued";
        item.error = `HTTP ${res.status}: ${res.body?.detail ?? "will retry"}`;
        item.nextAt = this.now() + this.delay(item.attempts);
        r.waiting++;
      } else {
        item.state = "failed";
        item.error = `HTTP ${res.status}: ${res.body?.detail ?? "rejected"}`;
        r.failed++;
      }
      await this.persist();
    }
    return r;
  }
}

/** Sender for the engine API using fetch + multipart FormData. */
/** Upload progress of one file: bytes sent so far of the request total. */
export type SendProgressFn = (item: UploadItem, sent: number, total: number) => void;

/**
 * How long one upload may take before it is given up and retried. A fixed 2 minutes used to cut off a
 * 50 MB ASIAIR sub on any link slower than 0.42 MB/s, and the retry started from zero, forever. Now:
 * 2 minutes plus 10 s per MB (a floor of 0.1 MB/s).
 */
export function uploadTimeoutMs(bytes: number | undefined, base = 120000) {
  return base + Math.ceil((bytes ?? 0) / 100_000) * 1000;
}

/**
 * Sender for the engine API: one multipart POST per file. React Native streams the file part straight from
 * disk natively (no JS copy, no base64), which is faster on a phone than chunking it through JS.
 * Uses XMLHttpRequest where it exists (the app) so the banner can show real upload bytes and MB/s, and so a
 * stalled upload is cut off after 60 s without progress instead of a fixed total. fetch elsewhere (Node).
 */
export type NativeUpload = (o: {
  url: string; fileUri: string; fieldName: string; mimeType: string; fields: Record<string, string>;
  headers: Record<string, string>; signal?: AbortSignal; onProgress?: (sent: number, total: number) => void;
}) => Promise<{ status: number; body: string }>;

export type UploadErrorKind = "offline" | "server_unreachable" | "network" | "stalled" | "timeout" | "tls" | "cancelled" | "app_error" | "unknown";
export type ClassifiedUploadError = { kind: UploadErrorKind; message: string; retry: boolean; raw: string };

/** Turn a thrown upload error into a reason a person can act on (was always "offline: <text>"). */
export function classifyUploadError(e: unknown, online: boolean | null = null): ClassifiedUploadError {
  const raw = String((e as Error)?.message ?? e ?? "unknown error");
  const m = raw.toLowerCase();
  const out = (kind: UploadErrorKind, message: string, retry = true): ClassifiedUploadError => ({ kind, message, retry, raw });
  if (e instanceof UploadAppError || /unsupported formdata|formdatapart|is not a function|undefined is not|cannot read propert|not supported/.test(m)) {
    return out("app_error", `App error, not the network: ${raw}. Retrying will not help; please report it.`, false);
  }
  if (/cancel|abort/.test(m)) return out("cancelled", "Upload cancelled");
  if (/stalled/.test(m)) return out("stalled", `Upload stalled (${raw}); retrying`);
  if (/timeout|timed out|took too long/.test(m)) return out("timeout", `Upload timed out (${raw}); retrying`);
  if (/ssl|tls|certificate/.test(m)) return out("tls", `Secure connection to the server failed (${raw}); retrying`);
  if (/network|fetch failed|failed to fetch|request failed|err_|econn|enotfound|host|offline|internet/.test(m)) {
    if (online === false) return out("offline", "No internet on this phone (still on the ASIAIR Wi-Fi?). Uploads resume when it is back.");
    if (online === true) return out("server_unreachable", `The phone is online but the server did not answer (${raw}); retrying`);
    return out("network", `Network error reaching the server (${raw}); retrying`);
  }
  return out("unknown", `Upload failed: ${raw}; retrying`);
}

/** An HTTP answer that means "try again later": 5xx (incl. Cloudflare 52x), 408, 429. */
export function classifyHttpStatus(status: number, detail?: unknown): ClassifiedUploadError {
  const raw = `HTTP ${status}${detail ? `: ${String(detail).slice(0, 120)}` : ""}`;
  if (status === 429) return { kind: "server_unreachable", message: `The server is busy (${raw}); retrying`, retry: true, raw };
  if (status === 408) return { kind: "timeout", message: `The server timed out (${raw}); retrying`, retry: true, raw };
  return { kind: "server_unreachable", message: `The server is not answering (${raw}); retrying`, retry: true, raw };
}

/** A programming/build problem (not the network): retrying will not help, so the item fails with this text. */
export class UploadAppError extends Error {}

/** React Native's file part: {uri, name, type}. */
export function isUriPart(part: unknown): part is { uri: string; name?: string; type?: string } {
  return !!part && typeof part === "object" && typeof (part as any).uri === "string" && !(typeof Blob !== "undefined" && part instanceof Blob);
}

export function multipartFields(fields: Record<string, string>): FormData {
  const form = new FormData();
  for (const [key, value] of Object.entries(fields)) form.append(key, value);
  return form;
}

/** A browser File for a small web upload. Native {uri} parts stay on the sender below. */
export function browserFileForm(file: Blob, field = "file"): FormData {
  const form = new FormData();
  form.append(field, file);
  return form;
}

export function httpSender(opts: {
  baseUrl: () => Promise<string> | string;
  headers?: () => Promise<Record<string, string>> | Record<string, string>;
  filePart: (item: UploadItem) => Promise<any> | any;
  fetchImpl?: typeof fetch;
  timeoutMs?: number;
  onProgress?: SendProgressFn;
  stallMs?: number;
  /** Native multipart upload from a file URI (expo-file-system), used for a {uri} part when XHR is missing. */
  nativeUpload?: NativeUpload;
}): Sender {
  return async (item, signal) => {
    const base = String(await opts.baseUrl()).replace(/\/$/, "");
    const part = await opts.filePart(item);
    const native = isUriPart(part);
    const url0 = `${base}/api/stacks/${item.stackId}/subs`;
    const fields: Record<string, string> = { rig: item.rig, upload_id: item.id };
    if (item.rigId) fields.rig_id = String(item.rigId);
    if (item.jobId) fields.job_id = item.jobId; // the server refuses (409) files of a job cancelled/replaced on the phone
    if (item.frameType && item.frameType !== "light") fields.frame_type = item.frameType;
    // A {uri} file part is React Native's FormData extension. Expo replaces the global fetch with expo/fetch, which
    // rejects it ("Unsupported FormDataPart implementation"): a native file must go through RN's XMLHttpRequest
    // (streams from disk, upload progress) or expo-file-system's native multipart upload. NEVER fetch.
    if (native && (opts.fetchImpl || typeof XMLHttpRequest === "undefined")) {
      if (!opts.nativeUpload) throw new UploadAppError("this build cannot upload a file from disk (no XMLHttpRequest or native uploader)");
      if (signal?.aborted) throw new Error("cancelled");
      const r = await opts.nativeUpload({ url: url0, fileUri: part.uri, fieldName: "file", mimeType: part.type || "application/fits",
        fields, headers: { ...(await opts.headers?.()) }, signal, onProgress: (sent, total) => opts.onProgress?.(item, sent, total) });
      let body: any = {};
      try { body = r.body ? JSON.parse(r.body) : {}; } catch { body = { detail: String(r.body).slice(0, 200) }; }
      return { status: r.status, body };
    }
    const form = multipartFields(fields);
    // RN wants {uri,name,type}; Node/web want a Blob plus a filename.
    if (typeof Blob !== "undefined" && part instanceof Blob) form.append("file", part, item.filename);
    else form.append("file", part as any);
    const url = url0;
    const headers = { ...(await opts.headers?.()) };
    const parse = (status: number, text: string): SendResult => {
      let body: any = {};
      try { body = text ? JSON.parse(text) : {}; } catch { body = { detail: text.slice(0, 200) }; }
      return { status, body };
    };
    if (!opts.fetchImpl && typeof XMLHttpRequest !== "undefined") {
      return new Promise<SendResult>((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        const stallMs = opts.stallMs ?? 60000;
        let lastAt = Date.now();
        let uploaded = false;
        let settled = false;
        const finish = (fn: () => void) => { if (!settled) { settled = true; clearInterval(watch); fn(); } };
        // Cut off only a stalled send. Once every byte is up the server is stacking it: give it 10 minutes.
        const watch = setInterval(() => {
          const limit = uploaded ? 600000 : stallMs;
          if (Date.now() - lastAt > limit) { xhr.abort(); finish(() => reject(new Error(uploaded ? "server took too long to answer" : `upload stalled for ${Math.round(stallMs / 1000)} s`))); }
        }, 1000);
        if (signal?.aborted) return reject(new Error("cancelled"));
        signal?.addEventListener?.("abort", () => { xhr.abort(); finish(() => reject(new Error("cancelled"))); });
        xhr.open("POST", url);
        for (const [k, v] of Object.entries(headers)) xhr.setRequestHeader(k, v as string);
        if (xhr.upload) {
          xhr.upload.onprogress = (e: any) => { lastAt = Date.now(); opts.onProgress?.(item, e.loaded ?? 0, e.total || item.bytes || 0); };
          xhr.upload.onload = () => { uploaded = true; lastAt = Date.now(); };
        }
        xhr.onload = () => finish(() => resolve({ ...parse(xhr.status, xhr.responseText ?? ""), retryAfterMs: parseRetryAfter(xhr.getResponseHeader?.("Retry-After")) }));
        xhr.onerror = () => finish(() => reject(new Error("network error")));
        xhr.ontimeout = () => finish(() => reject(new Error("timeout")));
        xhr.onabort = () => finish(() => reject(new Error("aborted")));
        xhr.send(form as any);
      });
    }
    const ctrl = typeof AbortController !== "undefined" ? new AbortController() : undefined;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), opts.timeoutMs ?? uploadTimeoutMs(item.bytes)) : undefined;
    if (signal) { if (signal.aborted) ctrl?.abort(); else signal.addEventListener?.("abort", () => ctrl?.abort()); }
    try {
      if (native) throw new UploadAppError("refusing to send a {uri} file part through fetch"); // see above: never
      const res = await (opts.fetchImpl ?? fetch)(url, { method: "POST", headers, body: form, signal: ctrl?.signal });
      return { ...parse(res.status, await res.text()), retryAfterMs: parseRetryAfter(res.headers?.get?.("Retry-After")) };
    } finally {
      if (timer) clearTimeout(timer);
    }
  };
}

/**
 * Web only: POST one file as multipart "file" (the rig photo). Native never comes here: a native file goes through
 * expo-file-system's multipart upload (storage.ts nativeUpload), never fetch with a FormData {uri} part.
 */
export async function postFileWeb(url: string, file: Blob, filename: string, headers: Record<string, string>, fetchImpl: typeof fetch = fetch) {
  const form = new FormData();
  form.append("file", file, filename);
  const r = await fetchImpl(url, { method: "POST", body: form, headers, credentials: "omit" });
  return { status: r.status, body: await r.text() };
}
