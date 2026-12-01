// QA 44e5528 bug 4: after 5 failed resume checks (503 x6) the light stream gave up and the queue re-sent the whole
// file by multipart, wasting the 15.7 MB already on the server. Now the queue resumes it from the server's offset
// under the stream's upload id; only a server that says the upload is gone (404/410) gets the whole file again.
import { test } from "node:test";
import assert from "node:assert/strict";
import { LightStream, StreamHttp, withStreamResume } from "../src/asiair/streamUpload";
import { MemoryQueueStore, UploadItem, UploadQueue } from "../src/asiair/uploadQueue";

const MB = 1024 * 1024;
const file = Uint8Array.from({ length: 12 * MB }, (_, i) => (i * 31 + 7) & 255);

/** Stream server keyed by upload_id (like engine_routes: start without restart returns the bytes it has). */
function streamServer() {
  const ups = new Map<string, number[]>(); // upload_id -> chunks are stored as one Buffer
  const data = new Map<string, Buffer>();
  const byToken = new Map<string, string>();
  const st = { putBytes: 0, completes: 0, failChecks: 0, failPutsAfter: Infinity, puts: 0, goneOnPut: false, completed: null as Buffer | null };
  const http: StreamHttp = async (method, path, init) => {
    if (method === "POST" && path.endsWith("/subs/stream")) {
      const j = init.json as any;
      if (j.restart === false && st.failChecks > 0) { st.failChecks--; return { status: 503, body: { detail: "down" } }; }
      if (j.restart || !data.has(j.upload_id)) data.set(j.upload_id, Buffer.alloc(0));
      const token = Buffer.from(j.upload_id).toString("hex").slice(0, 24).padEnd(24, "0");
      byToken.set(token, j.upload_id);
      return { status: 200, body: { token, offset: data.get(j.upload_id)!.length } };
    }
    const token = path.split("/").filter(Boolean)[5];
    const id = byToken.get(token)!;
    if (method === "PUT") {
      st.puts++;
      if (st.goneOnPut) return { status: 404, body: { detail: "no such upload" } };
      if (st.puts > st.failPutsAfter) return { status: 503, body: { detail: "down" } };
      const have = data.get(id)!;
      const off = Number(init.headers!["Upload-Offset"]);
      if (off !== have.length) return { status: 409, body: { offset: have.length } };
      st.putBytes += init.body!.length;
      data.set(id, Buffer.concat([have, Buffer.from(init.body!)]));
      return { status: 200, body: { offset: have.length + init.body!.length } };
    }
    if (path.endsWith("/complete")) { st.completes++; st.completed = data.get(id)!; return { status: 202, body: { sub: { id: "s1", status: "processing" } } }; }
    return { status: 404, body: {} };
  };
  return { st, http, data };
}

async function streamThenBreak(http: StreamHttp, st: ReturnType<typeof streamServer>["st"]) {
  const ls = new LightStream(http, "stk", { uploadId: "k#size", filename: "L.fit", size: file.length, rig: "asiair" }, { minChunk: 1 * MB, retryMs: 1, busyBudgetMs: 30 });
  // server accepts ~2 PUTs (8 MB), then 503s with no Retry-After. Those are busy, not the 5 hard failures.
  // The busy budget is what ends the stream; the queue then resumes from the server's offset.
  st.failPutsAfter = 2;
  st.failChecks = 6;
  for (let o = 0; o < file.length; o += MB) { ls.push(o, file.slice(o, o + MB)); await new Promise((r) => setImmediate(r)); }
  const res = await ls.finish();
  return { ls, res };
}

test("bug 4: a stream broken after 503 x6 resumes from the server's offset; no multipart, no byte sent twice", async () => {
  const srv = streamServer();
  const { ls, res } = await streamThenBreak(srv.http, srv.st);
  assert.equal(res, null);
  assert.match(ls.broken!, /server busy/);
  const onServer = srv.data.get("k#size")!.length;
  assert.ok(onServer > 0, "part of the file is on the server");
  srv.st.failPutsAfter = Infinity; // the server is back
  srv.st.failChecks = 0;
  const putBefore = srv.st.putBytes;
  let multipart = 0;
  const resumed: number[] = [];
  const sender = withStreamResume<UploadItem & { rig: string }>(async () => { multipart++; return { status: 202, body: { sub: { id: "m" } } }; }, srv.http,
    async (_p, o, n) => file.slice(o, o + n), { onResumed: (_i, at) => resumed.push(at) });
  const q = new UploadQueue(new MemoryQueueStore(), sender as any, { now: () => 0 });
  await q.init();
  const item = await q.enqueueStreaming({ sourceKey: "k", localPath: "/k", filename: "L.fit", stackId: "stk", bytes: file.length });
  await q.streamDone(item.id, null, ls.uploadId);
  await q.pump();
  q.stop();
  assert.equal(q.stats().done, 1);
  assert.equal(multipart, 0, "no whole-file multipart re-send");
  assert.equal(srv.st.putBytes - putBefore, file.length - onServer, "only the missing bytes went");
  assert.deepEqual(resumed, [onServer]);
  assert.ok(srv.st.completed!.equals(Buffer.from(file)), "the server got the exact file");
  assert.equal(q.items[0].resumeUploadId, undefined, "cleared once done");
});

test("bug 4: the server says the upload is gone (404) => whole file the normal way", async () => {
  const srv = streamServer();
  srv.data.set("gone#1", Buffer.alloc(3 * MB));
  srv.st.goneOnPut = true;
  let multipart = 0;
  const gone: number[] = [];
  const sender = withStreamResume<UploadItem & { rig: string }>(async () => { multipart++; return { status: 202, body: { sub: { id: "m" } } }; }, srv.http,
    async (_p, o, n) => file.slice(o, o + n), { onGone: (_i, s) => gone.push(s) });
  const q = new UploadQueue(new MemoryQueueStore(), sender as any, { now: () => 0 });
  await q.init();
  await q.enqueue({ sourceKey: "g", localPath: "/g", filename: "L.fit", stackId: "stk", bytes: file.length, resumeUploadId: "gone#1" });
  await q.pump();
  q.stop();
  assert.equal(q.stats().done, 1);
  assert.equal(multipart, 1);
  assert.deepEqual(gone, [404]);
});

test("bug 4: nothing under that id on the server => offset 0, whole file over the stream protocol (still resumable)", async () => {
  const srv = streamServer();
  let multipart = 0;
  const sender = withStreamResume<UploadItem & { rig: string }>(async () => { multipart++; return { status: 202, body: {} }; }, srv.http, async (_p, o, n) => file.slice(o, o + n));
  const q = new UploadQueue(new MemoryQueueStore(), sender as any, { now: () => 0 });
  await q.init();
  await q.enqueue({ sourceKey: "n", localPath: "/n", filename: "L.fit", stackId: "stk", bytes: file.length, resumeUploadId: "new#1" });
  await q.pump();
  q.stop();
  assert.equal(q.stats().done, 1);
  assert.equal(multipart, 0);
  assert.equal(srv.st.putBytes, file.length);
});

test("bug 4: lights without a broken stream still go by multipart; a successful stream sets no resume id", async () => {
  let multipart = 0;
  const sender = withStreamResume<UploadItem & { rig: string }>(async () => { multipart++; return { status: 202, body: {} }; }, streamServer().http, async () => new Uint8Array());
  const q = new UploadQueue(new MemoryQueueStore(), sender as any, { now: () => 0 });
  await q.init();
  await q.enqueue({ sourceKey: "p", localPath: "/p", filename: "P.fit", stackId: "stk", bytes: 10 });
  const s = await q.enqueueStreaming({ sourceKey: "s", localPath: "/s", filename: "S.fit", stackId: "stk", bytes: 10 });
  await q.streamDone(s.id, { status: 202, body: { sub: { id: "x" } } }, "s#10");
  await q.pump();
  q.stop();
  assert.equal(multipart, 1);
  assert.equal(q.items.find((i) => i.sourceKey === "s")!.resumeUploadId, undefined);
});
