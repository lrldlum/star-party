#!/usr/bin/env node
// Star Party Mac Launcher: zero third-party dependencies (Node.js >= 18 stdlib only).
// Serves the pre-built Star Party web app (dist/), a Multi-User Launcher Hub (/launcher.html), macOS LAN/Bonjour
// ASIAIR discovery (/api/mac-discover) and a localhost-only RFC 6455 WebSocket-to-TCP SMB bridge (/smb-bridge).
//
// QA v5 ff06f8f fixes:
//  B1  index.html carries window.__STARPARTY_MAC_LAUNCHER__ = { smbBridge: "same-origin", defaultServerUrl } so the
//      app's ASIAIR -> Find uses this launcher's /smb-bridge with zero setup, and the app starts on a live server:
//      STARPARTY_SERVER_URL env > --server URL (saved to server-url.txt) > server-url.txt > the app's stable
//      server config file (the same EXPO_PUBLIC_CONFIG_URL the iPhone app reads) > none (the app asks).
//  B2  a malformed URL (/%E0%A4%A) answers 400 and never crashes the process; every handler is guarded.
//  B6  /smb-bridge requires a local Origin for this port; targets must be canonical dotted-quad IPv4 or a hostname
//      whose EVERY resolved address is RFC 1918 (10/8, 172.16/12, 192.168/16); link-local 169.254/16, loopback,
//      0/8, IPv6, public IPs, octal/hex/integer IPv4 are refused, and the bridge dials the vetted address.

import http from "node:http";
import net from "node:net";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import os from "node:os";
import dns from "node:dns/promises";
import { execFile } from "node:child_process";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11";
// The iPhone app's stable server pointer (mobile/eas.json EXPO_PUBLIC_CONFIG_URL): {"api": "https://..."}.
export const DEFAULT_CONFIG_URL = "https://raw.githubusercontent.com/lrldlum/starparty-config/main/server.json";
export const SERVER_URL_FILE = path.join(__dirname, "server-url.txt");

const EXTRA_ALLOW = new Set(
  (process.env.SMB_ALLOW || "")
    .split(",")
    .map((s) => s.trim().toLowerCase())
    .filter(Boolean),
);

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".mjs": "application/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".webp": "image/webp",
  ".svg": "image/svg+xml",
  ".ico": "image/x-icon",
  ".ttf": "font/ttf",
  ".woff2": "font/woff2",
};

// ---- Server URL (B1) ----
/** An http(s) origin + path with no credentials, or null. */
export function cleanServerUrl(raw) {
  if (typeof raw !== "string") return null;
  const t = raw.trim();
  if (!t || t.length > 200) return null;
  let u;
  try { u = new URL(t); } catch { return null; }
  if ((u.protocol !== "https:" && u.protocol !== "http:") || !u.hostname || u.username || u.password) return null;
  return `${u.protocol}//${u.host}${u.pathname.replace(/\/+$/, "")}`;
}

function readServerUrlFile(file = SERVER_URL_FILE) {
  try { return cleanServerUrl(fs.readFileSync(file, "utf8").split(/\r?\n/)[0] || ""); } catch { return null; }
}

export function saveServerUrl(url, file = SERVER_URL_FILE) {
  const clean = cleanServerUrl(url);
  if (!clean) throw new Error(`not an http(s) URL: ${url}`);
  fs.writeFileSync(file, clean + "\n");
  return clean;
}

/** {"api": "https://..."} from the stable config file (https only, like the app's validateConfig). */
export async function fetchConfigServer(configUrl, timeoutMs = 4000) {
  if (!configUrl || configUrl === "off") return null;
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const r = await fetch(configUrl, { signal: ctrl.signal, headers: { "Cache-Control": "no-cache" } });
    if (!r.ok) return null;
    const api = cleanServerUrl((await r.json())?.api);
    return api && api.startsWith("https://") ? api : null;
  } catch {
    return null;
  } finally {
    clearTimeout(t);
  }
}

/** The launcher's default server: env > server-url.txt > config file > null (the app then asks). */
export function createServerUrlSource({ env = process.env, file = SERVER_URL_FILE, configUrl } = {}) {
  const cfgUrl = configUrl ?? (env.STARPARTY_CONFIG_URL || DEFAULT_CONFIG_URL);
  let fromConfig = null;
  let fetchedAt = 0;
  let inflight = null;
  const refresh = async () => {
    if (inflight) return inflight;
    inflight = fetchConfigServer(cfgUrl).then((v) => {
      if (v) fromConfig = v;
      fetchedAt = Date.now();
      inflight = null;
      return fromConfig;
    });
    return inflight;
  };
  return {
    current() {
      const fixed = cleanServerUrl(env.STARPARTY_SERVER_URL || "") || readServerUrlFile(file);
      if (fixed) return { url: fixed, source: env.STARPARTY_SERVER_URL ? "env" : "server-url.txt" };
      if (Date.now() - fetchedAt > 10 * 60 * 1000) void refresh();
      return { url: fromConfig, source: fromConfig ? "config" : "none" };
    },
    refresh,
  };
}

/** The runtime config the web app reads (window.__STARPARTY_MAC_LAUNCHER__), injected before </head>. */
export function injectLauncherConfig(html, cfg) {
  const json = JSON.stringify({ smbBridge: "same-origin", defaultServerUrl: cfg.defaultServerUrl || null, launcher: true })
    .replace(/</g, "\\u003c");
  const tag = `<meta name="starparty-smb-bridge" content="same-origin"><script>window.__STARPARTY_MAC_LAUNCHER__=${json}</script>`;
  return html.includes("</head>") ? html.replace("</head>", `${tag}</head>`) : tag + html;
}

// ---- SMB bridge allowlist (B6) ----
const OCTET = "(25[0-5]|2[0-4]\\d|1\\d\\d|[1-9]?\\d)";
const CANONICAL_V4 = new RegExp(`^${OCTET}\\.${OCTET}\\.${OCTET}\\.${OCTET}$`);
const HOSTNAME = /^(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$/;

/** Canonical dotted-quad only: no octal (010.0.0.1), hex (0x0a.0.0.1), integer (167772161) or short forms. */
export function isCanonicalIpv4(ip) {
  return typeof ip === "string" && CANONICAL_V4.test(ip);
}

/** RFC 1918 private LAN only. Loopback 127/8, link-local 169.254/16 (cloud metadata), 0/8 and public are NOT. */
export function isRfc1918(ip) {
  if (!isCanonicalIpv4(ip)) return false;
  const [a, b] = ip.split(".").map(Number);
  return a === 10 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168);
}

/**
 * Vet a bridge target. Returns { ok: true, address, port } with the address to dial (never re-resolved), or
 * { ok: false, reason }. Hostnames are resolved FIRST and every address must be RFC 1918 IPv4.
 */
export async function vetSmbTarget(host, port, { lookup = dns.lookup, extraAllow = EXTRA_ALLOW } = {}) {
  const h = String(host || "").trim().toLowerCase();
  const p = Number(port);
  if (!h || !Number.isInteger(p) || p <= 0 || p > 65535) return { ok: false, reason: "bad host or port" };
  if (extraAllow.has(`${h}:${p}`) && isCanonicalIpv4(h)) return { ok: true, address: h, port: p }; // explicit SMB_ALLOW (simulator)
  if (p !== 445 && p !== 1445) return { ok: false, reason: "only SMB ports 445/1445" };
  if (h.includes(":") || h.startsWith("[")) return { ok: false, reason: "IPv6 is not allowed" };
  if (/^[0-9.]+$/.test(h) || /^0x/.test(h) || /(^|\.)0x[0-9a-f]*/.test(h)) {
    if (!isCanonicalIpv4(h)) return { ok: false, reason: "non-canonical IPv4" };
    return isRfc1918(h) ? { ok: true, address: h, port: p } : { ok: false, reason: "not a private LAN address" };
  }
  if (!HOSTNAME.test(h) || h === "localhost" || h.endsWith(".localhost")) return { ok: false, reason: "bad hostname" };
  let addrs;
  try {
    addrs = await lookup(h, { all: true, verbatim: true });
  } catch {
    return { ok: false, reason: "hostname does not resolve" };
  }
  const list = (Array.isArray(addrs) ? addrs : [addrs]).filter(Boolean);
  if (!list.length) return { ok: false, reason: "hostname does not resolve" };
  for (const a of list) {
    if (a.family !== 4 && a.family !== "IPv4") return { ok: false, reason: "resolves to IPv6" };
    if (!isRfc1918(a.address)) return { ok: false, reason: "resolves outside the private LAN" };
  }
  return { ok: true, address: list[0].address, port: p };
}

/** Only this launcher's own page may open the bridge: Origin http://127.0.0.1:<port> or http://localhost:<port>. */
export function isLocalOrigin(origin, port) {
  if (!origin || typeof origin !== "string") return false;
  return origin === `http://127.0.0.1:${port}` || origin === `http://localhost:${port}`;
}

function isLocalHostHeader(hostHeader, port) {
  const h = String(hostHeader || "").toLowerCase();
  return h === `127.0.0.1:${port}` || h === `localhost:${port}`;
}

// ---- Minimal RFC 6455 WebSocket server (zero dependencies) ----
function encodeWsFrame(opcode, payload) {
  const buf = Buffer.isBuffer(payload) ? payload : Buffer.from(payload);
  const len = buf.length;
  let header;
  if (len < 126) {
    header = Buffer.allocUnsafe(2);
    header[0] = 0x80 | opcode;
    header[1] = len;
  } else if (len < 65536) {
    header = Buffer.allocUnsafe(4);
    header[0] = 0x80 | opcode;
    header[1] = 126;
    header.writeUInt16BE(len, 2);
  } else {
    header = Buffer.allocUnsafe(10);
    header[0] = 0x80 | opcode;
    header[1] = 127;
    header.writeBigUInt64BE(BigInt(len), 2);
  }
  return Buffer.concat([header, buf]);
}

function attachWsSession(socket, onMessage, onClose) {
  let closed = false;
  let pending = Buffer.alloc(0);
  let fragOpcode = 0;
  let fragChunks = [];

  const sendText = (text) => {
    if (!closed && !socket.destroyed) socket.write(encodeWsFrame(0x1, Buffer.from(text, "utf8")));
  };
  const sendBinary = (buf) => {
    if (!closed && !socket.destroyed) socket.write(encodeWsFrame(0x2, buf));
  };
  const close = () => {
    if (closed) return;
    closed = true;
    try { socket.write(encodeWsFrame(0x8, Buffer.alloc(0))); } catch {}
    socket.end();
    onClose();
  };

  socket.on("data", (chunk) => {
    pending = pending.length ? Buffer.concat([pending, chunk]) : chunk;
    while (pending.length >= 2) {
      const b0 = pending[0];
      const b1 = pending[1];
      const fin = (b0 & 0x80) !== 0;
      const opcode = b0 & 0x0f;
      const masked = (b1 & 0x80) !== 0;
      let payloadLen = b1 & 0x7f;
      let offset = 2;

      if (payloadLen === 126) {
        if (pending.length < 4) return;
        payloadLen = pending.readUInt16BE(2);
        offset = 4;
      } else if (payloadLen === 127) {
        if (pending.length < 10) return;
        const big = pending.readBigUInt64BE(2);
        if (big > 64n * 1024n * 1024n) { close(); return; }
        payloadLen = Number(big);
        offset = 10;
      }

      const maskLen = masked ? 4 : 0;
      const totalLen = offset + maskLen + payloadLen;
      if (pending.length < totalLen) return;

      let data = Buffer.from(pending.subarray(offset + maskLen, totalLen));
      if (masked) {
        const mask = pending.subarray(offset, offset + 4);
        for (let i = 0; i < data.length; i++) data[i] ^= mask[i & 3];
      }
      pending = pending.subarray(totalLen);

      if (opcode === 0x8) { // close
        close();
        return;
      }
      if (opcode === 0x9) { // ping
        if (!closed && !socket.destroyed) socket.write(encodeWsFrame(0xa, data));
        continue;
      }
      if (opcode === 0xa) continue; // pong

      if (opcode !== 0x0) {
        fragOpcode = opcode;
        fragChunks = [data];
      } else {
        fragChunks.push(data);
      }

      if (fin) {
        const full = fragChunks.length === 1 ? fragChunks[0] : Buffer.concat(fragChunks);
        const op = fragOpcode;
        fragOpcode = 0;
        fragChunks = [];
        onMessage(op, full);
      }
    }
  });

  socket.on("error", () => close());
  socket.on("close", () => {
    if (!closed) {
      closed = true;
      onClose();
    }
  });

  return { sendText, sendBinary, close };
}

// ---- LAN / macOS ASIAIR Discovery ----
function probeTcp(host, port, timeoutMs = 900) {
  return new Promise((resolve) => {
    const s = net.connect({ host, port });
    let done = false;
    const finish = (ok) => {
      if (done) return;
      done = true;
      s.destroy();
      resolve(ok);
    };
    s.setTimeout(timeoutMs, () => finish(false));
    s.on("connect", () => finish(true));
    s.on("error", () => finish(false));
  });
}

function browseMacBonjourSmb(timeoutMs = 1500) {
  if (process.platform !== "darwin") return Promise.resolve([]);
  return new Promise((resolve) => {
    const child = execFile("dns-sd", ["-B", "_smb._tcp", "local"], { timeout: timeoutMs }, () => {});
    let out = "";
    child.stdout?.on("data", (d) => { out += String(d); });
    setTimeout(() => {
      try { child.kill("SIGTERM"); } catch {}
      const names = new Set();
      for (const line of out.split(/\r?\n/)) {
        if (!line.includes("Add") || !line.includes("_smb._tcp.")) continue;
        const m = line.match(/_smb\._tcp\.\s+(.+)$/);
        if (m && m[1]) names.add(m[1].trim());
      }
      resolve([...names]);
    }, timeoutMs);
  });
}

async function discoverLocalAsiair() {
  const seen = new Map();
  const add = (host, port, name) => {
    const k = `${host}:${port}`;
    if (!seen.has(k)) seen.set(k, { host, port, name });
  };

  // 1. Check asiair.local + Bonjour names on macOS
  const mdnsNames = ["asiair.local", "ASIAIR.local"];
  const bonjourNames = await browseMacBonjourSmb(1300);
  for (const b of bonjourNames) {
    const slug = b.replace(/\s+/g, "-");
    mdnsNames.push(`${slug}.local`);
  }

  await Promise.all(
    mdnsNames.map(async (name) => {
      try {
        const res = await dns.lookup(name, { family: 4 });
        if (res?.address && isRfc1918(res.address)) {
          if (await probeTcp(res.address, 445, 900)) add(res.address, 445, name);
        }
      } catch { /* ignore */ }
    }),
  );

  // 2. Always check ASIAIR hotspot gateway 10.0.0.1:445
  if (await probeTcp("10.0.0.1", 445, 700)) {
    add("10.0.0.1", 445, "ASIAIR Hotspot (10.0.0.1)");
  }

  // 3. Optional explicit test simulator if SMB_ALLOW includes 127.0.0.1:1445
  if (EXTRA_ALLOW.has("127.0.0.1:1445") && (await probeTcp("127.0.0.1", 1445, 500))) {
    add("127.0.0.1", 1445, "Local ASIAIR Simulator");
  }

  return [...seen.values()];
}

function localLanIps() {
  const out = [];
  for (const list of Object.values(os.networkInterfaces())) {
    for (const iface of list || []) {
      if (iface.family === "IPv4" && !iface.internal) out.push(iface.address);
    }
  }
  return out;
}

function sendText(res, status, text) {
  if (res.headersSent) { try { res.end(); } catch {} return; }
  res.writeHead(status, { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store" });
  res.end(text);
}

function sendJson(res, status, body) {
  res.writeHead(status, { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" });
  res.end(JSON.stringify(body));
}

function rejectUpgrade(socket, status, text) {
  try { socket.write(`HTTP/1.1 ${status} ${text}\r\nConnection: close\r\nContent-Length: 0\r\n\r\n`); } catch {}
  try { socket.destroy(); } catch {}
}

/**
 * The launcher HTTP server (not listening yet). Options are for tests: distDir, launcherHtml, serverUrl (a source
 * with current()), lookup (dns), discover.
 */
export function createLauncherServer({
  distDir = path.join(__dirname, "dist"),
  launcherHtml = path.join(__dirname, "launcher.html"),
  serverUrl = createServerUrlSource(),
  lookup = dns.lookup,
  discover = discoverLocalAsiair,
} = {}) {
  const DIST = path.resolve(distDir);
  const portOf = () => { const a = server.address(); return typeof a === "object" && a ? a.port : 0; };

  function serveFile(res, filePath, { inject = false } = {}) {
    fs.readFile(filePath, (err, data) => {
      try {
        if (err) return sendText(res, 404, "Not found");
        const ext = path.extname(filePath).toLowerCase();
        let body = data;
        if (inject) body = Buffer.from(injectLauncherConfig(data.toString("utf8"), { defaultServerUrl: serverUrl.current().url }), "utf8");
        res.writeHead(200, {
          "Content-Type": MIME[ext] || "application/octet-stream",
          "Cache-Control": ext === ".html" ? "no-cache" : "public, max-age=3600",
          "X-Content-Type-Options": "nosniff",
        });
        res.end(body);
      } catch {
        sendText(res, 500, "Server error");
      }
    });
  }

  async function handle(req, res) {
    if (req.method !== "GET" && req.method !== "HEAD") return sendText(res, 405, "Method not allowed");
    let url;
    let pathname;
    try {
      url = new URL(req.url || "/", "http://127.0.0.1");
      pathname = decodeURIComponent(url.pathname);
    } catch {
      return sendText(res, 400, "Bad Request");
    }
    if (pathname.includes("\0")) return sendText(res, 400, "Bad Request");

    if (pathname === "/launcher" || pathname === "/launcher.html") return serveFile(res, launcherHtml);
    if (pathname === "/api/mac-config" || pathname === "/smb-bridge/config") {
      const cur = serverUrl.current();
      return sendJson(res, 200, { ok: true, launcher: true, smbBridge: "same-origin", defaultServerUrl: cur.url, serverSource: cur.source });
    }
    if (pathname === "/api/mac-discover" || pathname === "/api/mac-info") {
      // DNS rebinding guard: only this machine's own page (Host 127.0.0.1/localhost:<port>) gets LAN details.
      if (!isLocalHostHeader(req.headers.host, portOf())) return sendText(res, 403, "Forbidden");
      if (pathname === "/api/mac-discover") return sendJson(res, 200, { ok: true, hosts: await discover() });
      return sendJson(res, 200, { ok: true, port: portOf(), lanIps: localLanIps(), platform: process.platform, arch: process.arch });
    }

    // Static files from dist/ with an SPA fallback to dist/index.html (which carries the launcher config).
    const safeRel = pathname.replace(/^\/+/, "");
    const candidate = path.resolve(DIST, safeRel || "index.html");
    if (candidate !== DIST && !candidate.startsWith(DIST + path.sep)) return sendText(res, 403, "Forbidden");
    let isFile = false;
    try { isFile = fs.statSync(candidate).isFile(); } catch { isFile = false; }
    const index = path.join(DIST, "index.html");
    if (isFile) return serveFile(res, candidate, { inject: candidate === index });
    if (path.extname(safeRel)) return sendText(res, 404, "Not found"); // a missing asset is a real 404
    return serveFile(res, index, { inject: true });
  }

  const server = http.createServer((req, res) => {
    Promise.resolve()
      .then(() => handle(req, res))
      .catch((err) => {
        console.error("request failed:", err && err.message);
        sendText(res, 500, "Server error");
      });
  });
  server.on("clientError", (_err, socket) => rejectUpgrade(socket, 400, "Bad Request"));

  server.on("upgrade", (req, socket) => {
    socket.on("error", () => {});
    Promise.resolve()
      .then(() => upgrade(req, socket))
      .catch(() => rejectUpgrade(socket, 500, "Server Error"));
  });

  async function upgrade(req, socket) {
    let url;
    try { url = new URL(req.url || "/", "http://127.0.0.1"); } catch { return rejectUpgrade(socket, 400, "Bad Request"); }
    if (url.pathname !== "/smb-bridge" && url.pathname !== "/smb-bridge/") return rejectUpgrade(socket, 404, "Not Found");
    const port = portOf();
    if (!isLocalOrigin(req.headers.origin, port) || !isLocalHostHeader(req.headers.host, port)) {
      return rejectUpgrade(socket, 403, "Forbidden");
    }
    const key = req.headers["sec-websocket-key"];
    if (!key || typeof key !== "string") return rejectUpgrade(socket, 400, "Bad Request");

    const host = url.searchParams.get("host") || "";
    const targetPort = Number(url.searchParams.get("port") || 445);
    const vetted = await vetSmbTarget(host, targetPort, { lookup });
    if (socket.destroyed) return;

    const accept = crypto.createHash("sha1").update(key + WS_GUID).digest("base64");
    socket.write(
      "HTTP/1.1 101 Switching Protocols\r\n" +
      "Upgrade: websocket\r\n" +
      "Connection: Upgrade\r\n" +
      `Sec-WebSocket-Accept: ${accept}\r\n\r\n`,
    );

    let tcp = null;
    const ws = attachWsSession(
      socket,
      (_opcode, payload) => { if (tcp && !tcp.destroyed) tcp.write(payload); },
      () => { if (tcp && !tcp.destroyed) tcp.destroy(); },
    );
    if (!vetted.ok) {
      ws.sendText(`error:not allowed: ${host}:${targetPort} (${vetted.reason}; only private LAN SMB on 445/1445)`);
      ws.close();
      return;
    }
    tcp = net.connect({ host: vetted.address, port: vetted.port }, () => ws.sendText("open"));
    tcp.setTimeout(15000, () => { if (!tcp.connecting) return; tcp.destroy(new Error("timeout")); });
    tcp.on("data", (chunk) => ws.sendBinary(chunk));
    tcp.on("error", (err) => { ws.sendText(`error:${err.message}`); ws.close(); });
    tcp.on("close", () => ws.close());
  }

  return server;
}

function listenWithFallback(server, port, onReady, attemptsLeft = 10) {
  server.once("error", (err) => {
    if (err.code === "EADDRINUSE" && attemptsLeft > 0) {
      listenWithFallback(server, port + 1, onReady, attemptsLeft - 1);
      return;
    }
    console.error("Failed to start Star Party Mac Launcher:", err.message);
    process.exit(1);
  });
  server.listen(port, "127.0.0.1", () => onReady(server.address().port));
}

async function main() {
  const args = process.argv.slice(2);
  let requestedPort = Number(process.env.PORT || 8780);
  let noOpen = false;
  for (let i = 0; i < args.length; i++) {
    if (args[i] === "--port" && args[i + 1]) requestedPort = Number(args[++i]);
    else if (args[i] === "--no-open") noOpen = true;
    else if (args[i] === "--server" && args[i + 1]) {
      const saved = saveServerUrl(args[++i]);
      console.log(`  Saved the Star Party server: ${saved} (server-url.txt)`);
    }
  }
  // B2: one bad request must never take the launcher down.
  process.on("uncaughtException", (err) => console.error("Star Party launcher error (still running):", err && err.message));
  process.on("unhandledRejection", (err) => console.error("Star Party launcher error (still running):", err && err.message));

  const serverUrl = createServerUrlSource();
  await Promise.race([serverUrl.refresh(), new Promise((r) => setTimeout(r, 4500))]);
  const server = createLauncherServer({ serverUrl });
  listenWithFallback(server, requestedPort, (actualPort) => {
    const hubUrl = `http://127.0.0.1:${actualPort}/launcher.html`;
    const cur = serverUrl.current();
    console.log("");
    console.log("  ✦ Star Party Mac Launcher is running!");
    console.log(`  Multi-User Hub:    ${hubUrl}`);
    console.log(`  User 1 direct:     http://127.0.0.1:${actualPort}/?profile=user1`);
    console.log(`  User 2 direct:     http://127.0.0.1:${actualPort}/?profile=user2`);
    console.log(`  Star Party server: ${cur.url ? `${cur.url} (${cur.source})` : "not set: the app will ask (or run with --server https://...)"}`);
    console.log(`  ASIAIR SMB Bridge: ws://127.0.0.1:${actualPort}/smb-bridge (private LAN only)`);
    console.log("  Keep this window open while testing. Press Ctrl+C to stop.");
    console.log("");
    if (!noOpen && process.platform === "darwin") execFile("open", [hubUrl], () => {});
  });
}

const isMain = !!process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  main().catch((err) => {
    console.error("Failed to start Star Party Mac Launcher:", err && err.message);
    process.exit(1);
  });
}
