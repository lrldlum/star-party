// QA ec77050 P2-3: an HTTP 5xx (proxy / Cloudflare 502) is classified server_unreachable and reported (upload_error),
// with exponential backoff + jitter, and the rest of the queue waits instead of each file retrying every 2-4 s.
import { test } from "node:test";
import assert from "node:assert/strict";
import { classifyHttpStatus, MemoryQueueStore, UploadQueue } from "../src/asiair/uploadQueue";

test("5xx/52x/429 are server_unreachable (retry), 408 a timeout", () => {
  for (const st of [500, 502, 503, 504, 522, 530, 429]) assert.equal(classifyHttpStatus(st).kind, "server_unreachable");
  assert.equal(classifyHttpStatus(408).kind, "timeout");
  assert.ok(classifyHttpStatus(502, "Bad Gateway").retry);
  assert.match(classifyHttpStatus(502, "Bad Gateway").message, /HTTP 502: Bad Gateway/);
});

test("a 502 is reported once per attempt, backs off exponentially with jitter, and holds the rest of the queue", async () => {
  let t = 0;
  const sent: string[] = [];
  const errors: string[] = [];
  let down = true;
  const q = new UploadQueue(new MemoryQueueStore(), async (item) => { sent.push(item.filename); return down ? { status: 502, body: { detail: "Bad Gateway" } } : { status: 202, body: { sub: { id: "p1" } } }; },
    { now: () => t, baseDelayMs: 2000, maxDelayMs: 60000, random: () => 1, onUploadError: (_i, e) => errors.push(e.kind) });
  await q.init();
  for (const f of ["a.fit", "b.fit", "c.fit"]) await q.enqueue({ sourceKey: f, localPath: "/x/" + f, filename: f, stackId: "s" });
  const gaps: number[] = [];
  for (let i = 0; i < 5; i++) {
    const before = sent.length;
    await q.pump();
    assert.equal(sent.length - before, 1, "one request per pass while the server is down (no hammering)");
    const next = Math.min(...q.items.map((x) => x.nextAt ?? 0).filter((x) => x > t));
    gaps.push(next - t);
    t = next;
  }
  assert.deepEqual(errors, ["server_unreachable", "server_unreachable", "server_unreachable", "server_unreachable", "server_unreachable"]);
  assert.deepEqual(gaps, [2500, 5000, 10000, 20000, 40000]); // 2^n x base, jitter 1.25 at random()=1
  assert.equal(q.items[0].errorKind, "server_unreachable");
  down = false;
  t += 60000;
  await q.pump();
  assert.deepEqual(q.items.map((x) => x.state), ["done", "done", "done"]);
});
