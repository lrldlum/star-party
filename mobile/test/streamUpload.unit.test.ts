import { test } from "node:test";
import assert from "node:assert/strict";
import { LightStream, StreamHttp } from "../src/asiair/streamUpload";
import { MemoryQueueStore, UploadQueue } from "../src/asiair/uploadQueue";

function fakeServer(opts: { failPutAt?: number } = {}) {
  const s = { data: [] as number[], chunks: [] as Uint8Array[], len: 0, completes: 0, puts: 0, starts: 0, maxPut: 0 };
  const http: StreamHttp = async (method, path, init) => {
    if (method === "POST" && path.endsWith("/subs/stream")) { s.starts++; s.chunks = []; s.len = 0; return { status: 200, body: { token: "a".repeat(24), offset: 0 } }; }
    if (method === "PUT") {
      s.puts++;
      if (opts.failPutAt && s.puts >= opts.failPutAt) throw new Error("network error");
      const off = Number(init.headers!["Upload-Offset"]);
      if (off !== s.len) return { status: 409, body: { offset: s.len } };
      s.maxPut = Math.max(s.maxPut, init.body!.length);
      s.chunks.push(init.body!.slice()); s.len += init.body!.length;
      return { status: 200, body: { offset: s.len } };
    }
    if (method === "POST" && path.endsWith("/complete")) { s.completes++; return { status: 202, body: { sub: { id: "p1", status: "processing" } } }; }
    return { status: 404, body: {} };
  };
  return { s, http };
}

const bytes = (n: number, seed = 1) => Uint8Array.from({ length: n }, (_, i) => (i * 7 + seed) & 255);

test("stream: pieces go up while reading, then complete; server gets the exact file", async () => {
  const { s, http } = fakeServer();
  const file = bytes(10 * 1024 * 1024 + 123);
  const st = new LightStream(http, "stk", { uploadId: "k#1", filename: "L.fit", size: file.length, rig: "asiair" }, { minChunk: 1 << 20 });
  for (let o = 0; o < file.length; o += 300 * 1024) {
    st.push(o, file.slice(o, Math.min(file.length, o + 300 * 1024)));
    await new Promise((r) => setImmediate(r));
  }
  assert.ok(s.puts > 1, "uploaded during the read");
  const res = await st.finish();
  assert.equal(res?.status, 202);
  assert.equal(s.completes, 1);
  assert.ok(Buffer.concat(s.chunks).equals(Buffer.from(file)));
  assert.ok(s.maxPut <= 4 * 1024 * 1024);
});

test("stream: a network error that outlasts the retries breaks it (the queue sends the file instead); a gap in the read too", async () => {
  const { http } = fakeServer({ failPutAt: 2 });
  const file = bytes(3 * 1024 * 1024);
  const st = new LightStream(http, "stk", { uploadId: "k#1", filename: "L.fit", size: file.length, rig: "asiair" }, { minChunk: 512 * 1024, putRetries: 1, retryMs: 1 });
  for (let o = 0; o < file.length; o += 512 * 1024) { st.push(o, file.slice(o, o + 512 * 1024)); await new Promise((r) => setImmediate(r)); }
  assert.equal(await st.finish(), null);
  assert.match(st.broken!, /network error|server has/);
  const st2 = new LightStream(fakeServer().http, "stk", { uploadId: "k#2", filename: "L.fit", size: 100, rig: "asiair" });
  st2.push(0, bytes(10)); st2.push(20, bytes(10));
  assert.match(st2.broken!, /jumped/);
});

test("queue: a streaming item is not sent by the pump; streamDone marks it done or puts it back in line", async () => {
  const sent: string[] = [];
  const q = new UploadQueue(new MemoryQueueStore(), async (i) => { sent.push(i.filename); return { status: 202, body: { sub: { id: "x", status: "processing" } } }; });
  await q.init();
  const a = await q.enqueueStreaming({ sourceKey: "a", localPath: "/a", filename: "a.fit", stackId: "s" });
  const b = await q.enqueueStreaming({ sourceKey: "b", localPath: "/b", filename: "b.fit", stackId: "s" });
  await q.pump();
  assert.deepEqual(sent, []);
  assert.equal(q.items[0].state, "uploading");
  await q.streamDone(a.id, { status: 202, body: { sub: { id: "p1", status: "processing" } } });
  assert.equal(q.items[0].state, "done"); assert.equal(q.items[0].subId, "p1");
  await q.streamDone(b.id, null);
  await q.pump();
  assert.deepEqual(sent, ["b.fit"]);
  assert.equal(q.items[1].state, "done");
  q.stop();
});

test("queue: calibration waits while lights are being read or streamed", async () => {
  const sent: string[] = [];
  let hold = true;
  const q = new UploadQueue(new MemoryQueueStore(), async (i) => { sent.push(i.filename); return { status: 202, body: { sub: {} } }; },
    { holdCalibration: () => hold });
  await q.init();
  await q.enqueue({ sourceKey: "f", localPath: "/f", filename: "flat.fit", stackId: "s", frameType: "flat" });
  await q.enqueue({ sourceKey: "l", localPath: "/l", filename: "light.fit", stackId: "s" });
  await q.pump();
  assert.deepEqual(sent, ["light.fit"]);
  hold = false;
  await q.pump();
  assert.deepEqual(sent, ["light.fit", "flat.fit"]);
  q.stop();
});

// QA e8cd59c P2-A: a broken PUT resumes from the server's offset; the uplink never carries the same bytes twice
// (it used to re-send the whole 52 MB file); memory stays bounded (the rest comes from the phone's copy).
function resumableServer(o: { dropPuts?: number[]; keepHalfOfDropped?: boolean } = {}) {
  const s = { got: [] as Uint8Array[], len: 0, puts: 0, putBytes: 0, starts: 0, completes: 0 };
  const http: StreamHttp = async (method, path, init) => {
    if (method === "POST" && path.endsWith("/subs/stream")) {
      s.starts++;
      if ((init.json as any).restart) { s.got = []; s.len = 0; }
      return { status: 200, body: { token: "b".repeat(24), offset: s.len } };
    }
    if (method === "PUT") {
      s.puts++;
      const off = Number(init.headers!["Upload-Offset"]);
      if (off !== s.len) return { status: 409, body: { detail: "offset mismatch", offset: s.len } };
      s.putBytes += init.body!.length;
      if (o.dropPuts?.includes(s.puts)) {
        if (o.keepHalfOfDropped) { const half = init.body!.slice(0, init.body!.length >> 1); s.got.push(half); s.len += half.length; }
        throw new Error("socket hang up");
      }
      s.got.push(init.body!.slice()); s.len += init.body!.length;
      return { status: 200, body: { offset: s.len } };
    }
    if (method === "POST" && path.endsWith("/complete")) { s.completes++; return { status: 202, body: { sub: { id: "p", status: "processing" } } }; }
    return { status: 404, body: {} };
  };
  return { s, http };
}

test("stream: a socket hang-up mid-PUT resumes from the server's offset, never re-sends the file", async () => {
  const { s, http } = resumableServer({ dropPuts: [2, 3], keepHalfOfDropped: true });
  const file = bytes(12 * 1024 * 1024, 3);
  const st = new LightStream(http, "stk", { uploadId: "r", filename: "L.fit", size: file.length, rig: "asiair" }, { minChunk: 1 << 20, retryMs: 1 });
  for (let o = 0; o < file.length; o += 1 << 20) { st.push(o, file.slice(o, o + (1 << 20))); await new Promise((r) => setImmediate(r)); }
  const res = await st.finish();
  assert.equal(res?.status, 202, String(st.broken));
  assert.ok(Buffer.concat(s.got).equals(Buffer.from(file)), "server has the exact file");
  assert.ok(st.resumes >= 2);
  // bytes on the wire: the file + at most the un-acked halves of the 2 dropped PUTs (<= 2 x 4 MB), not 2 x file
  assert.ok(s.putBytes <= file.length + 2 * 4 * 1024 * 1024, `sent ${s.putBytes} for ${file.length}`);
  assert.equal(s.completes, 1);
});

test("stream: a slow uplink spills past maxBacklog and sends the rest from the phone's copy (bounded memory)", async () => {
  const { s, http } = resumableServer();
  let slow = true;
  const gated: StreamHttp = async (m, p, i) => { if (m === "PUT" && slow) await new Promise((r) => setTimeout(r, 30)); return http(m, p, i); };
  const file = bytes(20 * 1024 * 1024, 5);
  const st = new LightStream(gated, "stk", { uploadId: "sp", filename: "L.fit", size: file.length, rig: "asiair" }, { minChunk: 1 << 20, maxBacklog: 4 << 20 });
  for (let o = 0; o < file.length; o += 1 << 20) st.push(o, file.slice(o, o + (1 << 20))); // read far faster than upload
  assert.ok(st.isSpilled);
  slow = false;
  let localReads = 0;
  st.setLocal(async (off, n) => { localReads++; return file.slice(off, off + n); });
  const res = await st.finish();
  assert.equal(res?.status, 202, String(st.broken));
  assert.ok(Buffer.concat(s.got).equals(Buffer.from(file)));
  assert.ok(localReads > 0);
  assert.ok(s.putBytes === file.length, "no byte sent twice");
});

test("queue: while a light streams, nothing else is sent (it gets the whole uplink); then one at a time", async () => {
  const sent: string[] = [];
  let streaming = true;
  const q = new UploadQueue(new MemoryQueueStore(), async (i) => { sent.push(i.filename); return { status: 202, body: { sub: { id: i.id, status: "processing" } } }; },
    { holdUploads: () => streaming } as any);
  await q.init();
  await q.enqueue({ sourceKey: "l2", localPath: "/l2", filename: "L2.fit", stackId: "s" });
  await q.enqueue({ sourceKey: "l3", localPath: "/l3", filename: "L3.fit", stackId: "s" });
  const r = await q.pump();
  assert.deepEqual(sent, []);
  assert.equal(r.waiting, 2);
  streaming = false;
  await q.pump();
  assert.deepEqual(sent, ["L2.fit", "L3.fit"]);
  q.stop();
});
