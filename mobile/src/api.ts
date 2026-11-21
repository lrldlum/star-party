import { Platform } from "react-native";
import { fileKV, secureKV } from "./storage/backends";
import { createRobustStore } from "./storage/robustStore";
import { configureDiag, diag } from "./diag";

const TOKEN_KEY = "st_token";
const SERVER_KEY = "st_server";

export function defaultServer() {
  const fromEnv = process.env.EXPO_PUBLIC_API_URL?.replace(/\/$/, "");
  if (fromEnv) return fromEnv;
  return Platform.OS === "android" ? "http://10.0.2.2:8741" : "http://127.0.0.1:8741";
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
  return (await read(SERVER_KEY)) || defaultServer();
}
export async function setServer(url: string) {
  await write(SERVER_KEY, url.replace(/\/$/, ""));
}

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

export async function api(path: string, options: RequestInit = {}) {
  const server = await getServer();
  const token = await getToken();
  const headers = new Headers(options.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  let response: Response;
  try {
    response = await fetch(server + path, { ...options, headers });
    if (isDeadTunnel(response) && server !== defaultServer()) throw new TypeError("server unreachable");
  } catch (err) {
    // A saved server (often an old quick-tunnel URL) is gone: fall back to this build's default and keep it if it answers.
    const fallback = defaultServer();
    if (server === fallback) throw err;
    response = await fetch(fallback + path, { ...options, headers });
    if (!isDeadTunnel(response)) await setServer(fallback);
  }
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
  if (!globalThis.crypto?.subtle) {
    const form = new FormData();
    form.append("file", new Blob([bytes as BlobPart], { type: "application/fits" }), filename);
    return api("/api/uploads/file", { method: "POST", body: form });
  }
  const digest = await sha256(bytes);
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

async function sha256(bytes: Uint8Array) {
  const digest = await crypto.subtle.digest("SHA-256", bytes as BufferSource);
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}
