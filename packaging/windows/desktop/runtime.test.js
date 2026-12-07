"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const runtime = require("./runtime");

const ROOT = "C:\\StarParty\\StarPartyHost-60bb9dd3cb5b";

function existsFactory(files) {
  const have = new Set(files);
  return (p) => have.has(p);
}

test("finds the TUF package and prefers pythonw with no browser and no host key", () => {
  const files = [
    runtime.joinWin(ROOT, "launch_host.py"),
    runtime.joinWin(ROOT, "python", "pythonw.exe"),
    runtime.joinWin(ROOT, "python", "python.exe"),
  ];
  const found = runtime.findRuntime(runtime.runtimeCandidates({}), existsFactory(files));
  assert.equal(found, ROOT);
  const spec = runtime.hostLaunchSpec(found, existsFactory(files));
  assert.equal(spec.command, runtime.joinWin(ROOT, "python", "pythonw.exe"));
  assert.deepEqual(spec.args, [runtime.joinWin(ROOT, "launch_host.py"), "--no-browser"]);
  assert.equal(spec.windowsHide, true);
  assert.equal(spec.stdio, "ignore");
  const packed = JSON.stringify(spec);
  assert.equal(packed.includes("host_key"), false);
  assert.equal(packed.includes("--no-browser"), true);
});

test("a missing runtime names the folder and does not mention a browser", () => {
  assert.equal(runtime.findRuntime(runtime.runtimeCandidates({}), () => false), null);
  assert.match(runtime.MISSING_RUNTIME, /StarPartyHost-60bb9dd3cb5b/);
  assert.equal(/edge|browser/i.test(runtime.MISSING_RUNTIME), false);
});

test("desktop sign-in posts the key and never puts it in the URL", () => {
  const key = "super-secret-host-key";
  const req = runtime.desktopAuthRequest("http://127.0.0.1:8741", key);
  assert.equal(req.method, "POST");
  assert.equal(req.url, "http://127.0.0.1:8741/api/auth/desktop");
  assert.equal(req.url.includes(key), false);
  assert.equal(req.url.includes("?"), false);
  assert.equal(req.headers["X-StarParty-Desktop"], "1");
  assert.deepEqual(JSON.parse(req.body), { key });
});

test("overlay lands on the runtime paths and keeps one backup", () => {
  const plan = runtime.overlayPlan(ROOT, "C:\\StarParty\\app\\resources\\overlay");
  const appPy = plan.find((row) => row.rel.endsWith("host/core/app.py"));
  assert.ok(appPy);
  assert.equal(appPy.to, ROOT + "\\app\\host\\core\\app.py");
  assert.equal(appPy.backup, appPy.to + ".sp-previous");
  assert.equal(plan.some((row) => row.rel.endsWith("webapp.py")), true);
  assert.equal(plan.some((row) => row.rel.endsWith("party_logic.py")), true);
  assert.equal(plan.some((row) => row.rel.includes("__STARPARTY_DESKTOP__")), false);
});

test("Windows occlusion is off so the window is not painted black", () => {
  const src = fs.readFileSync(path.join(__dirname, "main.js"), "utf8");
  const at = src.indexOf('const runtime = require("./runtime");');
  assert.ok(at >= 0);
  const next = src.slice(at, src.indexOf("\n", at) + 120);
  assert.match(next, /app\.commandLine\.appendSwitch\("disable-features", "CalculateNativeWinOcclusion"\)/);
});

test("a stale desktop port is ignored until it answers", () => {
  assert.equal(runtime.chooseDesktopPort("43111", () => false), null);
  assert.equal(runtime.chooseDesktopPort("not-a-port", () => true), null);
  assert.equal(runtime.chooseDesktopPort("43111", () => true), 43111);
});

test("tray text says Quit stops a host this app started", () => {
  assert.match(runtime.trayTooltip(true), /Quit to stop it/);
  assert.match(runtime.trayTooltip(false), /already running/);
  assert.match(runtime.OLD_HOST, /Close that host window/);
});
