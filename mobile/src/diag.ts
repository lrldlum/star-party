// On-device telemetry: batched, fire-and-forget events to POST /api/diag/events so we can see what a real
// phone did (ASIAIR reads, uploads, auth) without asking the user. Never blocks, never throws, and never
// carries a token value: only which storage layer held it and whether one was sent.

export type DiagEvent = { ts: string; stage: string; build: string; platform: string; jobId?: string; [k: string]: unknown };

type Providers = {
  server: () => Promise<string> | string;
  /** The bearer token for the request header only; never put into an event. */
  token: () => Promise<string | null> | string | null;
  installId: () => Promise<string> | string;
};

let providers: Providers | null = null;
let buf: DiagEvent[] = [];
let timer: ReturnType<typeof setTimeout> | null = null;
let sending = false;
const MAX_BUF = 500;
const BATCH = 50;
const SECRET_KEYS = /token|authorization|password|secret|jwt|bearer/i;

function build(): string {
  try {
    // eslint-disable-next-line @typescript-eslint/no-var-requires
    const C = require("expo-constants").default;
    const v = C?.expoConfig?.version ?? "?";
    const n = C?.nativeBuildVersion ?? C?.expoConfig?.ios?.buildNumber ?? "";
    return `${v}${n ? `(${n})` : ""}${process.env.EXPO_PUBLIC_GIT_SHA ? `@${process.env.EXPO_PUBLIC_GIT_SHA}` : ""}`;
  } catch {
    return "unknown";
  }
}
const BUILD = build();
function platform(): string {
  try {
    // eslint-disable-next-line @typescript-eslint/no-var-requires
    const { Platform } = require("react-native");
    return `${Platform.OS}${Platform.Version ? ` ${Platform.Version}` : ""}`;
  } catch {
    return "node";
  }
}
const PLATFORM = platform();

export function configureDiag(p: Providers) {
  providers = p;
  schedule(2000);
}

/** Strip anything that could be a secret, and long strings. */
export function scrub(fields: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(fields)) {
    if (v === undefined) continue;
    if (SECRET_KEYS.test(k) && !/^token(Sent|Layer|Present)$/.test(k) && !/^(tokenSent|layer)$/.test(k)) continue;
    if (typeof v === "string") out[k] = v.replace(/(Bearer\s+|token=)[A-Za-z0-9._~+/=-]+/gi, "$1[redacted]").replace(/eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+/g, "[jwt]").slice(0, 500);
    else out[k] = v;
  }
  return out;
}

export function diag(stage: string, fields: Record<string, unknown> = {}) {
  try {
    const e = { ...scrub(fields), ts: new Date().toISOString(), stage, build: BUILD, platform: PLATFORM } as DiagEvent;
    buf.push(e);
    if (buf.length > MAX_BUF) buf = buf.slice(-MAX_BUF);
    schedule(stage === "error" ? 500 : 3000);
  } catch {
    /* telemetry must never break the app */
  }
}

function schedule(ms: number) {
  if (timer) return;
  timer = setTimeout(() => { timer = null; void flush(); }, ms);
}

const MAX_BATCH_BYTES = 60 * 1024;
/** The last size that got through. A 413 lowers it; the next flush starts there instead of at 60 KiB. */
let stickyBytes = MAX_BATCH_BYTES;

/** UTF-8 size. String length under-counts emoji and CJK, and the server counts bytes. */
export function utf8Bytes(text: string): number {
  if (typeof TextEncoder !== "undefined") return new TextEncoder().encode(text).length;
  return unescape(encodeURIComponent(text)).length;
}

function fitBatch(events: DiagEvent[], install: string): DiagEvent[] {
  const batch: DiagEvent[] = [];
  for (const event of events) {
    const body = JSON.stringify({ install_id: install, events: batch.concat([event]) });
    if (batch.length > 0 && utf8Bytes(body) > stickyBytes) break;
    batch.push(event);
  }
  return batch;
}

/** Send what is buffered. Exported for tests; the app never awaits it. */
export async function flush(fetchImpl: typeof fetch = fetch): Promise<number> {
  if (sending || !providers || !buf.length) return 0;
  sending = true;
  try {
    const base = String(await providers.server()).replace(/\/$/, "");
    const token = await providers.token();
    const install = await providers.installId();
    // The unsigned tunnel cap is 64 KiB. Split by UTF-8 bytes, not JS string length.
    let batch = fitBatch(buf.slice(0, BATCH), install);
    if (!batch.length) return 0;
    const ctrl = typeof AbortController !== "undefined" ? new AbortController() : undefined;
    const t = ctrl ? setTimeout(() => ctrl.abort(), 15000) : undefined;
    try {
      for (;;) {
        const res = await fetchImpl(`${base}/api/diag/events`, {
          method: "POST",
          headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
          body: JSON.stringify({ install_id: install, events: batch }),
          signal: ctrl?.signal,
        });
        // A 413 means this batch is still too big. Halve it and try again; do not drop it.
        if (res.status === 413 && batch.length > 1) {
          const sentBytes = utf8Bytes(JSON.stringify({ install_id: install, events: batch }));
          stickyBytes = Math.max(1024, Math.floor(Math.min(stickyBytes, sentBytes) / 2));
          const halved = Math.max(1, Math.floor(batch.length / 2));
          batch = fitBatch(buf.slice(0, BATCH), install).slice(0, halved);
          continue;
        }
        // Sent (or refused for good): drop the batch. 429/5xx: keep it and try later.
        if (res.status < 500 && res.status !== 429) buf = buf.slice(batch.length);
        return batch.length;
      }
    } finally {
      if (t) clearTimeout(t);
    }
  } catch {
    return 0; // offline (e.g. on the ASIAIR hotspot): keep buffering
  } finally {
    sending = false;
    if (buf.length) schedule(buf.length >= BATCH ? 1000 : 10000);
  }
}

/** Tests only. */
export function _diagBuffer() { return buf; }
export function _resetDiag() {
  buf = [];
  providers = null;
  if (timer) clearTimeout(timer);
  timer = null;
  sending = false;
  stickyBytes = MAX_BATCH_BYTES;
}
