// Stable server URL. The API lives behind a quick tunnel whose URL changes when the tunnel is recreated, and every
// installed build had that URL baked in. Now a build also bakes in CONFIG_URL, a small public JSON file
// ({"api": "https://..."}) that the box rewrites whenever the tunnel changes. On launch and whenever the server
// stops answering, the app reads it and switches, but only to an https URL whose /api/health answers our
// signature. The baked-in URL stays the last fallback.

export const CONFIG_URL = (process.env.EXPO_PUBLIC_CONFIG_URL ?? "").trim();

/**
 * Unified web (Nov 23 2026): when the Star Party backend itself serves the v5 web app, its index.html carries
 * `window.__STARPARTY_SAME_ORIGIN__ = true` (or <meta name="starparty-api" content="same-origin">). Then the API is
 * this page's own origin: no server field, no tunnel hopping, cookies + ?profile= tabs just work. The Mac launcher
 * (which serves the same app from 127.0.0.1 and bridges /smb-bridge + /local-smb) has no marker and keeps its
 * configured server.
 */
export function sameOriginServer(g: any = globalThis): string | null {
  const w = g?.window;
  const loc = w?.location;
  if (!loc || typeof loc.origin !== "string" || !/^https?:\/\//.test(loc.origin)) return null;
  let marked = w.__STARPARTY_SAME_ORIGIN__ === true;
  if (!marked) {
    try { marked = w.document?.querySelector?.('meta[name="starparty-api"]')?.getAttribute?.("content") === "same-origin"; } catch { marked = false; }
  }
  return marked ? loc.origin.replace(/\/+$/, "") : null;
}

/**
 * QA B1 (ff06f8f): the Mac launcher (mac-launcher/server.mjs) serves the same web app from 127.0.0.1 and injects
 * `window.__STARPARTY_MAC_LAUNCHER__ = { smbBridge: "same-origin", defaultServerUrl }` (+ a
 * <meta name="starparty-smb-bridge" content="same-origin">). Then ASIAIR -> Find uses the launcher's /smb-bridge and
 * a fresh profile starts on the launcher's server. The FastAPI-hosted web app has neither (no local SMB there).
 */
export type LauncherConfig = { smbBridge: "same-origin" | null; defaultServerUrl: string | null };
export function launcherConfig(g: any = globalThis): LauncherConfig | null {
  const w = g?.window;
  if (!w) return null;
  const raw = w.__STARPARTY_MAC_LAUNCHER__;
  let smb: "same-origin" | null = null;
  let def: string | null = null;
  if (raw && typeof raw === "object") {
    if (raw.smbBridge === "same-origin" || raw.smbBridge === true) smb = "same-origin";
    def = cleanHttpUrl(raw.defaultServerUrl);
  }
  if (!smb) {
    try {
      if (w.document?.querySelector?.('meta[name="starparty-smb-bridge"]')?.getAttribute?.("content") === "same-origin") smb = "same-origin";
    } catch { /* no DOM */ }
  }
  return smb || def ? { smbBridge: smb, defaultServerUrl: def } : null;
}

function cleanHttpUrl(raw: unknown): string | null {
  if (typeof raw !== "string" || !raw.trim() || raw.length > 200) return null;
  let u: URL;
  try { u = new URL(raw.trim()); } catch { return null; }
  if ((u.protocol !== "https:" && u.protocol !== "http:") || !u.hostname || u.username || u.password) return null;
  return `${u.protocol}//${u.host}${u.pathname.replace(/\/+$/, "")}`;
}

export const APP_SIGNATURE = "stacktogether";

type FetchLike = (url: string, init?: any) => Promise<{ ok: boolean; status: number; text: () => Promise<string>; headers?: { get?: (n: string) => string | null } }>;

/** Retry-After (seconds or an HTTP date) in ms, capped at 10 minutes; undefined when absent/garbage. */
export function parseRetryAfterHeader(v: string | null | undefined, now = Date.now()): number | undefined {
  if (!v) return undefined;
  const t = v.trim();
  if (/^\d+(\.\d+)?$/.test(t)) return Math.min(600000, Math.round(Number(t) * 1000));
  const d = Date.parse(t);
  return Number.isFinite(d) ? Math.min(600000, Math.max(0, d - now)) : undefined;
}

/** What a health check learned: ok = our server answered; retryAfterMs = the server (429/503) asked us to wait. */
export type ProbeResult = { ok: boolean; status?: number; retryAfterMs?: number };

export function validateConfig(raw: unknown): string | null {
  if (!raw || typeof raw !== "object") return null;
  const api = (raw as any).api;
  if (typeof api !== "string" || api.length > 200) return null;
  let u: URL;
  try { u = new URL(api.trim()); } catch { return null; }
  if (u.protocol !== "https:" || !u.hostname || u.username || u.password) return null;
  return `https://${u.host}${u.pathname.replace(/\/+$/, "")}`;
}

async function withTimeout<T>(p: (signal: AbortSignal | undefined) => Promise<T>, ms: number): Promise<T> {
  const ctrl = typeof AbortController !== "undefined" ? new AbortController() : undefined;
  const t = setTimeout(() => ctrl?.abort(), ms);
  try { return await p(ctrl?.signal); } finally { clearTimeout(t); }
}

/** GET `server`/api/health. ok when it answers {"ok": true, "service": "stacktogether"}; a 429/503 (or any answer)
 * carrying Retry-After reports it (QA 44e5528 bug 1: the queue probe lost it because this was a boolean). */
export async function probeServer(server: string, f: FetchLike = fetch as any, ms = 6000): Promise<ProbeResult> {
  try {
    return await withTimeout(async (signal) => {
      const r = await f(`${server.replace(/\/$/, "")}/api/health`, { signal });
      if (!r.ok) {
        const retryAfterMs = parseRetryAfterHeader(r.headers?.get?.("Retry-After"));
        return retryAfterMs === undefined ? { ok: false, status: r.status } : { ok: false, status: r.status, retryAfterMs };
      }
      const d = JSON.parse(await r.text());
      return { ok: d?.ok === true && d?.service === APP_SIGNATURE, status: r.status };
    }, ms);
  } catch {
    return { ok: false };
  }
}

/** True when `server`/api/health answers {"ok": true, "service": "stacktogether"}. */
export async function isOurServer(server: string, f: FetchLike = fetch as any, ms = 6000): Promise<boolean> {
  return (await probeServer(server, f, ms)).ok;
}

/** The server the config file names (validated), or null. */
export async function fetchConfiguredServer(url = CONFIG_URL, f: FetchLike = fetch as any, ms = 8000): Promise<string | null> {
  if (!url) return null;
  try {
    return await withTimeout(async (signal) => {
      const r = await f(`${url}${url.includes("?") ? "&" : "?"}t=${Date.now()}`, { signal }); // no custom headers: no CORS preflight on web
      if (!r.ok) return null;
      return validateConfig(JSON.parse(await r.text()));
    }, ms);
  } catch {
    return null;
  }
}

let lastTry = 0;
let inflight: Promise<string | null> | null = null;

// ---- When may the app leave its current server? (Nov 22 2026: an api restart of ~5-20 s made the app hop to
// another server and keep uploading there, where its token was not valid: 401 forever, calibration never landed.)
// "no_response": no HTTP answer at all (TLS EOF, refused, DNS gone, timeout). Behind an https tunnel that means the
// tunnel itself is gone (an api restart answers 502 through Cloudflare), so it is treated like a 530 (QA 263bb4b add-on:
// a dead quick tunnel now fails TLS instead of answering 530, and the app sat ~50 s silently on "connecting").
export type DownReason = "dead_tunnel" | "no_response" | "unreachable";
export const HOP_AFTER_MS = 45000; // an api restart is over well within this; a tunnel that moved is not
const downSince = new Map<string, number>();
const norm = (s: string) => s.replace(/\/+$/, "");

// ---- "Reconnecting…" (QA 263bb4b P3): while the app is waiting on a server that does not answer, screens say so.
export type ServerStatus = { reconnecting: boolean; server: string | null; since: number | null };
let status: ServerStatus = { reconnecting: false, server: null, since: null };
const statusListeners = new Set<() => void>();
export function serverStatus(): ServerStatus { return status; }
export function onServerStatus(l: () => void): () => void { statusListeners.add(l); return () => { statusListeners.delete(l); }; }
function setStatus(next: ServerStatus) {
  if (next.reconnecting === status.reconnecting && next.server === status.server) return;
  status = next;
  statusListeners.forEach((l) => { try { l(); } catch { /* a screen's listener never breaks the check */ } });
}
/** Show "Reconnecting…" now (a wait started before any probe finished). */
export function markReconnecting(server: string, now = Date.now()) { setStatus({ reconnecting: true, server: norm(server), since: status.since ?? now }); }

/** The server answered: forget any outage. */
export function markServerUp(server: string) {
  downSince.delete(norm(server));
  if (!status.server || status.server === norm(server) || !downSince.size) setStatus({ reconnecting: false, server: norm(server), since: null });
}
/** The server did not answer; returns how long it has been down (ms). */
export function markServerDown(server: string, now = Date.now()): number {
  const k = norm(server);
  if (!downSince.has(k)) downSince.set(k, now);
  setStatus({ reconnecting: true, server: k, since: downSince.get(k)! });
  return now - downSince.get(k)!;
}
/**
 * Leave `server` for another one? Never from a non-https server (a local/dev/QA api: it must never be swapped
 * for production), at once when Cloudflare says the tunnel itself is gone (530), otherwise only after it has been
 * unreachable for `sustainMs` (a restart or a Wi-Fi blip is not a reason to move the upload queue elsewhere).
 */
export function mayLeaveServer(server: string, reason: DownReason, now = Date.now(), sustainMs = HOP_AFTER_MS): boolean {
  if (!/^https:\/\//i.test(server.trim())) return false;
  if (reason === "dead_tunnel" || reason === "no_response") return true;
  const since = downSince.get(norm(server));
  return since !== undefined && now - since >= sustainMs;
}

/**
 * If `current` does not answer, switch to the configured server when that one answers our signature.
 * Returns the new server (already saved through `save`) or null. At most one attempt every `minGapMs`.
 */
export function recoverServer(current: string, save: (url: string) => Promise<void>,
                              opts: { f?: FetchLike; minGapMs?: number; now?: () => number; configUrl?: string; checkCurrent?: boolean;
                                      reason?: DownReason; sustainMs?: number;
                                      onEvent?: (stage: string, fields: Record<string, unknown>) => void } = {}): Promise<string | null> {
  const now = opts.now ?? Date.now;
  if (inflight) return inflight;
  if (now() - lastTry < (opts.minGapMs ?? 20000)) return Promise.resolve(null);
  lastTry = now();
  inflight = (async () => {
    const f = opts.f ?? (fetch as any);
    if (opts.checkCurrent && (await isOurServer(current, f))) { markServerUp(current); return null; }
    const downMs = markServerDown(current, now());
    if (!mayLeaveServer(current, opts.reason ?? "unreachable", now(), opts.sustainMs ?? HOP_AFTER_MS)) {
      opts.onEvent?.("server_hop_wait", { server: current, down_ms: downMs, reason: opts.reason ?? "unreachable" });
      return null;
    }
    const next = await fetchConfiguredServer(opts.configUrl ?? CONFIG_URL, f);
    if (!next || next === current.replace(/\/$/, "")) return null;
    if (!(await isOurServer(next, f))) { opts.onEvent?.("server_config_unhealthy", { to: next }); return null; }
    await save(next);
    downSince.delete(norm(current)); // the app has left it: its outage no longer shows as "Reconnecting…"
    markServerUp(next);
    opts.onEvent?.("server_switched", { from: current, to: next, via: "config", reason: opts.reason ?? "unreachable" });
    return next;
  })().finally(() => { inflight = null; });
  return inflight;
}

/** QA e8cd59c P3 + QA 263bb4b add-on: the launch check used sustainMs 0 and hopped on a single blip. Now: 530 or no HTTP answer at all (TLS EOF, refused, DNS) reads the config at once and moves when it names another server that answers; 530 (the tunnel itself is gone)
 * follows the config at once; any other failure is re-checked every `probeMs` and the app moves only once the server
 * has been down for the usual HOP_AFTER_MS (a restart or a Wi-Fi blip at launch keeps the server). */
export async function launchServerCheck(current: string, save: (url: string) => Promise<void>,
  opts: { f?: FetchLike; configUrl?: string; probeMs?: number; sustainMs?: number; now?: () => number;
          sleep?: (ms: number) => Promise<void>; onEvent?: (stage: string, fields: Record<string, unknown>) => void } = {}): Promise<string | null> {
  const f = opts.f ?? (fetch as any);
  const now = opts.now ?? Date.now;
  const sleep = opts.sleep ?? ((ms: number) => new Promise<void>((ok) => setTimeout(ok, ms)));
  const sustain = opts.sustainMs ?? HOP_AFTER_MS;
  const t0 = now();
  let configTriedAt = -Infinity;
  for (;;) {
    let code = 0;
    try {
      const r: { ok: boolean; status: number; text: () => Promise<string> } = await withTimeout((signal) => f(`${current.replace(/\/$/, "")}/api/health`, { signal }), 6000);
      code = r.status;
      if (r.ok) {
        const d = JSON.parse(await r.text());
        if (d?.ok === true && d?.service === APP_SIGNATURE) { markServerUp(current); return null; }
      }
    } catch { /* no answer at all: TLS EOF, refused, DNS, timeout */ }
    markServerDown(current, now());
    // 530 (Cloudflare: tunnel gone) or no HTTP answer at all: read the config NOW and move if it names another server
    // that answers. A real HTTP error (502/503 while the api restarts) moves only after `sustain` of outage.
    const reason: DownReason = code === 530 ? "dead_tunnel" : code === 0 ? "no_response" : "unreachable";
    const sustained = now() - t0 >= sustain;
    if ((reason !== "unreachable" && now() - configTriedAt >= (opts.probeMs ?? 10000)) || sustained) {
      configTriedAt = now();
      lastTry = 0;
      const next = await recoverServer(current, save, { f, configUrl: opts.configUrl, minGapMs: 0, now, reason: sustained ? "unreachable" : reason,
        sustainMs: Math.min(sustain, now() - t0), onEvent: opts.onEvent });
      if (next || sustained) return next; // moved, or the sustained check had its say (same as before)
      // config names this same server (or nothing healthy): keep probing it, the banner says "Reconnecting…"
    }
    opts.onEvent?.("server_hop_wait", { server: current, down_ms: now() - t0, at: "launch", reason });
    await sleep(opts.probeMs ?? 10000);
  }
}

/** Tests. */
export function _resetRecover() { lastTry = 0; inflight = null; downSince.clear(); status = { reconnecting: false, server: null, since: null }; }
