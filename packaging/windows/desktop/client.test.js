"use strict";

// Client discovery and frame pull. These fail while the desktop window has no SMB
// bridge and Find ASIAIR cannot see a station-mode ASIAIR (asiair.local / asiair.lan /24).

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const { EventEmitter } = require("node:events");
const client = require("./client");

const HERE = __dirname;

test("station mode: manual IP, then asiair.local, asiair.lan, then a /24 on port 445", async () => {
  const calls = [];
  const open = new Set(["192.168.77.200:445", "192.168.77.50:445"]);
  let bonjour = false;
  const { hosts, steps } = await client.discoverCandidates({
    manualHost: "192.168.77.200",
    localIps: ["192.168.77.10"],
    probe: async (host, port) => {
      calls.push(`${host}:${port}`);
      return open.has(`${host}:${port}`);
    },
    resolve: async (name) => (name === "asiair.lan" ? "192.168.77.200" : null),
    bonjour: async () => { bonjour = true; return [{ host: "10.1.1.1", port: 445 }]; },
    sweepWorkers: 8,
    sweepTimeoutMs: 1,
    probeTimeoutMs: 1,
  });
  assert.equal(bonjour, false);
  assert.equal(hosts[0].host, "192.168.77.200");
  assert.equal(hosts[0].via, "manual");
  assert.equal(hosts[0].port, 445);
  assert.ok(hosts.some((h) => h.via === "mdns" && h.name === "asiair.lan"));
  assert.ok(hosts.some((h) => h.host === "192.168.77.50" && h.via === "subnet"));
  assert.ok(steps.some((s) => s.host === "asiair.local" && s.ok === false));
  assert.equal(calls.some((c) => c.startsWith("10.1.1.1")), false);
});

test("SMB target must be a private LAN address on port 445", async () => {
  assert.deepEqual(
    await client.vetSmbTarget("192.168.77.200", 445),
    { ok: true, address: "192.168.77.200", port: 445 },
  );
  assert.equal((await client.vetSmbTarget("8.8.8.8", 445)).ok, false);
  assert.equal((await client.vetSmbTarget("192.168.77.200", 139)).ok, false);
  const named = await client.vetSmbTarget("asiair.local", 445, async () => [{ address: "192.168.77.200", family: 4 }]);
  assert.deepEqual(named, { ok: true, address: "192.168.77.200", port: 445 });
  const pub = await client.vetSmbTarget("asiair.local", 445, async () => [{ address: "1.2.3.4", family: 4 }]);
  assert.equal(pub.ok, false);
});

test("a mocked SMB share pulls only the new light", () => {
  const light = Buffer.from("SIMPLE  =                    T / new light");
  const share = {
    list() {
      return [
        { path: "Autorun/Light/M13/old.fit", name: "old.fit", mtime: 1_000 },
        { path: "Autorun/Dark/Dark_1.fit", name: "Dark_1.fit", mtime: 9_000_000 },
        { path: "Autorun/Light/M13/Light_M13_30.0s_Bin1_gain100_20261204-013000_0002.fit", name: "Light_M13_30.0s_Bin1_gain100_20261204-013000_0002.fit", mtime: 5_000_000 },
        { path: "Autorun/Light/M13/Light_M13_0003.xisf", name: "Light_M13_0003.xisf", mtime: 5_100_000 },
        { path: "Autorun/Light/M13/Light_M13_0004.tif", name: "Light_M13_0004.tif", mtime: 5_200_000 },
      ];
    },
    read(p) {
      assert.ok([
        "Autorun/Light/M13/Light_M13_30.0s_Bin1_gain100_20261204-013000_0002.fit",
        "Autorun/Light/M13/Light_M13_0003.xisf",
        "Autorun/Light/M13/Light_M13_0004.tif",
      ].includes(p));
      return light;
    },
  };
  const watch = { goLiveAt: 4_000_000, seen: ["Autorun/Light/M13/old.fit"] };
  const pulled = client.pullNewFrames(share, watch);
  assert.equal(pulled.length, 3);
  assert.deepEqual(pulled.map((row) => row.name), [
    "Light_M13_30.0s_Bin1_gain100_20261204-013000_0002.fit",
    "Light_M13_0003.xisf",
    "Light_M13_0004.tif",
  ]);
  assert.equal(Buffer.compare(pulled[0].bytes, light), 0);
  assert.equal(watch.seen.includes(pulled[0].path), true);
});

test("the bridge delivers bytes from the share and refuses to dial a public address", async () => {
  const socket = new EventEmitter();
  const written = [];
  socket.write = (buf) => { written.push(Buffer.from(buf)); };
  socket.destroy = () => { socket.emit("close"); };
  const bridge = client.attachBridge(socket);
  assert.equal(bridge.hello(), "open");
  const chunk = Buffer.from("SMB2FRAME");
  socket.emit("data", chunk);
  assert.equal(Buffer.compare(bridge.takeBinary()[0], chunk), 0);
  bridge.write(Buffer.from("negotiate"));
  assert.equal(written[0].toString(), "negotiate");
  const refused = await client.connectVetted("8.8.8.8", 445, async () => {
    throw new Error("should not dial");
  });
  assert.equal(refused.ok, false);
});

test("the page shell is the v5 client: live server, SMB bridge, no local host", () => {
  const html = client.pageShell("https://app.polaroystarparty.com");
  assert.match(html, /__STARPARTY_MAC_LAUNCHER__/);
  assert.match(html, /"smbBridge":"same-origin"/);
  assert.match(html, /https:\/\/app\.polaroystarparty\.com/);
  assert.equal(html.includes("__STARPARTY_SAME_ORIGIN__"), false);
  assert.match(html, /smb-bridge/);
  assert.match(html, /sp-asiair-ip/);
  assert.match(html, /sp-night/);
  assert.equal(/8741|localhost|trycloudflare|pythonw|127\.0\.0\.1/.test(html), false);
  assert.deepEqual(client.firewallRules(), []);
  assert.equal(client.appMode({}), "client");
  assert.equal(client.appMode({ STARPARTY_MODE: "host" }), "host");
  assert.equal(client.APP_ID, "com.polaroytech.starparty");
});

test("client sources and the installer have no local-host strings and add no firewall rule", () => {
  const files = ["client.js", "client-preload.js", "installer-client.nsi", "build_client.sh"];
  for (const name of files) {
    const text = fs.readFileSync(path.join(HERE, name), "utf8");
    assert.equal(/8741|localhost|trycloudflare|pythonw|127\.0\.0\.1/.test(text), false, name);
  }
  const nsi = fs.readFileSync(path.join(HERE, "installer-client.nsi"), "utf8");
  assert.match(nsi, /RequestExecutionLevel user/);
  assert.match(nsi, /StarPartySetup-Client\.exe/);
  assert.match(nsi, /com\.polaroytech\.starparty/);
  assert.match(nsi, /VIAddVersionKey "CompanyName" "Polaroy Technologies LLC"/);
  assert.match(nsi, /"Publisher" "Polaroy Technologies LLC"/);
  assert.match(nsi, /"HelpLink" "https:\/\/polaroytech\.com"/);
  assert.equal(/advfirewall|netsh|New-NetFirewallRule/.test(nsi), false);
  const main = fs.readFileSync(path.join(HERE, "client-main.js"), "utf8");
  assert.match(main, /CalculateNativeWinOcclusion/);
  assert.match(main, /new Tray/);
  assert.match(main, /Restore previous host/);
  assert.match(main, /--restore-host/);
  assert.match(main, /Sign in again/);
  assert.match(main, /clearSignIn/);
  assert.match(main, /child\.on\("exit"[\s\S]*desktopPortFile/);
  const boot = main.slice(main.indexOf("async function boot"));
  const guard = boot.indexOf("if (!applyOverlay(runtimeDir).ok) return;");
  const spawn = boot.indexOf("hostChildSpec");
  assert.ok(guard >= 0 && spawn > guard);
  assert.equal(/\.on\("close",/.test(main), false);
});
