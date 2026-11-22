// Unit tests: progress-based SMB timeouts, read step-down/step-up, reconnect + resume within one pass,
// per-file telemetry, and the pre-upload "never upload a partial" check.
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync, truncateSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { requestExpired, SmbClient, SmbLinkError, SmbTimeoutError, STALL_FLOOR_MS } from "../src/asiair/smb/client";
import { ReadTuner } from "../src/asiair/readTuner";
import { AsiairSync, MemorySyncStore, verifyLocalCopy } from "../src/asiair/sync";
import { nodeSink } from "../src/asiair/node/fs";
import { MemoryQueueStore, UploadQueue, type UploadItem } from "../src/asiair/uploadQueue";

const MB = 1024 * 1024;

test("requestExpired: only no progress times a request out, never total time while bytes arrive (QA P2-4)", () => {
  const base = { sentAt: 0, rate: 0.5 * 1e6, bytesAhead: 4 * MB, stallMs: STALL_FLOOR_MS };
  assert.equal(requestExpired({ ...base, now: 40_000, lastRxAt: 39_000 }), null);
  // Nothing received for 31 s: stalled.
  assert.equal(requestExpired({ ...base, now: 31_001, lastRxAt: 0 }), "stall");
  // Trickling for a long time (a deep queue ahead on a slow link): still alive.
  assert.equal(requestExpired({ ...base, now: 600_000, lastRxAt: 599_900 }), null);
  // The QA case: 52 s after send on a 9.4 MB/s link with bytes arriving: alive (was "timed out (52 s, 9.40 MB/s)").
  assert.equal(requestExpired({ now: 52_000, sentAt: 0, lastRxAt: 51_990, rate: 9.4e6, bytesAhead: 4 * MB, stallMs: 30_000 }), null);
  // Its own answer is lost: a later request was answered 31 s ago while bytes kept arriving.
  assert.equal(requestExpired({ now: 61_000, sentAt: 0, lastRxAt: 60_900, stallMs: 30_000, overtakenAt: 30_000 }), "skipped");
  assert.equal(requestExpired({ now: 50_000, sentAt: 0, lastRxAt: 49_900, stallMs: 30_000, overtakenAt: 30_000 }), null);
});

test("SmbClient.checkTimeouts: rejects only expired requests, with an SmbTimeoutError naming the reason", () => {
  const c: any = Object.create(SmbClient.prototype);
  c.pending = new Map();
  c.stallMs = 30_000; c.rxRate = 1e6; c.lastRxAt = 0; c.watchdog = null;
  const got: Record<string, unknown> = {};
  const add = (id: number, sentAt: number, expect: number) =>
    c.pending.set(id, { sentAt, expect, command: 8, resolve: () => (got[id] = "ok"), reject: (e: Error) => (got[id] = e) });
  add(1, 0, MB); add(2, 25_000, MB);
  c.checkTimeouts(31_000); // nothing received since t=0: #1 stalled 31 s, #2 only 6 s
  assert.ok(got[1] instanceof SmbTimeoutError && got[1] instanceof SmbLinkError);
  assert.match((got[1] as Error).message, /READ|request 8 timed out \(nothing received for 31 s\)/);
  assert.equal(got[2], undefined);
  assert.equal(c.pending.size, 1);
});

test("ReadTuner: 1 MB x4 -> 256 KB x2 -> 64 KB x1 on timeouts, back up after 8 MB of good reads", () => {
  const t = new ReadTuner(MB, 4);
  assert.deepEqual(t.level, { chunk: MB, window: 4 });
  assert.equal(t.stepDown(), true); assert.deepEqual(t.level, { chunk: 256 * 1024, window: 2 });
  assert.equal(t.stepDown(), true); assert.deepEqual(t.level, { chunk: 64 * 1024, window: 1 });
  assert.equal(t.stepDown(), false);
  assert.equal(t.onSuccess(7 * MB), false);
  assert.equal(t.onSuccess(MB), true); assert.equal(t.label(), "256KBx2");
  for (let i = 0; i < 8; i++) t.onSuccess(MB);
  assert.equal(t.label(), "1024KBx4");
  assert.deepEqual(new ReadTuner(64 * 1024, 4).levels, [{ chunk: 65536, window: 4 }, { chunk: 65536, window: 1 }]); // small maxRead: window only
});

// --- fake ASIAIR that drops/stalls --------------------------------------------------------------
const header = (size: number) => {
  const cards = ["SIMPLE  =                    T", "BITPIX  =                    8", "NAXIS   =                    1", `NAXIS1  = ${String(size - 2880).padStart(20)}`, "END"];
  const h = new Uint8Array(2880).fill(32);
  cards.forEach((c, i) => h.set(new TextEncoder().encode(c), i * 80));
  return h;
};
const content = (size: number) => { const b = new Uint8Array(size); for (let i = 2880; i < size; i++) b[i] = (i * 31) & 255; b.set(header(size)); return b; };

function flakyConn(data: Uint8Array, failures: { afterBytes: number; kind: "timeout" | "drop" }[]) {
  const log = { drops: 0, trees: 0, ranges: [] as { from: number; chunk: number; window: number }[] };
  const fails = [...failures];
  let served = 0;
  const tree = {
    client: { maxRead: MB },
    stat: async () => ({ size: data.length, mtime: 1_700_000_000_000 }),
    openRead: async () => ({
      size: data.length, mtime: 1_700_000_000_000,
      read: async (off: number, len: number) => data.slice(off, Math.min(data.length, off + len)),
      readRange: async (from: number, end: number, onChunk: (b: Uint8Array, at: number) => any, window = 4, chunk = MB) => {
        log.ranges.push({ from, chunk, window });
        for (let at = from; at < end; at += chunk) {
          const f = fails[0];
          if (f && served >= f.afterBytes) {
            fails.shift();
            throw f.kind === "timeout" ? new SmbTimeoutError("SMB request 8 timed out (nothing received for 31 s)") : new SmbLinkError("SMB connection lost: ECONNRESET");
          }
          const b = data.slice(at, Math.min(end, at + chunk));
          served += b.length;
          await onChunk(b, at);
        }
        return end;
      },
      close: async () => {},
    }),
  };
  const conn = {
    tree: async () => { log.trees++; return tree; },
    withTree: async (_s: string, fn: (t: any) => any) => fn(tree),
    drop: () => { log.drops++; },
  } as any;
  return { conn, log };
}

const mkSub = (size: number) => ({ share: "S", root: "", target: "", path: "Light/M42/Light_M42_240.0s_Bin1_0001.fit", name: "Light_M42_240.0s_Bin1_0001.fit", size, mtime: 1_700_000_000_000, capturedAt: 0, night: "", meta: {}, frameType: "light" }) as any;

test("sync: a READ timeout steps the read size down, reconnects and resumes from the .part offset in the same pass", async () => {
  const size = 2880 * 2000; // ~5.8 MB
  const data = content(size);
  const { conn, log } = flakyConn(data, [{ afterBytes: 2 * MB, kind: "timeout" }, { afterBytes: 3 * MB, kind: "drop" }]);
  const events: [string, any][] = [];
  const root = mkdtempSync(join(tmpdir(), "smbres-"));
  const sync = new AsiairSync(conn, new MemorySyncStore(), nodeSink, { localRoot: root, settleMs: 0, window: 4, backoffMs: () => 0, onEvent: (s, f) => events.push([s, f]) });
  const [r] = await sync.syncOnce([mkSub(size)]);
  assert.ok(r.outcome === "resumed" || r.outcome === "downloaded", r.detail ?? r.outcome);
  assert.deepEqual(new Uint8Array(readFileSync(r.entry!.localPath!)), data);
  const stages = events.map((e) => e[0]);
  assert.deepEqual(stages.filter((s) => s !== "smb_stepup"), ["smb_timeout", "smb_stepdown", "smb_reconnect", "smb_link_error", "smb_reconnect", "read_file_mbps"]);
  assert.deepEqual(events.find((e) => e[0] === "smb_stepdown")![1].to, "256KBx2");
  assert.equal(log.drops, 2);
  // Resumed where it stopped, never from 0 again; the step-down applied (256 KB x2).
  const resumes = log.ranges.filter((x, i) => i > 0 && x.from < log.ranges[i - 1].from);
  assert.equal(resumes.length, 0);
  assert.ok(log.ranges.some((x) => x.from === 2 * MB && x.chunk === 256 * 1024 && x.window === 2));
  const mbps = events.find((e) => e[0] === "read_file_mbps")![1];
  assert.equal(mbps.bytes, size); assert.equal(mbps.retries, 2);
});

test("sync: gives up after linkRetries reconnects, keeps the partial for the next pass", async () => {
  const size = 2880 * 1000;
  const fails = Array.from({ length: 10 }, () => ({ afterBytes: 0, kind: "drop" as const }));
  const { conn } = flakyConn(content(size), fails);
  const store = new MemorySyncStore();
  const sync = new AsiairSync(conn, store, nodeSink, { localRoot: mkdtempSync(join(tmpdir(), "smbres-")), settleMs: 0, linkRetries: 3, backoffMs: () => 0 });
  const [r] = await sync.syncOnce([mkSub(size)]);
  assert.equal(r.outcome, "error");
  assert.match(r.detail!, /gave up after 3 reconnects/);
});

test("sync: the retry budget is per stretch without progress, so a link dropping every few MB still finishes", async () => {
  const size = 2880 * 4000; // ~11.5 MB, a drop after every ~1.5 MB: 7 drops > linkRetries 3
  const data = content(size);
  const fails = Array.from({ length: 7 }, (_, i) => ({ afterBytes: Math.round((i + 1) * 1.5 * MB), kind: "drop" as const }));
  const { conn } = flakyConn(data, fails);
  const sync = new AsiairSync(conn, new MemorySyncStore(), nodeSink, { localRoot: mkdtempSync(join(tmpdir(), "smbres-")), settleMs: 0, linkRetries: 3, backoffMs: () => 0 });
  const [r] = await sync.syncOnce([mkSub(size)]);
  assert.ok(r.outcome === "resumed" || r.outcome === "downloaded", r.detail ?? r.outcome);
  assert.deepEqual(new Uint8Array(readFileSync(r.entry!.localPath!)), data);
});

test("verifyLocalCopy: catches a truncated copy (vs the ASIAIR size and vs the FITS header)", async () => {
  const dir = mkdtempSync(join(tmpdir(), "verify-"));
  const p = join(dir, "Light_0001.fit");
  const size = 2880 * 100;
  writeFileSync(p, content(size));
  assert.equal(await verifyLocalCopy(nodeSink, p, size), null);
  truncateSync(p, 2880 * 40);
  assert.match((await verifyLocalCopy(nodeSink, p, size))!, /truncated on the phone \(0\.1 of 0\.3 MB\); re-copying/);
  // Listing size agrees with the local file but the header promises more (the ASIAIR listed a partial).
  assert.match((await verifyLocalCopy(nodeSink, p, 2880 * 40))!, /FITS header promises 0\.3 MB/);
  assert.match((await verifyLocalCopy(nodeSink, join(dir, "nope.fit"), size))!, /missing on the phone/);
});

test("queue: an item failing the pre-upload check is never sent; onVerifyFail gets the reason", async () => {
  const sent: string[] = [];
  const bad: string[] = [];
  const q = new UploadQueue(new MemoryQueueStore(), async (i: UploadItem) => { sent.push(i.filename); return { status: 200, body: {} }; }, {
    verify: async (i) => (i.filename === "short.fit" ? "short.fit is truncated on the phone (12.0 of 49.8 MB); re-copying it from the ASIAIR" : null),
    onVerifyFail: (i, why) => { bad.push(`${i.filename}: ${why}`); },
  });
  await q.init();
  await q.enqueue({ sourceKey: "a", localPath: "/x/short.fit", filename: "short.fit", stackId: "s", frameType: "light" } as any);
  await q.enqueue({ sourceKey: "b", localPath: "/x/ok.fit", filename: "ok.fit", stackId: "s", frameType: "light" } as any);
  await q.pump();
  assert.deepEqual(sent, ["ok.fit"]);
  assert.equal(bad.length, 1); assert.match(bad[0], /truncated on the phone/);
  assert.equal(q.items.some((i) => i.filename === "short.fit"), false); // dropped so the re-copy can queue it again
});
