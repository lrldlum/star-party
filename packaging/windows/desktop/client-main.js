"use strict";

const { app, BrowserWindow, dialog, ipcMain, protocol } = require("electron");
const fs = require("fs");
const os = require("os");
const path = require("path");
const client = require("./client");

app.commandLine.appendSwitch("disable-features", "CalculateNativeWinOcclusion");
app.setAppUserModelId(client.APP_ID);

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json",
  ".png": "image/png",
  ".webp": "image/webp",
  ".svg": "image/svg+xml",
  ".ico": "image/x-icon",
  ".ttf": "font/ttf",
  ".woff2": "font/woff2",
};

if (client.appMode(process.env) === "host") {
  try {
    require("./main.js");
  } catch (err) {
    app.whenReady().then(() => {
      dialog.showErrorBox("Star Party", client.HOST_LATER);
      app.quit();
    });
  }
} else {
  protocol.registerSchemesAsPrivileged([{
    scheme: "app",
    privileges: { standard: true, secure: true, supportFetchAPI: true, corsEnabled: true, stream: true },
  }]);
  bootClient();
}

function webRoot() {
  return path.join(__dirname, "webapp");
}

function bootClient() {
  const sockets = new Map();
  let nextId = 1;
  let apiBase = client.PERMANENT_SERVER;
  let scan = null;

  ipcMain.handle("sp-tcp-open", async (event, body) => {
    const vetted = await client.vetSmbTarget(body && body.host, body && body.port);
    if (!vetted.ok) throw new Error(vetted.reason);
    const socket = await client.connectTcp(vetted.address, vetted.port);
    const id = nextId++;
    const bridge = client.attachBridge(socket);
    sockets.set(id, { socket, bridge });
    socket.on("data", (buf) => { if (!event.sender.isDestroyed()) event.sender.send("sp-tcp", { id, kind: "data", bytes: buf }); });
    socket.on("close", () => {
      sockets.delete(id);
      if (!event.sender.isDestroyed()) event.sender.send("sp-tcp", { id, kind: "close" });
    });
    socket.on("error", (err) => {
      if (!event.sender.isDestroyed()) event.sender.send("sp-tcp", { id, kind: "text", text: `error:${err.message}` });
    });
    return { id, hello: bridge.hello() };
  });
  ipcMain.on("sp-tcp-write", (_event, body) => {
    const row = sockets.get(body && body.id);
    if (row) row.bridge.write(body.bytes);
  });
  ipcMain.on("sp-tcp-close", (_event, body) => {
    const row = sockets.get(body && body.id);
    if (row) row.bridge.close();
  });

  function localIps() {
    const out = [];
    for (const list of Object.values(os.networkInterfaces())) {
      for (const iface of list || []) {
        if (iface && iface.family === "IPv4" && !iface.internal && client.isRfc1918(iface.address)) out.push(iface.address);
      }
    }
    return out.slice(0, 2);
  }

  function candidates(manualHost) {
    if (!scan) {
      scan = client.discoverCandidates({
        manualHost: manualHost || null,
        localIps: localIps(),
        resolve: async (name) => {
          try {
            const row = await require("node:dns").promises.lookup(name, { family: 4 });
            return client.isRfc1918(row.address) ? row.address : null;
          } catch { return null; }
        },
        probe: (host, port, ms) => client.connectTcp(host, port, ms || 400).then((sock) => { sock.destroy(); return true; }).catch(() => false),
      }).catch(() => ({ hosts: [], steps: [] }));
    }
    return scan;
  }

  function startScan() {
    candidates(null);
  }

  if (!app.requestSingleInstanceLock()) {
    app.quit();
    return;
  }

  let win = null;
  app.whenReady().then(async () => {
    apiBase = await client.resolveApiBase(fetch);
    const root = webRoot();
    protocol.handle("app", async (req) => {
      let url;
      try { url = new URL(req.url); } catch { return new Response("bad url", { status: 400 }); }
      if (url.pathname === "/api/mac-discover") {
        const found = await candidates(url.searchParams.get("manual"));
        const hosts = (found.hosts || []).map((h) => ({ host: h.host, port: h.port || 445, name: h.name || h.host }));
        return new Response(JSON.stringify({ ok: true, hosts }), { headers: { "content-type": "application/json", "cache-control": "no-store" } });
      }
      let rel = decodeURIComponent(url.pathname);
      if (rel === "/" || rel === "") rel = "/index.html";
      const file = path.normalize(path.join(root, rel));
      if (!file.startsWith(root)) return new Response("no", { status: 403 });
      if (!fs.existsSync(file) || !fs.statSync(file).isFile()) return new Response("missing", { status: 404 });
      if (file.endsWith(`${path.sep}index.html`) || file.endsWith(".html")) {
        const html = client.indexHtml(fs.readFileSync(file, "utf8"), apiBase);
        return new Response(html, { headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" } });
      }
      const ext = path.extname(file).toLowerCase();
      return new Response(fs.readFileSync(file), { headers: { "content-type": MIME[ext] || "application/octet-stream" } });
    });
    startScan();
    win = new BrowserWindow({
      width: 1280,
      height: 800,
      minWidth: 900,
      minHeight: 640,
      title: "Star Party",
      backgroundColor: "#04080E",
      autoHideMenuBar: true,
      webPreferences: {
        contextIsolation: true,
        nodeIntegration: false,
        sandbox: true,
        devTools: false,
        preload: path.join(__dirname, "client-preload.js"),
      },
    });
    win.setMenuBarVisibility(false);
    win.removeMenu();
    win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
    win.webContents.on("will-navigate", (event, target) => {
      let ok = false;
      try { ok = new URL(target).protocol === "app:"; } catch { ok = false; }
      if (!ok) event["preventDefault"]();
    });
    await win.loadURL("app://starparty/");
    win.setTitle("Star Party");
  });
}
