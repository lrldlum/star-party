"use strict";

// Windows client helpers. Tested without Electron. The page's own SMB client
// (the same one as the iPhone) talks through the TCP bridge.

const dns = require("node:dns").promises;
const net = require("node:net");

const APP_ID = "com.polaroytech.starparty";
const CONFIG_URL = "https://raw.githubusercontent.com/lrldlum/starparty-config/main/server.json";
const PERMANENT_SERVER = "https://app.polaroystarparty.com";
const NAME_FALLBACKS = ["asiair.local", "asiair.lan"];
const HOST_LATER = "This install signs in to the Star Party server. Host on this PC is a later switch and is not included.";
const CLOCK_GRACE_MS = 10 * 60 * 1000;
const FITS = /\.(fit|fits|fts|xisf|tif|tiff)$/i;
const SKIP_SEG = new Set(["dark", "darks", "flat", "flats", "bias", "biases", "preview", "previews", "master", "masters", "stack", "stacked", "darkflat", "darkflats", "flatdark", "flatdarks"]);
const SKIP_PREFIX = /^(dark|flat|bias|preview|stacked|stack_|master|darkflat|flatdark)/i;

function appMode(env) {
  return env && env.STARPARTY_MODE === "host" ? "host" : "client";
}

function firewallRules() {
  return [];
}

function isRfc1918(ip) {
  const m = String(ip).split(".").map(Number);
  if (m.length !== 4 || m.some((n) => !Number.isInteger(n) || n < 0 || n > 255)) return false;
  if (m[0] === 10) return true;
  if (m[0] === 172 && m[1] >= 16 && m[1] <= 31) return true;
  return m[0] === 192 && m[1] === 168;
}

function validateApiUrl(raw) {
  if (typeof raw !== "string" || !raw.trim() || raw.length > 200) return null;
  let u;
  try { u = new URL(raw.trim()); } catch { return null; }
  if (u.protocol !== "https:" || !u.hostname || u.username || u.password) return null;
  return `https://${u.host}${u.pathname.replace(/\/+$/, "")}`;
}

async function resolveApiBase(fetchImpl, configUrl = CONFIG_URL) {
  try {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 4000);
    const res = await fetchImpl(`${configUrl}?t=${Date.now()}`, { signal: ctrl.signal });
    clearTimeout(timer);
    if (!res.ok) return PERMANENT_SERVER;
    const body = await res.json();
    return validateApiUrl(body && body.api) || PERMANENT_SERVER;
  } catch {
    return PERMANENT_SERVER;
  }
}

function subnetHosts(localIp) {
  const m = String(localIp).match(/^(\d+)\.(\d+)\.(\d+)\.(\d+)$/);
  if (!m) return [];
  const base = `${m[1]}.${m[2]}.${m[3]}.`;
  const self = Number(m[4]);
  const out = [];
  for (let i = 1; i < 255; i++) if (i !== self) out.push(base + i);
  return out;
}

async function vetSmbTarget(host, port, lookup) {
  const h = String(host || "").trim().toLowerCase();
  const p = Number(port);
  if (!h || !Number.isInteger(p) || p !== 445) return { ok: false, reason: "only SMB port 445" };
  if (/^\d+\.\d+\.\d+\.\d+$/.test(h)) {
    return isRfc1918(h) ? { ok: true, address: h, port: 445 } : { ok: false, reason: "not a private LAN address" };
  }
  if (!/^[a-z0-9.-]+$/.test(h) || h.length > 253) return { ok: false, reason: "bad hostname" };
  const fn = lookup || ((name) => dns.lookup(name, { all: true, family: 4 }));
  let rows;
  try { rows = await fn(h); } catch { return { ok: false, reason: "does not resolve" }; }
  const list = (Array.isArray(rows) ? rows : [rows]).filter(Boolean);
  if (!list.length) return { ok: false, reason: "does not resolve" };
  for (const row of list) {
    const addr = row.address || row;
    if (!isRfc1918(addr)) return { ok: false, reason: "not a private LAN address" };
  }
  return { ok: true, address: list[0].address || list[0], port: 445 };
}

async function connectVetted(host, port, dial) {
  const vetted = await vetSmbTarget(host, port);
  if (!vetted.ok) return vetted;
  if (dial) await dial(vetted.address, vetted.port);
  return vetted;
}

async function discoverCandidates(env) {
  const steps = [];
  const hosts = [];
  const port = 445;
  const note = (method, host, ok, detail) => {
    const step = { method, host, ok, detail };
    steps.push(step);
    if (env.onStep) env.onStep(step);
  };
  const add = async (host, via, name) => {
    const open = await env.probe(host, port, env.probeTimeoutMs || 800);
    note(via, name || host, open, open ? `port ${port} open` : `nothing on port ${port}`);
    if (open) hosts.push({ host, port, via, name: name || host });
  };
  if (env.manualHost && String(env.manualHost).trim()) {
    const h = String(env.manualHost).trim().split(":")[0];
    await add(h, "manual", h);
  }
  for (const name of env.names || NAME_FALLBACKS) {
    const ip = env.resolve ? await env.resolve(name) : name;
    if (!ip) { note("mdns", name, false, "did not resolve"); continue; }
    await add(ip, "mdns", name);
  }
  if (env.sweep !== false && env.localIps) {
    const jobs = [];
    for (const ip of env.localIps) {
      for (const h of subnetHosts(ip)) jobs.push(h);
    }
    const open = [];
    let i = 0;
    const workers = Array.from({ length: env.sweepWorkers || 32 }, async () => {
      while (i < jobs.length) {
        const h = jobs[i++];
        if (await env.probe(h, port, env.sweepTimeoutMs || 250)) open.push(h);
      }
    });
    await Promise.all(workers);
    for (const h of open) await add(h, "subnet", h);
  }
  return { hosts, steps };
}

function isLightFile(file) {
  const parts = String(file.path || file.name || "").split("/").filter(Boolean);
  const name = parts[parts.length - 1] || "";
  if (!FITS.test(name) || SKIP_PREFIX.test(name) || name.startsWith(".")) return false;
  for (const seg of parts.slice(0, -1)) if (SKIP_SEG.has(seg.toLowerCase())) return false;
  return true;
}

function pullNewFrames(share, watch) {
  const seen = new Set(watch.seen || []);
  const cutoff = watch.goLiveAt - CLOCK_GRACE_MS;
  const listed = share.list().filter(isLightFile).filter((f) => !seen.has(f.path) && f.mtime > cutoff);
  listed.sort((a, b) => a.mtime - b.mtime);
  const pulled = [];
  for (const file of listed) {
    pulled.push({ path: file.path, name: file.name, bytes: share.read(file.path) });
    if (!watch.seen) watch.seen = [];
    watch.seen.push(file.path);
  }
  return pulled;
}

function attachBridge(socket) {
  const binary = [];
  const text = [];
  socket.on("data", (chunk) => { binary.push(Buffer.from(chunk)); });
  socket.on("error", (err) => { text.push(`error:${err && err.message ? err.message : "socket"}`); });
  return {
    hello() { text.push("open"); return "open"; },
    write(data) { socket.write(Buffer.from(data)); },
    close() { if (socket.destroy) socket.destroy(); },
    takeText() { return text.splice(0); },
    takeBinary() { return binary.splice(0); },
  };
}

function connectTcp(host, port, timeoutMs = 8000) {
  return new Promise((resolve, reject) => {
    const socket = net.connect({ host, port });
    const timer = setTimeout(() => { socket.destroy(); reject(new Error("timeout")); }, timeoutMs);
    socket.once("connect", () => { clearTimeout(timer); resolve(socket); });
    socket.once("error", (err) => { clearTimeout(timer); reject(err); });
  });
}

function pageShell(apiBase) {
  const clean = validateApiUrl(apiBase) || PERMANENT_SERVER;
  const cfg = JSON.stringify({ smbBridge: "same-origin", defaultServerUrl: clean }).replace(/</g, "\\u003c");
  return [
    '<meta name="starparty-smb-bridge" content="same-origin">',
    `<script>window.__STARPARTY_MAC_LAUNCHER__=${cfg}</script>`,
    '<meta name="starparty-desktop" content="phone">',
    '<style id="starparty-desktop">html,body{background:#04080E}#root{width:100%;max-width:390px;margin:0 auto;height:100%}</style>',
    "<script>window.__STARPARTY_DESKTOP__=true;(function(){",
    'var KEY="sp-night";',
    'function on(){try{return localStorage.getItem(KEY)==="1";}catch(e){return false;}}',
    'function apply(next){try{localStorage.setItem(KEY,next?"1":"0");}catch(e){}document.documentElement.classList.toggle("night",!!next);try{document.documentElement.classList.toggle("canvas-color",!!next&&localStorage.getItem("sp-night-canvas")==="color");}catch(e){}}',
    "apply(on());",
    "function row(){var here=/\\/profile\\/?$/.test(location.pathname);var el=document.getElementById('sp-night-row');",
    "if(!here){if(el)el.remove();return;}if(el)return;var card=document.querySelector('[data-testid=profile-avatar-card]');if(!card||!card.parentElement)return;",
    "el=document.createElement('button');el.id='sp-night-row';el.type='button';el.setAttribute('data-testid','night-mode-toggle');",
    "el.textContent='Red-Light Night Mode';el.onclick=function(){apply(!on());el.setAttribute('aria-pressed',on()?'true':'false');};",
    "card.parentElement.insertBefore(el,card.nextSibling);el.setAttribute('aria-pressed',on()?'true':'false');}",
    "new MutationObserver(row).observe(document.documentElement,{childList:true,subtree:true});row();",
    "})();</script>",
    "<script>(function(){",
    "var Native=WebSocket;",
    "function Bridge(url){var self=this;self.readyState=0;self.binaryType='arraybuffer';self.onopen=null;self.onmessage=null;self.onclose=null;",
    "var parsed=new URL(url);var host=parsed.searchParams.get('host');var port=Number(parsed.searchParams.get('port')||'445');",
    "var api=window.starparty;if(!api){self.readyState=3;return;}",
    "api.openTcp(host,port).then(function(res){self._id=res.id;self.readyState=1;if(self.onopen)self.onopen({});if(self.onmessage)self.onmessage({data:res.hello||'open'});",
    "api.onTcp(function(msg){if(!msg||msg.id!==self._id)return;if(msg.kind==='data'&&self.onmessage){var b=msg.bytes;var ab=b.buffer?b.buffer.slice(b.byteOffset,b.byteOffset+b.byteLength):b;self.onmessage({data:ab});}",
    "else if(msg.kind==='text'&&self.onmessage)self.onmessage({data:msg.text});else if(msg.kind==='close'){self.readyState=3;if(self.onclose)self.onclose({});}});",
    "}).catch(function(err){if(self.onmessage)self.onmessage({data:'error:'+(err&&err.message?err.message:'bridge')});self.readyState=3;if(self.onclose)self.onclose({});});",
    "self.send=function(data){if(self._id!=null)api.writeTcp(self._id,data);};self.close=function(){self.readyState=3;if(self._id!=null)api.closeTcp(self._id);};}",
    "window.WebSocket=function(url,protocols){if(String(url).indexOf('/smb-bridge')!==-1)return new Bridge(url);return new Native(url,protocols);};",
    "window.WebSocket.CONNECTING=Native.CONNECTING;window.WebSocket.OPEN=Native.OPEN;window.WebSocket.CLOSING=Native.CLOSING;window.WebSocket.CLOSED=Native.CLOSED;",
    "var nativeFetch=window.fetch.bind(window);",
    "window.fetch=function(input,init){var url=typeof input==='string'?input:(input&&input.url)||'';",
    "if(url.indexOf('/api/mac-discover')!==-1){var manual='';try{manual=localStorage.getItem('sp-asiair-ip')||'';}catch(e){}",
    "if(manual){var join=url.indexOf('?')===-1?'?':'&';var next=url+join+'manual='+encodeURIComponent(manual);if(typeof input==='string')return nativeFetch(next,init);}}",
    "return nativeFetch(input,init);};",
    "})();</script>",
  ].join("");
}

function indexHtml(raw, apiBase) {
  const shell = pageShell(apiBase);
  if (raw.includes("</head>")) return raw.replace("</head>", `${shell}</head>`);
  return shell + raw;
}

module.exports = {
  APP_ID, CONFIG_URL, PERMANENT_SERVER, NAME_FALLBACKS, HOST_LATER,
  appMode, firewallRules, isRfc1918, validateApiUrl, resolveApiBase, subnetHosts,
  vetSmbTarget, connectVetted, discoverCandidates, pullNewFrames, attachBridge, connectTcp,
  pageShell, indexHtml,
};
