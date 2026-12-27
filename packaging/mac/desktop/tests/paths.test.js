"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const paths = require("../paths");
const runtime = require("../runtime");
const shell = require("../shell");

test("default Mac folders are Application Support and Logs", () => {
  const home = "/Users/alex";
  assert.equal(paths.applicationSupport(home), "/Users/alex/Library/Application Support/StarParty");
  assert.equal(paths.logsDir(home), "/Users/alex/Library/Logs/StarParty");
  assert.equal(paths.hostHome({}, home), "/Users/alex/Library/Application Support/StarParty");
  assert.equal(paths.hostLogs({}, home), "/Users/alex/Library/Logs/StarParty");
  assert.equal(paths.BUNDLE_ID, "com.polaroytech.starparty.desktop");
});

test("STARPARTY_HOME and STARPARTY_LOGS override the defaults", () => {
  const home = "/Users/alex";
  assert.equal(paths.hostHome({ STARPARTY_HOME: "/tmp/party" }, home), "/tmp/party");
  assert.equal(paths.hostLogs({ STARPARTY_LOGS: "/tmp/logs" }, home), "/tmp/logs");
});

test("a test copy isolates home and logs and still finds the bundled runtime", () => {
  const plan = paths.isolationPlan({ STARPARTY_USER_DATA: "/tmp/StarPartyTest" }, "/Users/alex");
  assert.equal(plan.isolated, true);
  assert.equal(plan.home, "/tmp/StarPartyTest/home");
  assert.equal(plan.runtime, null);
  assert.equal(plan.logs, "/tmp/StarPartyTest/logs");
  assert.equal(plan.env.STARPARTY_PORT, "0");
  assert.equal(plan.env.STARPARTY_RUNTIME, undefined);
  const bundled = "/Applications/Star Party.app/Contents/Resources/runtime";
  const folders = runtime.runtimeCandidates({ envRuntime: plan.env.STARPARTY_RUNTIME, bundled });
  assert.deepEqual(folders, [bundled]);
});

test("the host child is the bundled python, hidden, with no host key", () => {
  const dir = "/App/Star Party.app/Contents/Resources/runtime";
  const spec = shell.hostChildSpec({
    runtimeDir: dir,
    secret: "install-secret-0123456789abcdef",
    readyFile: "/tmp/ready-port.txt",
    desktopPortFile: "/tmp/desktop-port.txt",
    env: { PATH: "/usr/bin" },
    logsDir: "/Users/alex/Library/Logs/StarParty",
    home: "/Users/alex/Library/Application Support/StarParty",
  });
  assert.equal(spec.command, dir + "/python/bin/python3");
  assert.deepEqual(spec.args, [dir + "/launch_host.py", "--no-browser"]);
  assert.equal(spec.options.stdio, "ignore");
  assert.equal(spec.options.detached, true);
  assert.equal(spec.options.env.STARPARTY_DESKTOP, "1");
  assert.equal(spec.options.env.STARPARTY_PLATFORM, "macos");
  assert.equal(spec.options.env.PYTHONDONTWRITEBYTECODE, "1");
  const packed = JSON.stringify({ command: spec.command, args: spec.args });
  assert.equal(packed.includes("install-secret-0123456789abcdef"), false);
  assert.equal(packed.includes("host_key"), false);
});

test("loopback sign-in never puts the secret in the URL", () => {
  const secret = "install-secret-0123456789abcdef";
  const req = shell.loopbackAuthRequest("http://127.0.0.1:8741", secret);
  assert.equal(req.url, "http://127.0.0.1:8741/api/auth/desktop");
  assert.equal(req.url.includes(secret), false);
  assert.equal(req.headers["X-StarParty-Desktop-Secret"], secret);
});

test("Intel builds default the stacker to CPU", () => {
  assert.equal(runtime.stackBackendForArch("x64"), "cpu");
  assert.equal(runtime.stackBackendForArch("arm64"), "auto");
});

test("macOS menus include quit, close, copy and paste", () => {
  const labels = JSON.stringify(shell.menuTemplate("Star Party"));
  for (const role of ["quit", "close", "copy", "paste", "cut", "selectAll"]) {
    assert.match(labels, new RegExp(role));
  }
  assert.match(labels, /Check for Updates/);
  const chrome = shell.windowChrome();
  assert.equal(chrome.titleBarStyle, "hiddenInset");
  assert.equal(chrome.frame, true);
});
