// End-to-end: the app's pure-TS ASIAIR layer against a real Samba server laid
// out like an ASIAIR (scripts/asiair_sim.py) and the real engine upload API
// (backend/app/engine_routes.py via backend/tests/asiair_e2e_server.py).
//
// Needs sudo (smbd on port 445, loopback alias 10.0.0.1). Run:
//   cd mobile && npm run test:asiair
import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { createHash } from "node:crypto";
import { appendFileSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync, openSync, closeSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";

import { DIALECTS, SmbClient } from "../src/asiair/smb/client";
import { nodeConnector as rawConnector } from "../src/asiair/smb/transport-node";
import type { Connector, Transport } from "../src/asiair/smb/transport";
import { discoverAsiair, ASIAIR_GATEWAY } from "../src/asiair/discovery";
import { AsiairConnection } from "../src/asiair/connection";
import { groupSubs, listLights, readHeaders } from "../src/asiair/listing";
import { AsiairSync, MemorySyncStore, subKey, type FileResult } from "../src/asiair/sync";
import { httpSender, UploadQueue } from "../src/asiair/uploadQueue";
import { LiveWatcher } from "../src/asiair/live";
import { nodeSink, JsonQueueStore, JsonSyncStore } from "../src/asiair/node/fs";

const REPO = fileURLToPath(new URL("../../", import.meta.url));
const PY = process.env.ASIAIR_PY ?? "/workspace/astro/venv/bin/python";
const SIM = "/tmp/asiair-sim";
const EMMC = `${SIM}/shares/emmc`;
const PUBLIC = join(REPO, "backend/tests/data/public");
const PORT = Number(process.env.ASIAIR_E2E_PORT ?? 8799);
const SERVER = `http://127.0.0.1:${PORT}`;
const work = mkdtempSync(join(tmpdir(), "asiair-e2e-"));
let server: ChildProcess | null = null;
let snapshotBefore: Record<string, string> = {};
// Every socket the tests open, so a failed assertion can't leave one holding the process open.
const sockets: Transport[] = [];
const nodeConnector: Connector = async (h, p, t) => {
  const s = await rawConnector(h, p, t);
  sockets.push(s);
  return s;
};

const sha = (b: Uint8Array | Buffer) => createHash("sha256").update(b).digest("hex");
const shaFile = (p: string) => sha(readFileSync(p));
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

function snapshot(root: string): Record<string, string> {
  const out: Record<string, string> = {};
  const walk = (d: string) => {
    for (const e of readdirSync(d, { withFileTypes: true })) {
      const p = join(d, e.name);
      if (e.isDirectory()) walk(p);
      else {
        const s = statSync(p);
        out[relative(root, p)] = `${s.size}:${s.mtimeMs}:${shaFile(p)}`;
      }
    }
  };
  walk(root);
  return out;
}

async function api(path: string, user: string, init: RequestInit = {}) {
  const res = await fetch(SERVER + path, { ...init, headers: { "x-test-user": user, "content-type": "application/json", ...(init.headers as any) } });
  return { status: res.status, body: await res.json() };
}

before(async () => {
  const r = spawnSync(PY, [join(REPO, "scripts/asiair_sim.py"), "start"], { encoding: "utf8" });
  assert.equal(r.status, 0, r.stdout + r.stderr);
  snapshotBefore = snapshot(`${SIM}/shares`);
  server = spawn(PY, [join(REPO, "backend/tests/asiair_e2e_server.py"), String(PORT)], {
    env: { ...process.env, STACKS_DIR: join(work, "stacks"), PYTHONPATH: join(REPO, "backend") },
    stdio: ["ignore", "inherit", "inherit"],
  });
  for (let i = 0; i < 100; i++) {
    try {
      if ((await fetch(`${SERVER}/api/health`)).ok) return;
    } catch {}
    await sleep(200);
  }
  throw new Error("engine test server did not start");
});

after(() => {
  for (const s of sockets) s.close();
  server?.kill();
  if (!process.env.ASIAIR_KEEP_SIM) spawnSync(PY, [join(REPO, "scripts/asiair_sim.py"), "stop"]);
  rmSync(work, { recursive: true, force: true });
});

test("SMB: every dialect 2.0.2..3.1.1, guest and anonymous, byte-exact read", async () => {
  const want = shaFile(join(PUBLIC, "M13_blue_0001.fits"));
  for (const credentials of [[{ kind: "user", user: "guest", password: "" }], [{ kind: "anonymous" }]] as const) {
    for (const d of DIALECTS) {
      const c = await SmbClient.connect(nodeConnector, ASIAIR_GATEWAY, 445, { dialects: [d], credentials: credentials as any });
      assert.equal(c.dialect, d);
      const t = await c.treeConnect("EMMC Images");
      const f = await t.openRead("Autorun/Light/M13/Light_M13_5.0s_Bin1_gain0_20261113-221501_-10.0C_0001.fit");
      const parts: Uint8Array[] = [];
      await f.readRange(0, f.size, (b) => { parts.push(b); });
      await f.close();
      assert.equal(sha(Buffer.concat(parts)), want, `dialect ${d.toString(16)} ${credentials[0].kind}`);
      await t.disconnect();
      await c.logoff();
      c.close();
    }
  }
});

test("SMB client has no write path (read-only by construction)", () => {
  const src = readFileSync(join(REPO, "mobile/src/asiair/smb/client.ts"), "utf8");
  const cmd = src.match(/const CMD = \{([^}]*)\}/)![1];
  for (const bad of ["WRITE", "SET_INFO", "IOCTL", "LOCK", "FLUSH"]) assert.ok(!cmd.includes(bad), bad);
  assert.match(src, /\.u32\(FILE_OPEN\) \/\/ open existing only; never create/);
});

test("discovery: on an ASIAIR_ hotspot it finds 10.0.0.1 and enumerates the ASIAIR shares", async () => {
  const { found, steps } = await discoverAsiair({ connector: nodeConnector, ssid: "ASIAIR_7F2A" });
  assert.ok(found, JSON.stringify(steps));
  assert.equal(found!.host, "10.0.0.1");
  assert.equal(found!.via, "hotspot");
  assert.deepEqual(found!.shares, ["EMMC Images", "Udisk Images", "Images", "Samba"]);
  assert.ok(found!.guest);
  await found!.connection.close();
});

test("discovery: Bonjour result that is a NAS (decoy) is rejected, the ASIAIR is found", async () => {
  const { found, steps } = await discoverAsiair({
    connector: nodeConnector,
    ssid: null,
    gateway: "127.0.0.99",
    bonjour: async () => [{ host: "127.0.0.22", name: "Living Room NAS" }, { host: "127.0.0.23", name: "smb-7f2a" }],
    mdnsNames: [],
    subnet: false,
  });
  assert.equal(found?.host, "127.0.0.23", JSON.stringify(steps));
  assert.equal(found?.via, "bonjour");
  const decoy = steps.find((s) => s.host === "127.0.0.22");
  assert.ok(decoy && !decoy.ok && /not an ASIAIR/.test(decoy.detail));
  await found!.connection.close();
});

test("discovery: subnet probe of port 445 skips the decoy and finds the ASIAIR", async () => {
  const { found, steps } = await discoverAsiair({ connector: nodeConnector, gateway: "127.0.0.99", mdnsNames: [], localIp: "127.0.0.5", probeTimeoutMs: 500 });
  assert.equal(found?.host, "127.0.0.23", JSON.stringify(steps));
  assert.equal(found?.via, "subnet");
  assert.ok(steps.some((s) => s.host === "127.0.0.22" && !s.ok));
  await found!.connection.close();
});

test("discovery: manual IP, and nothing found reports every step", async () => {
  const m = await discoverAsiair({ connector: nodeConnector, manualHost: "127.0.0.23", mdnsNames: [] });
  assert.equal(m.found?.via, "manual");
  await m.found!.connection.close();
  const none = await discoverAsiair({ connector: nodeConnector, gateway: "127.0.0.99", mdnsNames: [], localIp: null, probeTimeoutMs: 300 });
  assert.equal(none.found, null);
  assert.ok(none.steps.length >= 1);
});

test("listing: Light folders only, grouped by target and night, headers from the first block", async () => {
  const conn = new AsiairConnection(nodeConnector, ASIAIR_GATEWAY);
  const subs = await listLights(conn, "EMMC Images");
  const names = subs.map((s) => s.path).sort();
  assert.equal(subs.length, 6, names.join("\n"));
  assert.ok(names.every((p) => /\/Light\//.test(p) && !/Preview|Stacked|Dark|Flat|Bias|notes/.test(p)));
  const groups = groupSubs(subs);
  const m13 = groups.find((g) => g.target === "M13")!;
  const m42 = groups.find((g) => g.target === "M42")!;
  assert.equal(m13.count, 4);
  assert.equal(m13.bytes, 4 * 2900160);
  assert.equal(m13.night, "2026-11-13");
  assert.equal(m13.exposureSec, 20);
  assert.equal(m42.count, 2);
  await readHeaders(conn, subs);
  const h = subs.find((s) => s.target === "M42")!;
  assert.ok(h.headerRead);
  assert.equal(h.meta.exptime, 60);
  assert.equal(typeof h.meta.gain, "number");
  assert.equal(typeof h.meta.ccdTemp, "number");
  assert.ok(h.meta.dateObs);
  const usb = await listLights(conn, "Udisk Images");
  assert.deepEqual(usb.map((s) => s.target), ["HorseHead"]);
  await conn.close();
});

test("incremental download: copies each finished sub once, byte-exact", async () => {
  const conn = new AsiairConnection(nodeConnector, ASIAIR_GATEWAY);
  const store = new JsonSyncStore(join(work, "sync1.json"));
  const local = join(work, "phone1");
  let progress = 0;
  const sync = new AsiairSync(conn, store, nodeSink, { localRoot: local, settleMs: 200, onProgress: () => { progress++; } });
  const subs = await listLights(conn, "EMMC Images");
  const r1 = await sync.syncOnce(subs);
  assert.deepEqual(r1.map((r) => r.outcome).sort(), Array(6).fill("downloaded"));
  for (const r of r1) assert.equal(shaFile(r.entry!.localPath!), shaFile(join(EMMC, r.sub.path)));
  assert.ok(progress > 0);
  // Second pass (and a fresh store loaded from disk, as after an app restart): nothing is pulled again.
  progress = 0;
  const sync2 = new AsiairSync(conn, new JsonSyncStore(join(work, "sync1.json")), nodeSink, { localRoot: local, settleMs: 200, onProgress: () => { progress++; } });
  const r2 = await sync2.syncOnce(await listLights(conn, "EMMC Images"));
  assert.deepEqual(r2.map((r) => r.outcome), Array(6).fill("already"));
  assert.equal(progress, 0);
  await conn.close();
});

test("resumable: an interrupted copy continues from the bytes already on the phone", async () => {
  const conn = new AsiairConnection(nodeConnector, ASIAIR_GATEWAY, 445, { maxReadChunk: 65536 });
  const store = new MemorySyncStore();
  const local = join(work, "phone2");
  const signal = { aborted: false };
  const subs = (await listLights(conn, "EMMC Images")).filter((s) => s.target === "M13").slice(0, 1);
  const s1 = new AsiairSync(conn, store, nodeSink, { localRoot: local, settleMs: 0, window: 1, signal, onProgress: (p) => { if (p.bytes >= 5 * 65536) signal.aborted = true; } });
  const r1 = await s1.syncOnce(subs);
  assert.equal(r1[0].outcome, "aborted");
  const part = s1.localPathFor(subs[0]) + ".part";
  const partial = statSync(part).size;
  assert.ok(partial >= 5 * 65536 && partial < subs[0].size, String(partial));
  assert.equal(store.get(subKey(subs[0]))!.state, "partial");
  let firstSeen = -1;
  const s2 = new AsiairSync(conn, store, nodeSink, { localRoot: local, settleMs: 0, onProgress: (p) => { if (firstSeen < 0) firstSeen = p.bytes; } });
  const r2 = await s2.syncOnce(subs);
  assert.equal(r2[0].outcome, "resumed");
  assert.ok(firstSeen > partial, "resumed after the partial bytes, not from zero");
  assert.equal(shaFile(r2[0].entry!.localPath!), shaFile(join(PUBLIC, "M13_blue_0001.fits")));
  await conn.close();
});

test("hotspot drop mid-copy: reconnects once and resumes from the partial bytes", async () => {
  const mine: Transport[] = [];
  const tracking: Connector = async (h, p, t) => { const s = await nodeConnector(h, p, t); mine.push(s); return s; };
  const conn = new AsiairConnection(tracking, ASIAIR_GATEWAY, 445, { maxReadChunk: 65536 });
  const subs = (await listLights(conn, "EMMC Images")).filter((s) => s.target === "M13").slice(1, 2);
  let dropped = false;
  const sync = new AsiairSync(conn, new MemorySyncStore(), nodeSink, {
    localRoot: join(work, "phone-drop"), settleMs: 0, window: 1,
    onProgress: (p) => { if (!dropped && p.bytes >= 8 * 65536) { dropped = true; mine[mine.length - 1].close(); } },
  });
  const r = await sync.syncOnce(subs);
  assert.ok(dropped);
  assert.equal(mine.length, 2, "one reconnect");
  assert.equal(r[0].outcome, "resumed", String(r[0].detail));
  assert.equal(shaFile(r[0].entry!.localPath!), shaFile(join(PUBLIC, "M13_blue_0002.fits")));
  await conn.close();
});

test("size-stable skip: a sub the ASIAIR is still writing is not copied until it is finished", async () => {
  const dir = join(EMMC, "Autorun/Light/GrowTest");
  mkdirSync(dir, { recursive: true });
  const file = join(dir, "Light_GrowTest_5.0s_Bin1_gain0_20261113-223000_-10.0C_0001.fit");
  const full = readFileSync(join(PUBLIC, "M13_blue_0005.fits"));
  const conn = new AsiairConnection(nodeConnector, ASIAIR_GATEWAY);
  const sync = new AsiairSync(conn, new MemorySyncStore(), nodeSink, { localRoot: join(work, "phone3"), settleMs: 600 });
  const look = async () => (await sync.syncOnce(await listLights(conn, "EMMC Images", { target: "GrowTest" })))[0];
  try {
    writeFileSync(file, full.subarray(0, 1000)); // not a whole FITS block
    let r = await look();
    assert.equal(r.outcome, "growing", String(r.detail));
    writeFileSync(file, full.subarray(0, 2880 * 100)); // whole blocks, but short of what the header promises
    r = await look();
    assert.equal(r.outcome, "growing");
    assert.match(r.detail!, /header promises 2900160/);
    // Still being appended while we look.
    const timer = setInterval(() => appendFileSync(file, full.subarray(0, 2880)), 100);
    r = await look();
    clearInterval(timer);
    assert.equal(r.outcome, "growing");
    assert.match(r.detail!, /changed while we looked|header promises/);
    writeFileSync(file, full);
    r = await look();
    assert.equal(r.outcome, "downloaded", String(r.detail));
    assert.equal(shaFile(r.entry!.localPath!), sha(full));
  } finally {
    rmSync(dir, { recursive: true, force: true });
    await conn.close();
  }
});

let stackId = "";
let queue: UploadQueue;
let liveSync: AsiairSync;

test("offline-first upload queue into the engine: buffered while offline, uploaded when back", async () => {
  const created = await api("/api/stacks", "justin", { method: "POST", body: JSON.stringify({ name: "M13 star party", party_id: 7 }) });
  assert.equal(created.status, 200, JSON.stringify(created.body));
  stackId = created.body.id;
  const lookup = await api("/api/stacks?party_id=7", "justin");
  assert.deepEqual(lookup.body.stacks.map((s: any) => s.id), [stackId]);
  assert.equal(lookup.body.stacks[0].joined, true);

  let base = "http://127.0.0.1:9"; // nothing listens: like being on the ASIAIR hotspot with no internet
  const qfile = join(work, "queue.json");
  const sender = httpSender({ baseUrl: () => base, headers: () => ({ "x-test-user": "justin" }), filePart: async (i) => new Blob([readFileSync(i.localPath)], { type: "application/fits" }), timeoutMs: 120000 });
  queue = new UploadQueue(new JsonQueueStore(qfile), sender, { baseDelayMs: 200, join: async (id) => { await api(`/api/stacks/${id}/join`, "justin", { method: "POST" }); } });
  await queue.init();
  const conn = new AsiairConnection(nodeConnector, ASIAIR_GATEWAY);
  liveSync = new AsiairSync(conn, new JsonSyncStore(join(work, "sync-live.json")), nodeSink, {
    localRoot: join(work, "phone4"),
    settleMs: 200,
    onFileDone: async (entry, sub) => { await queue.enqueue({ sourceKey: entry.key, localPath: entry.localPath!, filename: sub.name, stackId, rig: "asiair-2600mc" }); },
  });
  const r = await liveSync.syncOnce(await listLights(conn, "EMMC Images", { target: "M13" }));
  assert.equal(r.filter((x) => x.outcome === "downloaded").length, 4);
  const p1 = await queue.pump();
  assert.ok(p1.offline);
  assert.equal(queue.stats().queued, 4);
  // App restarts while still offline: the queue survives on disk.
  queue = new UploadQueue(new JsonQueueStore(qfile), sender, { baseDelayMs: 200 });
  await queue.init();
  assert.equal(queue.stats().queued, 4);
  base = SERVER; // internet is back
  const p2 = await queue.wake();
  assert.equal(p2.uploaded, 4, JSON.stringify(queue.items.map((i) => i.error)));
  assert.ok(queue.items.every((i) => i.subStatus === "accepted"), JSON.stringify(queue.items.map((i) => i.subStatus)));
  const st = await api(`/api/stacks/${stackId}`, "justin");
  assert.equal(st.body.counts.accepted, 4);
  assert.ok(st.body.outputs.fits, "engine wrote a master");
  await conn.close();
});

test("live mode: polls the active target, waits out a half-written sub, then stacks it", async () => {
  const conn = new AsiairConnection(nodeConnector, ASIAIR_GATEWAY);
  // Same store and queue as the previous test, as the app keeps them.
  liveSync = new AsiairSync(conn, new JsonSyncStore(join(work, "sync-live.json")), nodeSink, {
    localRoot: join(work, "phone4"),
    settleMs: 200,
    onFileDone: async (entry, sub) => { await queue.enqueue({ sourceKey: entry.key, localPath: entry.localPath!, filename: sub.name, stackId, rig: "asiair-2600mc" }); },
  });
  const ticks: FileResult[][] = [];
  const watcher = new LiveWatcher({ conn, sync: liveSync, queue, share: "EMMC Images", target: "M13", intervalMs: 300, onTick: (t) => ticks.push(t.results) });
  const fifth = join(EMMC, "Autorun/Light/M13/Light_M13_5.0s_Bin1_gain0_20261113-221505_-10.0C_0005.fit");
  const full = readFileSync(join(PUBLIC, "M13_blue_0005.fits"));
  watcher.start();
  try {
    await sleep(700);
    writeFileSync(fifth, full.subarray(0, 1_000_000)); // the ASIAIR starts writing sub 5
    await sleep(1200);
    appendFileSync(fifth, full.subarray(1_000_000)); // and finishes it
    for (let i = 0; i < 300 && queue.stats().done < 5; i++) await sleep(200);
  } finally {
    await watcher.stop();
    await conn.close();
    rmSync(fifth, { force: true }); // the test "shot" it; put the share back as it was
  }
  const outcomes = ticks.flat().filter((r) => r.sub.name.endsWith("0005.fit")).map((r) => r.outcome);
  assert.ok(outcomes.includes("growing"), outcomes.join(","));
  assert.ok(outcomes.includes("downloaded"), outcomes.join(","));
  assert.ok(ticks.flat().filter((r) => !r.sub.name.endsWith("0005.fit")).every((r) => r.outcome === "already"));
  assert.equal(queue.stats().done, 5);
  const st = await api(`/api/stacks/${stackId}`, "justin");
  assert.equal(st.body.counts.accepted, 5);
  const contrib = await api(`/api/stacks/${stackId}/contributions`, "justin");
  assert.ok(JSON.stringify(contrib.body).includes("justin"));
});

test("the ASIAIR share is untouched after all of the above", () => {
  const now = snapshot(`${SIM}/shares`);
  assert.deepEqual(now, snapshotBefore);
});
