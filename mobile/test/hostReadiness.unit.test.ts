import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  CPU_STACKING_FALLBACK_COPY,
  GPU_STACKING_ACTIVE_COPY,
  hostGpuStatusCopy,
} from "../src/hostGpuStatus";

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
  assert.match(panel, /gpu_stacking_active/);
  assert.match(panel, /hostGpuStatusCopy/);
  assert.match(probe, /\/api\/host\/readiness/);
  assert.match(panel, /313 MB/);
});

test("host readiness copy follows gpu_stacking_active", () => {
  assert.equal(hostGpuStatusCopy(true), GPU_STACKING_ACTIVE_COPY);
  assert.equal(hostGpuStatusCopy(true), "GPU stacking is active on this computer.");
  assert.equal(hostGpuStatusCopy(false), CPU_STACKING_FALLBACK_COPY);
  assert.equal(hostGpuStatusCopy(false), "CPU stacking fallback is active (no supported GPU detected).");
  assert.notEqual(hostGpuStatusCopy(false), GPU_STACKING_ACTIVE_COPY);
});
