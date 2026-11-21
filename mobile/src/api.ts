import { Platform } from "react-native";
import { fileKV, secureKV } from "./storage/backends";
import { createRobustStore } from "./storage/robustStore";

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

export async function getToken() {
  return read(TOKEN_KEY);
}
export async function setToken(token: string | null) {
  await write(TOKEN_KEY, token);
}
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
  if (!response.ok) {
    const detail = typeof payload.detail === "string" ? payload.detail : `Request failed (${response.status})`;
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
