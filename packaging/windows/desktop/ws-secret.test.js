"use strict";

// Proves whether Electron's webRequest filter for ws:// attaches the desktop secret
// to the WebSocket upgrade. The bridge gate tests cover what the host accepts.

const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawn } = require("node:child_process");
const test = require("node:test");

const SECRET = "desktop-secret-for-the-ws-probe";
const HERE = __dirname;

function electronBin() {
  const candidates = [
    path.join(HERE, "node_modules", "electron", "cli.js"),
    path.join(HERE, "node_modules", ".bin", "electron"),
    process.env.STARPARTY_ELECTRON || "",
  ];
  return candidates.find((item) => item && fs.existsSync(item)) || "";
}

test("websocket upgrade carries the desktop secret when Electron will attach it", async (t) => {
  const bin = electronBin();
  if (!bin) {
    t.skip("electron is not installed in packaging/windows/desktop");
    return;
  }
  const port = 14000 + (process.pid % 10000);
  const resultFile = path.join(os.tmpdir(), `starparty-ws-secret-${process.pid}.json`);
  fs.rmSync(resultFile, { force: true });
  const child = spawn(process.execPath, [bin, path.join(HERE, "ws-secret-probe.js"), String(port), SECRET, resultFile], {
    env: { ...process.env, ELECTRON_DISABLE_SANDBOX: "1" },
    stdio: ["ignore", "pipe", "pipe"],
  });
  let stderr = "";
  child.stderr.on("data", (chunk) => { stderr += chunk.toString(); });
  const code = await new Promise((resolve) => child.on("exit", resolve));
  assert.equal(code, 0, stderr.slice(-500));
  const body = JSON.parse(fs.readFileSync(resultFile, "utf8"));
  fs.rmSync(resultFile, { force: true });
  assert.equal(body.sawUpgrade, true, JSON.stringify(body));
  // Electron 33 applies the ws:// filter: the upgrade carries the desktop secret,
  // so the bridge does not need a second ticket.
  assert.equal(body.headers["x-starparty-desktop-secret"], SECRET);
});
