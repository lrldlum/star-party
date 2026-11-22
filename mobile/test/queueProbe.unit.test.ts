// QA e8cd59c P2-B: on 5xx the whole queue pauses and probes with ONE request (it re-sent every 52 MB file each
// round); Retry-After is honoured; the queue holds until a probe succeeds.
import { test } from "node:test";
import assert from "node:assert/strict";
import { httpSender, MemoryQueueStore, parseRetryAfter, UploadQueue } from "../src/asiair/uploadQueue";

test("Retry-After: seconds or an HTTP date, capped", () => {
  assert.equal(parseRetryAfter("7"), 7000);
  assert.equal(parseRetryAfter(new Date(10_000 + 30_000).toUTCString(), 10_000), 30_000);
  assert.equal(parseRetryAfter("99999"), 600000);
  assert.equal(parseRetryAfter("soon"), undefined);
});

test("5xx: one probe per pause (not every queued file), Retry-After honoured, then the rest go", async () => {
  let now = 0;
  const answers = [502, 502, 503, 530, 429, 200, 200, 200];
  const hits: { at: number; file: string }[] = [];
  const fetchImpl = (async (_u: string, init: any) => {
    hits.push({ at: now, file: String((init.body as FormData).get("upload_id")) });
    const st = answers.shift() ?? 200;
    const headers: Record<string, string> = st === 503 ? { "Retry-After": "40" } : {};
    return new Response(JSON.stringify(st === 200 ? { sub: { id: "s" + hits.length, status: "accepted" } } : { detail: "down" }), { status: st, headers });
  }) as unknown as typeof fetch;
  const send = httpSender({ baseUrl: () => "http://api", filePart: () => new Blob([new Uint8Array(8)]), fetchImpl });
  const errors: string[] = [];
  const q = new UploadQueue(new MemoryQueueStore(), send, { now: () => now, baseDelayMs: 1000, random: () => 0.5, onUploadError: (_i, c) => errors.push(c.kind) });
  await q.init();
  for (const f of ["a", "b", "c"]) await q.enqueue({ sourceKey: f, localPath: "/" + f, filename: f + ".fit", stackId: "s" });
  const gaps: number[] = [];
  for (let round = 0; round < 40 && q.stats().done < 3; round++) {
    const before = hits.length;
    await q.pump();
    assert.ok(hits.length - before <= (answers.length >= 3 ? 1 : 3), `round ${round}: ${hits.length - before} requests while the server is failing`);
    const wait = q.pausedForMs;
    if (wait) gaps.push(wait);
    now += Math.max(wait, 1);
  }
  q.stop();
  assert.equal(q.stats().done, 3);
  assert.equal(hits.length, 8, "5 failed probes + 3 uploads, nothing re-sent in parallel");
  assert.deepEqual(errors, ["server_unreachable", "server_unreachable", "server_unreachable", "server_unreachable", "server_unreachable"]);
  assert.ok(gaps[2] >= 40000, `Retry-After 40 s honoured (got ${gaps[2]})`);
  assert.ok(gaps[0] < gaps[1], "backoff grows");
});
