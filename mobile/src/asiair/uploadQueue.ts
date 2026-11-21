// Offline-first upload queue: subs copied off the ASIAIR wait here until the
// phone can reach StackTogether again, then go to the party stack through the
// engine's existing API (POST /api/stacks/{id}/subs, multipart file + rig).

export type UploadState = "queued" | "uploading" | "done" | "failed";
export type UploadItem = {
  id: string;
  sourceKey: string;
  localPath: string;
  filename: string;
  stackId: string;
  rig: string;
  /** light (default) or a calibration type; sent as frame_type so the server files it correctly. */
  frameType?: "light" | "flat" | "dark" | "bias";
  /** The wizard upload this item belongs to (for the progress banner). */
  jobId?: string;
  state: UploadState;
  attempts: number;
  nextAt: number;
  addedAt: number;
  error?: string;
  subId?: string;
  subStatus?: string;
};

export interface QueueStore {
  load(): Promise<UploadItem[]>;
  save(items: UploadItem[]): Promise<void>;
}

export type SendResult = { status: number; body: any };
/** Throws on a network failure (offline); resolves with any HTTP answer. */
export type Sender = (item: UploadItem) => Promise<SendResult>;

export type QueueOptions = {
  baseDelayMs?: number;
  maxDelayMs?: number;
  now?: () => number;
  join?: (stackId: string) => Promise<void>;
  onChange?: (items: UploadItem[]) => void;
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

  constructor(store: QueueStore, send: Sender, opts: QueueOptions = {}) {
    this.store = store;
    this.send = send;
    this.o = opts;
  }

  private now() { return this.o.now ? this.o.now() : Date.now(); }

  async init() {
    this.items = await this.store.load();
    // An upload cut off by the app closing goes back in line.
    for (const i of this.items) if (i.state === "uploading") i.state = "queued";
    await this.persist();
  }

  private async persist() {
    await this.store.save(this.items);
    this.o.onChange?.(this.items.map((i) => ({ ...i })));
  }

  async enqueue(x: { sourceKey: string; localPath: string; filename: string; stackId: string; rig?: string; frameType?: UploadItem["frameType"]; jobId?: string }) {
    const dup = this.items.find((i) => i.sourceKey === x.sourceKey && i.stackId === x.stackId && i.state !== "failed");
    if (dup) return dup;
    const item: UploadItem = {
      id: `${this.now().toString(36)}-${(seq++).toString(36)}`,
      sourceKey: x.sourceKey,
      localPath: x.localPath,
      filename: x.filename,
      stackId: x.stackId,
      rig: x.rig ?? "asiair",
      ...(x.frameType && x.frameType !== "light" ? { frameType: x.frameType } : {}),
      ...(x.jobId ? { jobId: x.jobId } : {}),
      state: "queued",
      attempts: 0,
      nextAt: 0,
      addedAt: this.now(),
    };
    this.items.push(item);
    await this.persist();
    return item;
  }

  stats() {
    const c = { queued: 0, uploading: 0, done: 0, failed: 0 };
    for (const i of this.items) c[i.state]++;
    return c;
  }

  private delay(attempts: number) {
    const base = this.o.baseDelayMs ?? 2000;
    return Math.min(this.o.maxDelayMs ?? 120000, base * 2 ** Math.max(0, attempts - 1));
  }

  /** Retry everything now (e.g. the phone just got internet back). */
  async wake() {
    for (const i of this.items) if (i.state === "queued") i.nextAt = 0;
    return this.pump();
  }

  /** Send due items one at a time. Stops at the first sign of being offline. */
  pump(): Promise<PumpReport> {
    if (!this.pumping) this.pumping = this.run().finally(() => { this.pumping = null; });
    return this.pumping;
  }

  async retryFailed() {
    for (const i of this.items) if (i.state === "failed") { i.state = "queued"; i.nextAt = 0; i.error = undefined; }
    await this.persist();
  }

  private async run(): Promise<PumpReport> {
    const r: PumpReport = { uploaded: 0, failed: 0, offline: false, waiting: 0 };
    for (const item of this.items) {
      if (item.state !== "queued") continue;
      if (item.nextAt > this.now()) { r.waiting++; continue; }
      item.state = "uploading";
      item.attempts++;
      await this.persist();
      let res: SendResult;
      try {
        res = await this.send(item);
        if (res.status === 403 && /join/i.test(String(res.body?.detail ?? "")) && this.o.join) {
          await this.o.join(item.stackId);
          res = await this.send(item);
        }
      } catch (e) {
        item.state = "queued";
        item.error = `offline: ${(e as Error).message}`;
        item.nextAt = this.now() + this.delay(item.attempts);
        r.offline = true;
        await this.persist();
        break; // no point trying the rest right now
      }
      if (res.status >= 200 && res.status < 300) {
        item.state = "done";
        item.error = undefined;
        item.subId = res.body?.sub?.id ?? res.body?.sub?.sub_id;
        item.subStatus = res.body?.sub?.status;
        r.uploaded++;
      } else if (res.status === 401 || res.status === 408 || res.status === 429 || res.status >= 500) {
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
export function httpSender(opts: {
  baseUrl: () => Promise<string> | string;
  headers?: () => Promise<Record<string, string>> | Record<string, string>;
  filePart: (item: UploadItem) => Promise<any> | any;
  fetchImpl?: typeof fetch;
  timeoutMs?: number;
}): Sender {
  return async (item) => {
    const base = String(await opts.baseUrl()).replace(/\/$/, "");
    const form = new FormData();
    const part = await opts.filePart(item);
    // RN wants {uri,name,type}; Node/web want a Blob plus a filename.
    if (typeof Blob !== "undefined" && part instanceof Blob) form.append("file", part, item.filename);
    else form.append("file", part as any);
    form.append("rig", item.rig);
    if (item.frameType && item.frameType !== "light") form.append("frame_type", item.frameType);
    const ctrl = typeof AbortController !== "undefined" ? new AbortController() : undefined;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), opts.timeoutMs ?? 120000) : undefined;
    try {
      const res = await (opts.fetchImpl ?? fetch)(`${base}/api/stacks/${item.stackId}/subs`, {
        method: "POST",
        headers: { ...(await opts.headers?.()) },
        body: form,
        signal: ctrl?.signal,
      });
      const text = await res.text();
      let body: any = {};
      try { body = text ? JSON.parse(text) : {}; } catch { body = { detail: text.slice(0, 200) }; }
      return { status: res.status, body };
    } finally {
      if (timer) clearTimeout(timer);
    }
  };
}
