import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

test("desktop host screens include the I want to be a host GPU check", () => {
  const host = readFileSync(new URL("../app/party/host.tsx", import.meta.url), "utf8");
  const create = readFileSync(new URL("../app/party/create.tsx", import.meta.url), "utf8");
  const list = readFileSync(new URL("../src/StarboardPartyList.tsx", import.meta.url), "utf8");
  const panel = readFileSync(new URL("../src/HostReadinessPanel.tsx", import.meta.url), "utf8");
  const probe = readFileSync(new URL("../src/hostReadiness.ts", import.meta.url), "utf8");
  assert.match(host, /I want to be a host/);
  assert.match(create, /HostReadinessPanel/);
  assert.match(create, /max_party_size/);
  assert.match(list, /I want to be a host/);
  assert.match(panel, /gpu-fallback-alert/);
  assert.match(panel, /Max party size/);
  assert.match(probe, /\/api\/host\/readiness/);
  assert.match(panel, /313 MB/);
});
