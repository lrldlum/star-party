// QA e8cd59c P2-C: a light found by the watch pre-empts a calibration frame that is mid-upload; the frame resumes from
// the server's offset afterwards (no byte sent twice, no error, no backoff).
import { test } from "node:test";
import assert from "node:assert/strict";
import { resumableSend, type StreamHttp } from "../src/asiair/streamUpload";
import { MemoryQueueStore, UploadQueue } from "../src/asiair/uploadQueue";

test("calibration upload gives way to a new light and resumes from its offset", async () => {
  const files: Record<string, Uint8Array> = { "/cal/bias1.fit": Uint8Array.from({ length: 20 << 20 }, (_, i) => i & 255), "/l/L9.fit": new Uint8Array(1 << 20) };
  const srv = { len: 0, putBytes: 0, order: [] as string[], starts: [] as number[] };
  const http: StreamHttp = async (method, path, init) => {
    if (init.signal?.aborted) throw new Error("aborted");
    if (method === "POST" && path.endsWith("/subs/stream")) { srv.starts.push(srv.len); return { status: 200, body: { token: "c".repeat(24), offset: srv.len } }; }
    if (method === "PUT") {
      await new Promise<void>((ok, ko) => { const t = setTimeout(ok, 20); init.signal?.addEventListener("abort", () => { clearTimeout(t); ko(new Error("aborted")); }); });
      srv.len += init.body!.length; srv.putBytes += init.body!.length;
      return { status: 200, body: { offset: srv.len } };
    }
    srv.order.push("bias1 complete");
    return { status: 202, body: { sub: { id: "cal", status: "calibration" } } };
  };
  const readRange = async (p: string, o: number, n: number) => files[p].slice(o, o + n);
  const q = new UploadQueue(new MemoryQueueStore(), async (item, signal) => {
    if (item.frameType === "bias") return resumableSend(http, readRange, item as any, signal);
    srv.order.push(item.filename);
    return { status: 202, body: { sub: { id: "L", status: "pending" } } };
  });
  await q.init();
  await q.enqueue({ sourceKey: "b1", localPath: "/cal/bias1.fit", filename: "bias1.fit", stackId: "s", frameType: "bias", bytes: 20 << 20 });
  const pumping = q.pump();
  await new Promise((r) => setTimeout(r, 70)); // a few 4 MB PUTs of the bias are through
  const mid = srv.len;
  assert.ok(mid > 0 && mid < 20 << 20);
  await q.enqueue({ sourceKey: "l9", localPath: "/l/L9.fit", filename: "L9.fit", stackId: "s", bytes: 1 << 20 }); // the watch found a light
  assert.equal(q.preemptCalibration(), 1);
  await pumping;
  await q.pump();
  q.stop();
  assert.deepEqual(srv.order, ["L9.fit", "bias1 complete"], "the light went before the bias finished");
  assert.equal(srv.putBytes, 20 << 20, "the bias was resumed, never re-sent");
  assert.ok(srv.starts.length === 2 && srv.starts[1] > 0, "second start resumed from the server's offset");
  assert.deepEqual(q.stats(), { queued: 0, uploading: 0, done: 2, failed: 0 });
  assert.equal(q.items.find((i) => i.filename === "bias1.fit")!.attempts, 1, "a pre-emption is not a failed attempt");
});
