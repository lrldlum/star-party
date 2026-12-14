"use strict";

// Real Electron check: does onBeforeSendHeaders with a ws:// filter attach
// X-StarParty-Desktop-Secret to the WebSocket upgrade?
// Usage: electron ws-secret-probe.js <port> <secret> <result-file>

const http = require("node:http");
const fs = require("node:fs");
const { app, BrowserWindow, session } = require("electron");

const port = Number(process.argv[2]);
const secret = process.argv[3];
const resultFile = process.argv[4];

function finish(body) {
  fs.writeFileSync(resultFile, JSON.stringify(body));
  app.exit(0);
}

app.whenReady().then(() => {
  const server = http.createServer((_req, res) => {
    res.writeHead(200, { "content-type": "text/html" });
    res.end("<!doctype html><title>probe</title>");
  });
  server.on("upgrade", (req, socket) => {
    const headers = {};
    for (const [key, value] of Object.entries(req.headers)) headers[key.toLowerCase()] = value;
    socket.end();
    server.close();
    finish({ sawUpgrade: true, headers });
  });
  server.listen(port, "127.0.0.1", () => {
    const filter = { urls: ["ws://127.0.0.1:" + port + "/*"] };
    session.defaultSession.webRequest.onBeforeSendHeaders(filter, (details, callback) => {
      const headers = details.requestHeaders;
      headers["X-StarParty-Desktop-Secret"] = secret;
      callback({ requestHeaders: headers });
    });
    const win = new BrowserWindow({ show: false, webPreferences: { nodeIntegration: false, contextIsolation: true } });
    win.loadURL("http://127.0.0.1:" + port + "/").then(() => {
      return win.webContents.executeJavaScript(
        "new Promise((resolve) => { const ws = new WebSocket('ws://127.0.0.1:" + port + "/smb-bridge'); ws.onopen = () => resolve('open'); ws.onerror = () => resolve('error'); ws.onclose = () => resolve('close'); });",
      );
    }).catch((err) => finish({ sawUpgrade: false, error: String(err) }));
    setTimeout(() => finish({ sawUpgrade: false, error: "timeout" }), 8000);
  });
});
