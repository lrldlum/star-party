// Stable server URL. The API lives behind a quick tunnel whose URL changes when the tunnel is recreated, and every
// installed build had that URL baked in. Now a build also bakes in CONFIG_URL, a small public JSON file
// ({"api": "https://..."}) that the box rewrites whenever the tunnel changes. On launch and whenever the server
// stops answering, the app reads it and switches, but only to an https URL whose /api/health answers our
// signature. The baked-in URL stays the last fallback.

export const CONFIG_URL = (process.env.EXPO_PUBLIC_CONFIG_URL ?? "").trim();
export const APP_SIGNATURE = "stacktogether";

type FetchLike = (url: string, init?: any) => Promise<{ ok: boolean; status: number; text: () => Promise<string> }>;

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

/** True when `server`/api/health answers {"ok": true, "service": "stacktogether"}. */
export async function isOurServer(server: string, f: FetchLike = fetch as any, ms = 6000): Promise<boolean> {
  try {
    return await withTimeout(async (signal) => {
      const r = await f(`${server.replace(/\/$/, "")}/api/health`, { signal });
      if (!r.ok) return false;
      const d = JSON.parse(await r.text());
      return d?.ok === true && d?.service === APP_SIGNATURE;
    }, ms);
  } catch {
    return false;
  }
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
export type DownReason = "dead_tunnel" | "unreachable";
export const HOP_AFTER_MS = 45000; // an api restart is over well within this; a tunnel that moved is not
const downSince = new Map<string, number>();
const norm = (s: string) => s.replace(/\/+$/, "");

/** The server answered: forget any outage. */
export function markServerUp(server: string) { downSince.delete(norm(server)); }
/** The server did not answer; returns how long it has been down (ms). */
export function markServerDown(server: string, now = Date.now()): number {
  const k = norm(server);
  if (!downSince.has(k)) downSince.set(k, now);
  return now - downSince.get(k)!;
}
/**
 * Leave `server` for another one? Never from a non-https server (a local/dev/QA api: it must never be swapped
 * for production), at once when Cloudflare says the tunnel itself is gone (530), otherwise only after it has been
 * unreachable for `sustainMs` (a restart or a Wi-Fi blip is not a reason to move the upload queue elsewhere).
 */
export function mayLeaveServer(server: string, reason: DownReason, now = Date.now(), sustainMs = HOP_AFTER_MS): boolean {
  if (!/^https:\/\//i.test(server.trim())) return false;
  if (reason === "dead_tunnel") return true;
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
    opts.onEvent?.("server_switched", { from: current, to: next, via: "config" });
    return next;
  })().finally(() => { inflight = null; });
  return inflight;
}

/** QA e8cd59c P3: the launch check used sustainMs 0 and hopped on a single blip. Now: 530 (the tunnel itself is gone)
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
  for (;;) {
    let status = 0;
    try {
      const r: { ok: boolean; status: number; text: () => Promise<string> } = await withTimeout((signal) => f(`${current.replace(/\/$/, "")}/api/health`, { signal }), 6000);
      status = r.status;
      if (r.ok) {
        const d = JSON.parse(await r.text());
        if (d?.ok === true && d?.service === APP_SIGNATURE) { markServerUp(current); return null; }
      }
    } catch { /* no answer */ }
    const dead = status === 530;
    markServerDown(current, now());
    if (dead || now() - t0 >= sustain) {
      lastTry = 0;
      return recoverServer(current, save, { f, configUrl: opts.configUrl, minGapMs: 0, now, reason: dead ? "dead_tunnel" : "unreachable",
        sustainMs: Math.min(sustain, now() - t0), onEvent: opts.onEvent });
    }
    opts.onEvent?.("server_hop_wait", { server: current, down_ms: now() - t0, at: "launch" });
    await sleep(opts.probeMs ?? 10000);
  }
}

/** Tests. */
export function _resetRecover() { lastTry = 0; inflight = null; downSince.clear(); }
