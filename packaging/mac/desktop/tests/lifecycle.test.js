"use strict";

const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const test = require("node:test");
const shell = require("../shell");
const runtime = require("../runtime");

test("a crash restarts the host and quit does not", () => {
  const spawned = [];
  let n = 0;
  const sup = shell.createSupervisor({
    spec: { command: "python3", args: ["launch_host.py"], options: { stdio: "ignore" } },
    spawn() {
      const child = new EventEmitter();
      child.pid = ++n;
      spawned.push(child);
      return child;
    },
    kill(child) {
      child.killed = true;
      child.emit("exit", 0);
    },
    schedule(fn) { fn(); },
  });
  sup.start();
  assert.equal(sup.starts, 1);
  spawned[0].emit("exit", 1);
  assert.equal(sup.starts, 2);
  sup.stop();
  assert.equal(spawned[1].killed, true);
  const afterQuit = sup.starts;
  spawned[1].emit("exit", 1);
  assert.equal(sup.starts, afterQuit);
});

test("stop uses SIGTERM on the host process group", () => {
  assert.deepEqual(runtime.stopPlan(42), { pid: 42, signal: "SIGTERM", group: true });
});

test("main.js starts one instance, hides on close, and stops the host on quit", () => {
  const fs = require("node:fs");
  const path = require("node:path");
  const src = fs.readFileSync(path.join(__dirname, "..", "main.js"), "utf8");
  assert.equal((src.match(/requestSingleInstanceLock/g) || []).length, 1);
  const child = fs.readFileSync(path.join(__dirname, "..", "shell.js"), "utf8");
  assert.match(child, /STARPARTY_DESKTOP/);
  assert.match(src, /before-quit/);
  assert.match(src, /win\.hide/);
  assert.match(src, /activate/);
  assert.equal(src.includes("host_key"), false);
  assert.equal(src.includes("secrets.json"), false);
  assert.equal(src.includes("open_browser"), false);
  assert.equal(src.includes("Start Star Party.command"), false);
});
