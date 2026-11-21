// Unit tests: lights strictly first, read/upload pipelining, the queue's light priority, upload timeouts, telemetry scrub.
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { runLightsFirst } from "../src/asiair/pipeline";
import { AsiairSync, MemorySyncStore } from "../src/asiair/sync";
import { nodeSink } from "../src/asiair/node/fs";
import { MemoryQueueStore, UploadQueue, uploadTimeoutMs, type UploadItem } from "../src/asiair/uploadQueue";
import { scrub } from "../src/diag";

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

test("runLightsFirst: calibration is not even read until every light is drained", async () => {
  const log: string[] = [];
  const files = [{ n: "B1", frameType: "bias" }, { n: "L1" }, { n: "F1", frameType: "flat" }, { n: "L2", frameType: "light" }, { n: "D1", frameType: "dark" }];
  const ok = await runLightsFirst(files, {
    copy: async (subs, phase) => { log.push(`copy:${phase}:${subs.map((s) => s.n).join(",")}`); return true; },
    drain: async (phase) => { log.push(`drain:${phase}`); },
  });
  assert.equal(ok, true);
  assert.deepEqual(log, ["copy:lights:L1,L2", "drain:lights", "copy:calibration:B1,F1,D1", "drain:calibration"]);
});

test("runLightsFirst: a stopped light copy never starts calibration", async () => {
  const log: string[] = [];
  const ok = await runLightsFirst([{ frameType: "dark" }, {}], {
    copy: async (_s, phase) => { log.push(phase); return false; },
    drain: async () => { log.push("drain"); },
  });
  assert.equal(ok, false);
  assert.deepEqual(log, ["lights"]);
});

test("queue sends lights before calibration even when calibration was queued first", async () => {
  const sent: string[] = [];
  const q = new UploadQueue(new MemoryQueueStore(), async (i) => { sent.push(i.filename); return { status: 200, body: { sub: { id: i.filename } } }; });
  await q.enqueue({ sourceKey: "d1", localPath: "x", filename: "D1", stackId: "s", frameType: "dark" });
  await q.enqueue({ sourceKey: "f1", localPath: "x", filename: "F1", stackId: "s", frameType: "flat" });
  await q.enqueue({ sourceKey: "l1", localPath: "x", filename: "L1", stackId: "s" });
  await q.enqueue({ sourceKey: "b1", localPath: "x", filename: "B1", stackId: "s", frameType: "bias" });
  await q.enqueue({ sourceKey: "l2", localPath: "x", filename: "L2", stackId: "s", frameType: "light" });
  await q.pump();
  assert.deepEqual(sent, ["L1", "L2", "B1", "D1", "F1"]);
});

test("queue: an item added while a pass runs is sent in the same pass, lights first", async () => {
  const sent: string[] = [];
  let q!: UploadQueue;
  q = new UploadQueue(new MemoryQueueStore(), async (i) => {
    sent.push(i.filename);
    if (i.filename === "D1") await q.enqueue({ sourceKey: "l9", localPath: "x", filename: "L9", stackId: "s" });
    return { status: 200, body: {} };
  });
  await q.enqueue({ sourceKey: "d1", localPath: "x", filename: "D1", stackId: "s", frameType: "dark" });
  await q.enqueue({ sourceKey: "d2", localPath: "x", filename: "D2", stackId: "s", frameType: "dark" });
  await q.pump();
  assert.deepEqual(sent, ["D1", "L9", "D2"]);
});

test("upload timeout scales with file size (50 MB no longer cut off at 2 minutes)", () => {
  assert.equal(uploadTimeoutMs(undefined), 120000);
  assert.ok(uploadTimeoutMs(52_188_480) >= 120000 + 500_000);
});

// A fake ASIAIR share: files of `size` bytes served at a fixed rate, so read and upload overlap is observable.
function fakeConn(files: Record<string, number>, bytesPerMs: number) {
  const mtime = 1_700_000_000_000;
  const header = (size: number) => {
    const cards = ["SIMPLE  =                    T", "BITPIX  =                    8", "NAXIS   =                    1", `NAXIS1  = ${String(size - 2880).padStart(20)}`, "END"];
    const h = new Uint8Array(2880).fill(32);
    cards.forEach((c, i) => h.set(new TextEncoder().encode(c), i * 80));
    return h;
  };
  const tree = {
    stat: async (p: string) => ({ size: files[p], mtime }),
    openRead: async (p: string) => {
      const size = files[p];
      const read = async (off: number, len: number) => {
        const n = Math.max(0, Math.min(len, size - off));
        await sleep(Math.ceil(n / bytesPerMs));
        const out = new Uint8Array(n);
        if (off < 2880) out.set(header(size).subarray(off, Math.min(2880, off + n)));
        return out;
      };
      return {
        size, mtime, read,
        readRange: async (from: number, end: number, onChunk: (b: Uint8Array, at: number) => Promise<void> | void) => {
          for (let at = from; at < end; at += 65536) await onChunk(await read(at, Math.min(65536, end - at)), at);
          return end;
        },
        close: async () => {},
      };
    },
  };
  return { withTree: async (_share: string, fn: (t: any) => any) => fn(tree), tree: async () => tree, drop: () => {} } as any;
}

test("pipeline: light 1 uploads while light 2 is read; calibration read only after both lights are on the server", async () => {
  const size = 2880 * 100; // 288 KB
  const files: Record<string, number> = { "L/1.fit": size, "L/2.fit": size, "C/dark1.fit": size };
  const conn = fakeConn(files, 2000); // ~150 ms per file
  const events: { t: number; what: string }[] = [];
  const t0 = Date.now();
  const ev = (what: string) => events.push({ t: Date.now() - t0, what });
  const q = new UploadQueue(new MemoryQueueStore(), async (i: UploadItem) => {
    ev(`up-start:${i.filename}`);
    await sleep(200);
    ev(`up-end:${i.filename}`);
    return { status: 200, body: {} };
  });
  const sync = new AsiairSync(conn, new MemorySyncStore(), nodeSink, {
    localRoot: mkdtempSync(join(tmpdir(), "pipe-")), settleMs: 0,
    onFileStart: (s) => ev(`read-start:${s.name}`),
    onFileDone: async (entry, s) => {
      ev(`read-end:${s.name}`);
      await q.enqueue({ sourceKey: entry.key, localPath: entry.localPath!, filename: s.name, stackId: "s", frameType: (s.frameType ?? "light") as any });
      void q.pump();
    },
  });
  const mk = (path: string, frameType?: string) => ({ share: "S", root: "", target: "", path, name: path.split("/")[1], size: files[path], mtime: 1_700_000_000_000, capturedAt: 0, night: "", meta: {}, frameType } as any);
  const all = [mk("C/dark1.fit", "dark"), mk("L/1.fit"), mk("L/2.fit")];
  await runLightsFirst(all, {
    copy: async (subs) => { await sync.syncOnce(subs); return true; },
    drain: async () => { for (let i = 0; i < 10; i++) { await q.pump(); if (!q.items.some((x) => x.state === "queued")) break; } },
  });
  const at = (w: string) => events.find((e) => e.what === w)!.t;
  // Overlap: light 2's read started before light 1's upload finished.
  assert.ok(at("read-start:2.fit") < at("up-end:1.fit"), JSON.stringify(events));
  // Calibration is not read until both lights are uploaded.
  assert.ok(at("read-start:dark1.fit") >= at("up-end:2.fit"), JSON.stringify(events));
  assert.ok(at("read-start:dark1.fit") >= at("up-end:1.fit"));
  assert.deepEqual(events.filter((e) => e.what.startsWith("up-start")).map((e) => e.what), ["up-start:1.fit", "up-start:2.fit", "up-start:dark1.fit"]);
});

test("telemetry scrub drops token-like fields and values", () => {
  const out = scrub({ token: "abc", Authorization: "Bearer xyz", layer: "secure", tokenSent: true, error: "401 Bearer eyJabc.def.ghi bad", file: "L1.fit" });
  assert.equal(out.token, undefined);
  assert.equal(out.Authorization, undefined);
  assert.equal(out.layer, "secure");
  assert.equal(out.tokenSent, true);
  assert.ok(!String(out.error).includes("eyJ"));
  assert.ok(!String(out.error).includes("xyz"));
});

test("queue restarts on its own after a failure (no foreground / network event needed)", async () => {
  let up = false;
  const sent: string[] = [];
  const q = new UploadQueue(new MemoryQueueStore(), async (i) => {
    if (!up) throw new Error("fetch failed");
    sent.push(i.filename);
    return { status: 202, body: { sub: { id: "p1", status: "processing" } } };
  }, { baseDelayMs: 300, maxDelayMs: 600 });
  await q.enqueue({ sourceKey: "l1", localPath: "x", filename: "L1", stackId: "s" });
  await q.pump();
  assert.equal(q.items[0].state, "queued");
  up = true; // server back; nobody calls pump()
  for (let i = 0; i < 40 && (q.items[0].state as string) !== "done"; i++) await sleep(100);
  q.stop();
  assert.equal(q.items[0].state, "done");
  assert.deepEqual(sent, ["L1"]);
});

test("queue: a 5xx backs off and is retried by the timer too", async () => {
  let n = 0;
  const q = new UploadQueue(new MemoryQueueStore(), async () => (++n < 3 ? { status: 503, body: {} } : { status: 200, body: {} }), { baseDelayMs: 200, maxDelayMs: 300 });
  await q.enqueue({ sourceKey: "l1", localPath: "x", filename: "L1", stackId: "s" }); // enqueue alone schedules a pass
  for (let i = 0; i < 40 && q.items[0].state !== "done"; i++) await sleep(100);
  q.stop();
  assert.equal(q.items[0].state, "done");
  assert.equal(n, 3);
});

test("cancelJob aborts the upload in flight and drops the job's queued files; done files stay", async () => {
  const started: string[] = [];
  let aborted = false;
  const q = new UploadQueue(new MemoryQueueStore(), (i, signal) => new Promise((resolve, reject) => {
    started.push(i.filename);
    if (i.filename === "L1" || i.filename === "O1") return resolve({ status: 200, body: {} });
    signal?.addEventListener("abort", () => { aborted = true; reject(new Error("cancelled")); });
  }));
  await q.enqueue({ sourceKey: "l1", localPath: "x", filename: "L1", stackId: "s", jobId: "A" });
  await q.enqueue({ sourceKey: "l2", localPath: "x", filename: "L2", stackId: "s", jobId: "A" });
  await q.enqueue({ sourceKey: "d1", localPath: "x", filename: "D1", stackId: "s", jobId: "A", frameType: "dark" });
  await q.enqueue({ sourceKey: "o1", localPath: "x", filename: "O1", stackId: "s", jobId: "B" });
  const pass = q.pump();
  for (let i = 0; i < 50 && !started.includes("L2"); i++) await sleep(10);
  const dropped = await q.cancelJob("A");
  await pass;
  q.stop();
  assert.equal(aborted, true);
  assert.equal(dropped, 2); // L2 (in flight) + D1 (queued)
  assert.equal(q.items.find((i) => i.filename === "L1")?.state, "done");
  assert.ok(q.items.some((i) => i.filename === "O1")); // another job's file is untouched
  assert.ok(!q.items.some((i) => i.jobId === "A" && i.state !== "done"));
  assert.ok(!started.includes("D1"));
});

test("sender passes an upload_id and honours the abort signal", async () => {
  const { httpSender } = await import("../src/asiair/uploadQueue");
  let form: FormData | null = null;
  const send = httpSender({ baseUrl: () => "http://api", filePart: () => new Blob([new Uint8Array(4)]),
    fetchImpl: (async (_u: string, init: any) => { form = init.body; if (init.signal?.aborted) throw new Error("aborted"); return new Response("{}", { status: 202 }); }) as any });
  const item = { id: "abc-1", sourceKey: "k", localPath: "x", filename: "L.fit", stackId: "s", rig: "asiair", state: "queued", attempts: 0, nextAt: 0, addedAt: 0 } as UploadItem;
  const r = await send(item);
  assert.equal(r.status, 202);
  assert.equal(form!.get("upload_id"), "abc-1");
  const c = new AbortController(); c.abort();
  await assert.rejects(send(item, c.signal));
});
