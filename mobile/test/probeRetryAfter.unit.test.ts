// QA 44e5528 bug 1: a 429 answering the queue's health probe lost its Retry-After (the probe returned a boolean),
// so with Retry-After 120 the next probe came after the normal ~30 s backoff. Now the probe returns the delay and
// the queue waits at least that long, driven by its own timer (fake timers here).
import { mock, test } from "node:test";
import assert from "node:assert/strict";
import { MemoryQueueStore, UploadQueue } from "../src/asiair/uploadQueue";
import { probeServer } from "../src/serverConfig";

function resp(status: number, body: unknown, headers: Record<string, string> = {}) {
  return new Response(JSON.stringify(body), { status, headers });
}

test("probeServer: ok, 429 + Retry-After seconds, 503 + HTTP-date, no header, network error", async () => {
  const now = Date.now();
  const f = (async (u: string) => {
    if (u.startsWith("https://ok")) return resp(200, { ok: true, service: "stacktogether" });
    if (u.startsWith("https://ra120")) return resp(429, { detail: "slow down" }, { "Retry-After": "120" });
    if (u.startsWith("https://date")) return resp(503, {}, { "Retry-After": new Date(now + 90_000).toUTCString() });
    if (u.startsWith("https://plain")) return resp(502, {});
    if (u.startsWith("https://huge")) return resp(429, {}, { "Retry-After": "99999" });
    throw new TypeError("fetch failed");
  }) as any;
  assert.deepEqual(await probeServer("https://ok.example", f), { ok: true, status: 200 });
  assert.deepEqual(await probeServer("https://ra120.example", f), { ok: false, status: 429, retryAfterMs: 120000 });
  const d = await probeServer("https://date.example", f);
  assert.equal(d.ok, false);
  assert.ok(d.retryAfterMs! > 85_000 && d.retryAfterMs! <= 90_000, `HTTP-date Retry-After ${d.retryAfterMs}`);
  assert.deepEqual(await probeServer("https://plain.example", f), { ok: false, status: 502 });
  assert.equal((await probeServer("https://huge.example", f)).retryAfterMs, 600000, "capped at 10 min");
  assert.deepEqual(await probeServer("https://dead.example", f), { ok: false });
});

test("queue: a probe answered 429 Retry-After 120 => no probe and no file before 120 s (fake timers)", async () => {
  mock.timers.enable({ apis: ["setTimeout", "Date"], now: 1_000_000 });
  try {
    const t0 = Date.now();
    const probeAt: number[] = [];
    const sendAt: number[] = [];
    let sends = 0;
    const probeAnswers = [{ ok: false, retryAfterMs: 120_000 }, { ok: true }];
    const q = new UploadQueue(new MemoryQueueStore(),
      async () => { sendAt.push(Date.now() - t0); return ++sends === 1 ? { status: 502, body: { detail: "Bad Gateway" } } : { status: 202, body: { sub: { id: "x" } } }; },
      { now: () => Date.now(), baseDelayMs: 1000, maxDelayMs: 30000, random: () => 0.5,
        probe: async () => { probeAt.push(Date.now() - t0); return probeAnswers.shift() ?? { ok: true }; } });
    await q.init();
    await q.enqueue({ sourceKey: "a", localPath: "/a", filename: "a.fit", stackId: "s" });
    await q.pump(); // 502 -> paused ~1 s, needs a probe
    assert.deepEqual(sendAt, [0]);
    // let the queue's own timer drive it, 1 s at a time, for 200 s
    for (let s = 0; s < 200 && q.stats().done < 1; s++) {
      mock.timers.tick(1000);
      for (let k = 0; k < 5; k++) await Promise.resolve();
      await new Promise<void>((ok) => setImmediate(ok));
    }
    q.stop();
    assert.equal(probeAt.length, 2, `probes at ${probeAt}`);
    assert.ok(probeAt[0] >= 500 && probeAt[0] < 5000, `first probe after the short backoff (${probeAt[0]} ms)`);
    assert.ok(probeAt[1] - probeAt[0] >= 120_000, `second probe ${probeAt[1] - probeAt[0]} ms after the 429 (>= 120 s)`);
    assert.ok(probeAt[1] - probeAt[0] < 136_000, `and not much later (${probeAt[1] - probeAt[0]} ms; timer runs at least every 15 s)`);
    assert.equal(sendAt.length, 2);
    assert.ok(sendAt[1] >= probeAt[1], "the file goes only after the successful probe");
    assert.equal(q.stats().done, 1);
  } finally {
    mock.timers.reset();
  }
});

test("queue: the old boolean probe still works (no Retry-After)", async () => {
  let now = 0;
  let sends = 0;
  const q = new UploadQueue(new MemoryQueueStore(), async () => (++sends === 1 ? { status: 503, body: {} } : { status: 202, body: { sub: { id: "x" } } }),
    { now: () => now, baseDelayMs: 1000, random: () => 0.5, probe: async () => true });
  await q.init();
  await q.enqueue({ sourceKey: "a", localPath: "/a", filename: "a.fit", stackId: "s" });
  for (let r = 0; r < 10 && q.stats().done < 1; r++) { await q.pump(); now += Math.max(q.pausedForMs, 1); }
  q.stop();
  assert.equal(q.stats().done, 1);
  assert.deepEqual(q.probes, { sent: 1, failed: 0 });
});

test("queue: wake() (internet back / app to front) does not cut a server's Retry-After short; a new server does", async () => {
  let now = 0;
  let sends = 0;
  const q2 = new UploadQueue(new MemoryQueueStore(), async () => (++sends === 1 ? { status: 429, body: {}, retryAfterMs: 120_000 } : { status: 202, body: { sub: { id: "x" } } }),
    { now: () => now, baseDelayMs: 1000, random: () => 0.5, probe: async () => true });
  await q2.init();
  await q2.enqueue({ sourceKey: "b", localPath: "/b", filename: "b.fit", stackId: "s" });
  await q2.pump();
  assert.ok(q2.pausedForMs >= 120_000, `paused ${q2.pausedForMs}`);
  now = 10_000;
  await q2.wake();
  assert.ok(q2.pausedForMs >= 110_000, `wake() kept the Retry-After (${q2.pausedForMs} ms left)`);
  assert.equal(q2.probes.sent, 0, "no probe during Retry-After");
  await q2.wake({ serverChanged: true });
  assert.equal(q2.stats().done, 1, "moved to a new server: goes at once");
  q2.stop();
});
