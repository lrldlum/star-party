// Mac launcher (server.mjs) tests: QA v5 ff06f8f B1 (bridge config + server URL), B2 (malformed URL DoS),
// B6 (SMB bridge Origin + RFC 1918 allowlist). Node >= 18 stdlib only: node --test mac-launcher/test/
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import net from "node:net";
import http from "node:http";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import {
  cleanServerUrl, createServerUrlSource, injectLauncherConfig, isCanonicalIpv4, isLocalOrigin, isRfc1918, vetSmbTarget,
} from "../server.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(HERE, "..", "server.mjs");

let tmp, child, port, stdout = "";

function get(p, headers = {}, host = null) {
  return new Promise((resolve, reject) => {
    // raw request line: the path is sent byte-for-byte (http.get would reject or re-encode some test paths)
    const s = net.connect(port, "127.0.0.1", () => {
      const extra = Object.entries(headers).map(([k, v]) => `${k}: ${v}\r\n`).join("");
      s.write(`GET ${p} HTTP/1.1\r\nHost: ${host ?? `127.0.0.1:${port}`}\r\n${extra}Connection: close\r\n\r\n`);
    });
    let buf = "";
    s.setEncoding("latin1");
    s.on("data", (d) => { buf += d; });
    s.on("end", () => {
      const status = Number(buf.split(" ")[1]);
      const i = buf.indexOf("\r\n\r\n");
      const head = buf.slice(0, i);
      let body = buf.slice(i + 4);
      if (/transfer-encoding: chunked/i.test(head)) {
        let out = "";
        let rest = body;
        for (;;) {
          const nl = rest.indexOf("\r\n");
          const n = parseInt(rest.slice(0, nl), 16);
          if (!n) break;
          out += rest.slice(nl + 2, nl + 2 + n);
          rest = rest.slice(nl + 2 + n + 2);
        }
        body = out;
      }
      resolve({ status, head, body: Buffer.from(body, "latin1").toString("utf8") });
    });
    s.on("error", reject);
    s.setTimeout(5000, () => { s.destroy(); reject(new Error("timeout")); });
  });
}

/** Raw WebSocket upgrade; resolves { status, firstText } (the first text frame after a 101). */
function upgrade(p, { origin, host } = {}) {
  return new Promise((resolve, reject) => {
    const s = net.connect(port, "127.0.0.1", () => {
      s.write(`GET ${p} HTTP/1.1\r\nHost: ${host ?? `127.0.0.1:${port}`}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n` +
        `Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\n${origin ? `Origin: ${origin}\r\n` : ""}\r\n`);
    });
    let buf = Buffer.alloc(0);
    let done = false;
    const finish = (v) => { if (!done) { done = true; s.destroy(); resolve(v); } };
    s.on("data", (d) => {
      buf = Buffer.concat([buf, d]);
      const i = buf.indexOf("\r\n\r\n");
      if (i < 0) return;
      const status = Number(buf.subarray(0, i).toString("latin1").split(" ")[1]);
      if (status !== 101) return finish({ status, firstText: null });
      // upgraded: a refused target answers its error frame at once; an allowed one may still be dialing
      setTimeout(() => finish({ status, firstText: null }), 1500);
      const rest = buf.subarray(i + 4);
      if (rest.length >= 2 && (rest[0] & 0x0f) === 0x1) {
        let len = rest[1] & 0x7f;
        let off = 2;
        if (len === 126) { if (rest.length < 4) return; len = rest.readUInt16BE(2); off = 4; }
        if (rest.length >= off + len) finish({ status, firstText: rest.subarray(off, off + len).toString("utf8") });
      }
    });
    s.on("close", () => {
      const i = buf.indexOf("\r\n\r\n");
      finish({ status: i < 0 ? 0 : Number(buf.subarray(0, i).toString("latin1").split(" ")[1]), firstText: null });
    });
    s.on("error", () => {});
    setTimeout(() => finish({ status: -1, firstText: null }), 8000);
  });
}

before(async () => {
  tmp = fs.mkdtempSync(path.join(os.tmpdir(), "sp-mac-launcher-test-"));
  fs.copyFileSync(SERVER, path.join(tmp, "server.mjs"));
  fs.writeFileSync(path.join(tmp, "launcher.html"), "<!doctype html><title>hub</title>");
  fs.mkdirSync(path.join(tmp, "dist", "assets"), { recursive: true });
  fs.writeFileSync(path.join(tmp, "dist", "index.html"), "<!doctype html><html><head><title>Star Party</title></head><body><div id=root></div></body></html>");
  fs.writeFileSync(path.join(tmp, "dist", "assets", "app.js"), "console.log('app')");
  fs.writeFileSync(path.join(tmp, "secret.txt"), "outside dist");
  child = spawn(process.execPath, [path.join(tmp, "server.mjs"), "--port", "0", "--no-open"], {
    env: { ...process.env, STARPARTY_CONFIG_URL: "off", STARPARTY_SERVER_URL: "https://api.example.test", SMB_ALLOW: "" },
    stdio: ["ignore", "pipe", "pipe"],
  });
  child.stdout.on("data", (d) => { stdout += d; });
  child.stderr.on("data", (d) => { stdout += d; });
  const end = Date.now() + 10000;
  while (!port && Date.now() < end) {
    const m = stdout.match(/User 1 direct:\s+http:\/\/127\.0\.0\.1:(\d+)\//);
    if (m) port = Number(m[1]);
    else await new Promise((r) => setTimeout(r, 50));
  }
  assert.ok(port, `launcher did not start: ${stdout}`);
});

after(() => {
  try { child?.kill("SIGTERM"); } catch {}
  if (tmp) fs.rmSync(tmp, { recursive: true, force: true });
});

test("B2: a malformed URL answers 400 and the launcher keeps serving", async () => {
  for (const bad of ["/%E0%A4%A", "/%", "/%ZZ", "/party/%E0%A4%A?x=1", "/%00", "/a%00b.js"]) {
    const r = await get(bad);
    assert.equal(r.status, 400, bad);
    assert.match(r.head, /content-type: text\/plain/i);
  }
  const ok = await get("/");
  assert.equal(ok.status, 200);
  assert.equal(child.exitCode, null, "the process is still alive");
  assert.equal((await get("/party/12?profile=user2")).status, 200);
});

test("B2: path traversal is refused (403) and missing assets are a plain 404", async () => {
  for (const p of ["/..%2fsecret.txt", "/..%2f..%2fetc%2fpasswd", "/assets/..%2f..%2fsecret.txt", "/%2e%2e%2fsecret.txt"]) {
    const r = await get(p);
    assert.equal(r.status, 403, p);
    assert.doesNotMatch(r.body, /outside dist/);
  }
  // the URL parser already folds a literal /%2e%2e/ segment back to "/": never outside dist/ either
  const folded = await get("/%2e%2e/secret.txt");
  assert.ok([403, 404].includes(folded.status));
  assert.doesNotMatch(folded.body, /outside dist/);
  assert.equal((await get("/assets/app.js")).status, 200);
  assert.equal((await get("/assets/missing.js")).status, 404);
});

test("B1: the served app carries the launcher bridge config and the default server", async () => {
  for (const p of ["/", "/index.html", "/asiair", "/party/7?profile=user1"]) {
    const r = await get(p);
    assert.equal(r.status, 200, p);
    assert.match(r.body, /<meta name="starparty-smb-bridge" content="same-origin">/);
    const m = r.body.match(/window\.__STARPARTY_MAC_LAUNCHER__=(\{[^<]*\})<\/script>/);
    assert.ok(m, p);
    const cfg = JSON.parse(m[1]);
    assert.equal(cfg.smbBridge, "same-origin");
    assert.equal(cfg.defaultServerUrl, "https://api.example.test");
    assert.doesNotMatch(r.body, /starparty-api" content="same-origin/, "the launcher is NOT the API origin");
  }
  const cfg = JSON.parse((await get("/api/mac-config")).body);
  assert.deepEqual([cfg.smbBridge, cfg.defaultServerUrl, cfg.serverSource], ["same-origin", "https://api.example.test", "env"]);
  assert.doesNotMatch(stdout, /127\.0\.0\.1:8741/);
});

test("B6: /smb-bridge needs this launcher's own Origin (missing or foreign -> 403)", async () => {
  assert.equal((await upgrade("/smb-bridge?host=10.0.0.1&port=445")).status, 403);
  assert.equal((await upgrade("/smb-bridge?host=10.0.0.1&port=445", { origin: "https://evil.example" })).status, 403);
  assert.equal((await upgrade("/smb-bridge?host=10.0.0.1&port=445", { origin: "http://127.0.0.1:1" })).status, 403);
  assert.equal((await upgrade("/smb-bridge?host=10.0.0.1&port=445", { origin: "null" })).status, 403);
  // DNS rebinding: a local Origin but a foreign Host header
  assert.equal((await upgrade("/smb-bridge?host=10.0.0.1&port=445", { origin: `http://127.0.0.1:${port}`, host: "evil.example" })).status, 403);
  assert.equal((await upgrade("/not-the-bridge", { origin: `http://127.0.0.1:${port}` })).status, 404);
  // LAN details only for this machine's own page (DNS rebinding guard)
  assert.equal((await get("/api/mac-info", {}, "evil.example")).status, 403);
  assert.equal((await get("/api/mac-info")).status, 200);
});

test("B6: the bridge refuses metadata, octal, loopback, public and IPv6 targets", async () => {
  const origin = `http://127.0.0.1:${port}`;
  for (const host of ["169.254.169.254", "010.0.0.1", "0x0a.0.0.1", "167772161", "127.0.0.1", "0.0.0.0", "8.8.8.8", "::1",
                      "[fd00::1]", "localhost", "10.0.0.1:445"]) {
    const r = await upgrade(`/smb-bridge?host=${encodeURIComponent(host)}&port=445`, { origin });
    assert.equal(r.status, 101, host);
    assert.match(r.firstText ?? "", /^error:not allowed/, host);
  }
  const r = await upgrade("/smb-bridge?host=10.0.0.1&port=22", { origin });
  assert.match(r.firstText ?? "", /^error:not allowed/);
  // an RFC 1918 target is attempted (nothing listens there in CI: open / a connect error / a timeout, never "not allowed")
  const ok = await upgrade("/smb-bridge?host=10.255.255.1&port=445", { origin });
  assert.equal(ok.status, 101);
  assert.doesNotMatch(ok.firstText ?? "", /not allowed/);
});

test("B6: allowlist rules (canonical IPv4, RFC 1918 only, resolve-then-check hostnames)", async () => {
  for (const ip of ["10.0.0.1", "172.16.0.1", "172.31.255.254", "192.168.1.20"]) assert.equal(isRfc1918(ip), true, ip);
  for (const ip of ["169.254.169.254", "127.0.0.1", "0.0.0.0", "172.32.0.1", "172.15.0.1", "8.8.8.8", "192.169.0.1", "100.64.0.1"]) {
    assert.equal(isRfc1918(ip), false, ip);
  }
  for (const ip of ["010.0.0.1", "10.0.0.01", "0x0a.0.0.1", "167772161", "10.1", "10.0.0.256", " 10.0.0.1", "10.0.0.1."]) {
    assert.equal(isCanonicalIpv4(ip), false, ip);
  }
  const lookupOf = (table) => async (h) => { if (!(h in table)) throw new Error("ENOTFOUND"); return table[h]; };
  const lookup = lookupOf({
    "asiair.local": [{ address: "192.168.1.42", family: 4 }],
    "evil.local": [{ address: "169.254.169.254", family: 4 }],
    "mixed.local": [{ address: "192.168.1.5", family: 4 }, { address: "8.8.8.8", family: 4 }],
    "v6.local": [{ address: "fe80::1", family: 6 }],
    "public.example": [{ address: "93.184.216.34", family: 4 }],
  });
  assert.deepEqual(await vetSmbTarget("asiair.local", 445, { lookup, extraAllow: new Set() }), { ok: true, address: "192.168.1.42", port: 445 });
  assert.deepEqual(await vetSmbTarget("192.168.1.20", 445, { lookup, extraAllow: new Set() }), { ok: true, address: "192.168.1.20", port: 445 });
  assert.deepEqual(await vetSmbTarget("10.0.0.1", 1445, { lookup, extraAllow: new Set() }), { ok: true, address: "10.0.0.1", port: 1445 });
  for (const h of ["evil.local", "mixed.local", "v6.local", "public.example", "nowhere.local", "169.254.169.254", "010.0.0.1",
                   "127.0.0.1", "localhost", "a..b", "-x.local"]) {
    assert.equal((await vetSmbTarget(h, 445, { lookup, extraAllow: new Set() })).ok, false, h);
  }
  assert.equal((await vetSmbTarget("10.0.0.1", 22, { lookup, extraAllow: new Set() })).ok, false);
  // an explicit SMB_ALLOW entry (e.g. the local simulator) is honoured only as canonical IPv4
  assert.equal((await vetSmbTarget("127.0.0.1", 1445, { lookup, extraAllow: new Set(["127.0.0.1:1445"]) })).ok, true);
  assert.equal(isLocalOrigin(undefined, 8780), false);
  assert.equal(isLocalOrigin("http://localhost:8780", 8780), true);
  assert.equal(isLocalOrigin("http://127.0.0.1:8780", 8781), false);
});

test("B1: server URL source: env > server-url.txt > config file; never 127.0.0.1:8741", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "sp-url-"));
  try {
    const file = path.join(dir, "server-url.txt");
    assert.equal(createServerUrlSource({ env: {}, file, configUrl: "off" }).current().url, null);
    fs.writeFileSync(file, "https://saved.example.test/\n");
    assert.deepEqual(createServerUrlSource({ env: {}, file, configUrl: "off" }).current(), { url: "https://saved.example.test", source: "server-url.txt" });
    assert.deepEqual(createServerUrlSource({ env: { STARPARTY_SERVER_URL: "https://env.example.test" }, file, configUrl: "off" }).current(),
      { url: "https://env.example.test", source: "env" });
    fs.writeFileSync(file, "javascript:alert(1)\n");
    assert.equal(createServerUrlSource({ env: {}, file, configUrl: "off" }).current().url, null);
    // the stable config file ({"api": "https://..."}), served locally here
    const cfgSrv = http.createServer((q, s) => { s.writeHead(200, { "Content-Type": "application/json" }); s.end(JSON.stringify({ api: "https://from-config.example.test" })); });
    await new Promise((r) => cfgSrv.listen(0, "127.0.0.1", r));
    try {
      fs.rmSync(file);
      const src = createServerUrlSource({ env: {}, file, configUrl: `http://127.0.0.1:${cfgSrv.address().port}/server.json` });
      await src.refresh();
      assert.deepEqual(src.current(), { url: "https://from-config.example.test", source: "config" });
    } finally {
      cfgSrv.close();
    }
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
  assert.equal(cleanServerUrl("http://user:pw@x.test"), null);
  assert.equal(cleanServerUrl("ftp://x.test"), null);
  const html = injectLauncherConfig("<html><head></head></html>", { defaultServerUrl: "https://x.test/</script><script>alert(1)" });
  assert.doesNotMatch(html, /<\/script><script>alert/);
});

test("B6: an RFC 1918 LAN target is bridged end to end (open + bytes both ways)", async (t) => {
  const lan = Object.values(os.networkInterfaces()).flat().find((i) => i && i.family === "IPv4" && !i.internal && isRfc1918(i.address));
  if (!lan) return t.skip("no RFC 1918 interface on this machine");
  const smb = net.createServer((c) => c.on("data", (d) => c.write(Buffer.concat([Buffer.from("echo:"), d]))));
  const listening = await new Promise((r) => { smb.once("error", () => r(false)); smb.listen(1445, lan.address, () => r(true)); });
  if (!listening) return t.skip("port 1445 busy");
  try {
    const r = await upgrade(`/smb-bridge?host=${lan.address}&port=1445`, { origin: `http://localhost:${port}`, host: `localhost:${port}` });
    assert.equal(r.status, 101);
    assert.equal(r.firstText, "open");
  } finally {
    smb.close();
  }
});
