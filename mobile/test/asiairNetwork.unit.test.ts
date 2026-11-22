import { test } from "node:test";
import assert from "node:assert/strict";
import { asiairNetworkProblem } from "../src/asiair/discovery";

test("no Wi-Fi: plain message, no probing", () => {
  assert.match(asiairNetworkProblem({ type: "cellular", ipAddress: "100.64.1.2" })!, /on cellular, not Wi-Fi/);
  assert.match(asiairNetworkProblem({ type: "none" })!, /no network/);
});

test("typed address outside the phone's Wi-Fi subnet", () => {
  const p = asiairNetworkProblem({ type: "wifi", ipAddress: "192.168.1.23", subnet: "255.255.255.0", ssid: "Home" }, "10.0.0.1");
  assert.match(p!, /10\.0\.0\.1 is not on this Wi-Fi \(Home\): your phone is 192\.168\.1\.23/);
  assert.equal(asiairNetworkProblem({ type: "wifi", ipAddress: "10.0.0.23", subnet: "255.255.255.0" }, "10.0.0.1"), null);
  assert.equal(asiairNetworkProblem({ type: "wifi", ipAddress: "192.168.1.23", subnet: "255.255.0.0" }, "192.168.7.9"), null);
  assert.equal(asiairNetworkProblem({ type: "wifi", ipAddress: "192.168.1.23" }, "192.168.1.40:445"), null);
});

test("unknown state or names never block (probing decides)", () => {
  assert.equal(asiairNetworkProblem(null, "10.0.0.1"), null);
  assert.equal(asiairNetworkProblem({ type: null, ipAddress: null }, "10.0.0.1"), null);
  assert.equal(asiairNetworkProblem({ type: "wifi", ipAddress: "192.168.1.23" }, "asiair.local"), null);
  assert.equal(asiairNetworkProblem({ type: "wifi", ipAddress: "192.168.1.23" }, "127.0.0.1:1455"), null);
  assert.equal(asiairNetworkProblem({ type: "wifi", ipAddress: "192.168.1.23", ssid: "Home" }), null);
});

import { discoverAsiair } from "../src/asiair/discovery";

test("manualOnly: one quick probe of the typed address, nothing else", async () => {
  const hosts: string[] = [];
  const connector = async (host: string) => { hosts.push(host); throw new Error("refused"); };
  const r = await discoverAsiair({ connector: connector as any, ssid: "ASIAIR_123", localIp: "192.168.40.170", manualHost: "192.168.1.40",
    manualOnly: true, probeTimeoutMs: 50 } as any);
  assert.equal(r.found, null);
  assert.deepEqual(hosts, ["192.168.1.40"]);
});
