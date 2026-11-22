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

/**
 * If `current` does not answer, switch to the configured server when that one answers our signature.
 * Returns the new server (already saved through `save`) or null. At most one attempt every `minGapMs`.
 */
export function recoverServer(current: string, save: (url: string) => Promise<void>,
                              opts: { f?: FetchLike; minGapMs?: number; now?: () => number; configUrl?: string; checkCurrent?: boolean;
                                      onEvent?: (stage: string, fields: Record<string, unknown>) => void } = {}): Promise<string | null> {
  const now = opts.now ?? Date.now;
  if (inflight) return inflight;
  if (now() - lastTry < (opts.minGapMs ?? 20000)) return Promise.resolve(null);
  lastTry = now();
  inflight = (async () => {
    const f = opts.f ?? (fetch as any);
    if (opts.checkCurrent && (await isOurServer(current, f))) return null;
    const next = await fetchConfiguredServer(opts.configUrl ?? CONFIG_URL, f);
    if (!next || next === current.replace(/\/$/, "")) return null;
    if (!(await isOurServer(next, f))) { opts.onEvent?.("server_config_unhealthy", { to: next }); return null; }
    await save(next);
    opts.onEvent?.("server_switched", { from: current, to: next, via: "config" });
    return next;
  })().finally(() => { inflight = null; });
  return inflight;
}

/** Tests. */
export function _resetRecover() { lastTry = 0; inflight = null; }
