import { Platform } from "react-native";
import { sha256Hex } from "./sha256";
import { clearWebTokenPersistence, fileKV, secureKV, setWebTokenPersistence } from "./storage/backends";
import { createRobustStore } from "./storage/robustStore";
import { configureDiag, diag } from "./diag";
import { type DownReason, launcherConfig, markServerDown, markServerUp, mayLeaveServer, recoverServer, sameOriginServer } from "./serverConfig";
import { withAbortTimeout } from "./startupTimeout";
import { webProfileName } from "./storage/webProfile";

/** Star Party's permanent public address (named Cloudflare Tunnel, Nov 24 2026). */
export const PERMANENT_SERVER = "https://app.polaroystarparty.com";

const TOKEN_KEY = "st_token";
const SERVER_KEY = "st_server";

export function defaultServer() {
  if (Platform.OS === "web") {
    const same = sameOriginServer();
    if (same) return same;
    // QA B1: served by the Mac launcher: its configured / discovered Star Party server (never 127.0.0.1:8741)
    const fromLauncher = launcherConfig()?.defaultServerUrl;
    if (fromLauncher) return fromLauncher;
  }
  const fromEnv = process.env.EXPO_PUBLIC_API_URL?.replace(/\/$/, "");
  if (fromEnv) return fromEnv;
  // QA d8683d1 P3-1: the local dev server is a dev-build fallback only; release bundles never carry it (Metro inlines
  // __DEV__ = false and drops this line). A release build without EXPO_PUBLIC_API_URL uses the permanent address.
  if (typeof __DEV__ !== "undefined" && __DEV__) return Platform.OS === "android" ? "http://10.0.2.2:8741" : "http://127.0.0.1:8741";
  return PERMANENT_SERVER;
}

// Memory cache -> SecureStore (keychain) -> documents-folder file. Never throws, so a keychain hiccup
// can't sign anyone out or turn a successful login into an error.
const store = createRobustStore(secureKV, fileKV, (msg) => {
  if ((globalThis as any).__DEV__) console.warn(`[storage] ${msg}`);
});

async function read(key: string) {
  return store.read(key);
}

async function write(key: string, value: string | null) {
  await store.write(key, value);
}

const PAIRED_KEY = "st_asiair_paired";
/** The ASIAIR paired to this member (host it was found at). Masters are only ever sent to this one. */
export async function getPairedAsiair() {
  return read(PAIRED_KEY);
}
export async function setPairedAsiair(host: string | null) {
  await write(PAIRED_KEY, host);
}

const DRIVE_KEY = "st_asiair_drive";
const FOLDER_KEY = "st_asiair_folder";
const SEEN_KEY = "st_asiair_seen";
export async function getAsiairDrive() { return read(DRIVE_KEY); }
export async function setAsiairDrive(name: string | null) { await write(DRIVE_KEY, name); }
export async function getAsiairFolder() { return read(FOLDER_KEY); }
export async function setAsiairFolder(name: string | null) { await write(FOLDER_KEY, name); }
export async function getAsiairSeen(): Promise<string[]> {
  const raw = await read(SEEN_KEY);
  if (!raw) return [];
  try {
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.map(String) : [];
  } catch { return []; }
}
export async function setAsiairSeen(keys: string[]) {
  await write(SEEN_KEY, JSON.stringify(keys.slice(-500)));
}

let lastTokenRead = "";
export async function getToken() {
  const t = await read(TOKEN_KEY);
  // Telemetry: which layer answered (memory/secure/file/none), only when it changes. Never the value.
  const layer = store.lastRead(TOKEN_KEY) ?? "none";
  if (layer !== lastTokenRead && layer !== "memory") diag("token_read", { layer, present: !!t });
  lastTokenRead = layer;
  return t;
}
export async function setToken(token: string | null) {
  await write(TOKEN_KEY, token);
  diag(token ? "token_stored" : "token_cleared", { layer: store.lastWrite(TOKEN_KEY) ?? "unknown" });
}

/** Web only: remember=false keeps the token in sessionStorage so closing the browser signs out. Call before setToken. */
export function setTokenPersistence(remember: boolean) {
  if (Platform.OS !== "web") return;
  try { setWebTokenPersistence(remember); } catch { /* private mode */ }
}

/** Web only: drop the sessionStorage token and the session-only marker (sign out). */
export function clearTokenPersistence() {
  if (Platform.OS !== "web") return;
  try { clearWebTokenPersistence(); } catch { /* private mode */ }
}

const INSTALL_KEY = "st_install_id";
let installId: string | null = null;
async function getInstallId() {
  if (installId) return installId;
  installId = (await read(INSTALL_KEY)) || `i-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
  await write(INSTALL_KEY, installId);
  return installId;
}
configureDiag({ server: () => getServer(), token: () => read(TOKEN_KEY), installId: getInstallId });
export async function getServer() {
  // Served by the Star Party backend itself: the API is always this page's origin (a saved tunnel URL is ignored).
  if (Platform.OS === "web") {
    const same = sameOriginServer();
    if (same) return same;
  }
  return (await read(SERVER_KEY)) || defaultServer();
}
/** True when the web app is served by the Star Party backend (no server field needed). */
export function isSameOriginWeb() {
  return Platform.OS === "web" && !!sameOriginServer();
}
export async function setServer(url: string) {
  await write(SERVER_KEY, url.replace(/\/$/, ""));
}

/** QA B3: a `?profile=` tab is Bearer-only, so it cannot pick up another tab's `st_session` cookie.
 * A host-served guest (same origin, no profile tag) is the opposite: the redeem cookie is the session. */
export function fetchCredentials(): { credentials?: RequestCredentials } {
  if (Platform.OS !== "web") return {};
  if (isSameOriginWeb() && !webProfileName()) return { credentials: "include" };
  return { credentials: "omit" };
}
export const FETCH_CREDENTIALS: { credentials?: RequestCredentials } = Platform.OS === "web" ? { credentials: "omit" } : {};

export class ApiError extends Error {
  status: number;
  /** The bearer token this request carried (null if none): lets a 401 handler tell a rejected token from a race. */
  sentToken: string | null;
  constructor(status: number, message: string, sentToken: string | null = null) {
    super(message);
    this.status = status;
    this.sentToken = sentToken;
  }
}

/** Cloudflare's answers for a tunnel that no longer exists or has no origin (530/52x, HTML 404). */
function isDeadTunnel(response: Response) {
  if (response.status >= 520 && response.status <= 530) return true;
  if (response.status === 502 || response.status === 503 || response.status === 504) return true;
  return response.status === 404 && !(response.headers.get("content-type") || "").includes("json");
}

export type ApiCallOptions = RequestInit & { timeoutMs?: number; recover?: boolean };

export async function api(path: string, options: ApiCallOptions = {}) {
  const { timeoutMs, recover = true, ...fetchOptions } = options;
  const server = await getServer();
  const token = await getToken();
  const headers = new Headers(fetchOptions.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (fetchOptions.body && !(fetchOptions.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  let response: Response | null = null;
  let firstErr: unknown = null;
  try {
    response = timeoutMs && timeoutMs > 0
      ? await withAbortTimeout((signal) => fetch(server + path, { ...fetchOptions, ...fetchCredentials(), headers, signal }), timeoutMs)
      : await fetch(server + path, { ...fetchOptions, ...fetchCredentials(), headers });
  } catch (err) {
    firstErr = err;
  }
  if ((!response || isDeadTunnel(response)) && isSameOriginWeb()) {
    // Served by this backend: there is no other server to move to. Show "Reconnecting…" and let the caller retry.
    markServerDown(server);
    if (!response) throw firstErr ?? new TypeError("server unreachable");
  } else if ((!response || isDeadTunnel(response)) && recover === false) {
    markServerDown(server);
    if (!response) throw firstErr ?? new TypeError("server unreachable");
    throw new TypeError("server unreachable");
  } else if (!response || isDeadTunnel(response)) {
    // The server is gone (usually a quick tunnel that was recreated under a new URL). First the stable config file
    // (serverConfig.ts: validated https URL whose /api/health answers our signature), then this build's default.
    // 530 = Cloudflare says this tunnel no longer exists (it moved): look elsewhere now. Anything else (refused,
    // 502 while the api restarts, Wi-Fi blip) only after HOP_AFTER_MS of outage: never move mid-restart.
    // QA 263bb4b add-on: no HTTP answer at all (TLS EOF from a dead quick tunnel, DNS gone) reads the config at once too.
    const reason: DownReason = !response ? "no_response" : response.status === 530 ? "dead_tunnel" : "unreachable";
    const next = await recoverServer(server, setServer, { reason, onEvent: (stage, f) => diag(stage, f) }).catch(() => null);
    const fallback = defaultServer();
    const alt = next ?? (server !== fallback && mayLeaveServer(server, reason) ? fallback : null);
    if (alt) {
      try {
        const r2 = timeoutMs && timeoutMs > 0
          ? await withAbortTimeout((signal) => fetch(alt + path, { ...fetchOptions, ...fetchCredentials(), headers, signal }), timeoutMs)
          : await fetch(alt + path, { ...fetchOptions, ...fetchCredentials(), headers });
        if (!isDeadTunnel(r2)) {
          if (!next) await setServer(alt);
          response = r2;
        } else if (!response) response = r2;
      } catch (err) {
        if (!response) throw firstErr ?? err;
      }
    }
    if (!response) throw firstErr ?? new TypeError("server unreachable");
  }
  if (!isDeadTunnel(response)) markServerUp(server);
  const text = await response.text();
  let payload: any = {};
  try {
    payload = text ? JSON.parse(text) : {};
  } catch {
    if (response.ok) throw new ApiError(response.status, "The server sent something unexpected.", token ?? null);
  }
  const route = path.split("?")[0];
  if (response.ok && /^\/api\/auth\/(login|signup)$/.test(route)) diag("login_ok", { route });
  if (!response.ok) {
    const detail = typeof payload.detail === "string" ? payload.detail : `Request failed (${response.status})`;
    if (response.status === 401) diag("http_401", { route, tokenSent: !!token, detail });
    else if (response.status >= 400) diag("error", { where: "api", route, status: response.status, error: detail });
    throw new ApiError(response.status, detail, token ?? null);
  }
  return payload;
}

export async function uploadFits(filename: string, bytes: Uint8Array) {
  // Always the resumable raw-bytes protocol: a multipart FormData body through Expo's fetch is not supported on
  // native (and Hermes has no crypto.subtle, which used to send it down that path).
  const digest = await sha256Hex(bytes);
  const started = await api("/api/uploads", {
    method: "POST",
    body: JSON.stringify({ filename, size: bytes.byteLength, sha256: digest }),
  });
  if (started.deduped) return started;
  let offset = started.offset || 0;
  while (offset < bytes.byteLength) {
    const chunk = bytes.slice(offset, offset + 512 * 1024);
    const server = await getServer();
    const token = await getToken();
    const response = await fetch(`${server}/api/uploads/${started.id}`, {
      ...fetchCredentials(),
      method: "PUT",
      headers: { Authorization: `Bearer ${token}`, "Upload-Offset": String(offset) },
      body: chunk,
    });
    if (!response.ok) throw new ApiError(response.status, "Upload interrupted. It will retry.");
    const body = await response.json();
    offset = body.offset;
  }
  return api(`/api/uploads/${started.id}/complete`, { method: "POST" });
}

