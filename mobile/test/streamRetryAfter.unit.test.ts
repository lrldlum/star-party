// QA 44e5528 bug 2: the stream's resume path waited retryMs*(attempt+1) (1-3 s) whatever Retry-After said.
// Now: wait = max(backoff, Retry-After) capped at maxWaitMs; busy answers (Retry-After) do not use up putRetries.
import { mock, test } from "node:test";
import assert from "node:assert/strict";
import { LightStream, resumeWaitMs, StreamHttp, STREAM_MAX_WAIT_MS } from "../src/asiair/streamUpload";

test("resumeWaitMs: max of backoff and Retry-After, capped", () => {
  assert.equal(resumeWaitMs(2000, undefined), 2000);
  assert.equal(resumeWaitMs(2000, 20000), 20000);
  assert.equal(resumeWaitMs(30000, 20000), 30000);
  assert.equal(resumeWaitMs(1000, 600000), STREAM_MAX_WAIT_MS);
  assert.equal(STREAM_MAX_WAIT_MS, 120000);
});

/** A stream server whose first PUT and the next `busy` resume checks answer `code` + Retry-After `ra` s. */
function busyServer(code: number, busy: number, ra: string | undefined, t0: () => number) {
  const s = { len: 0, checksAt: [] as number[], puts: 0, completes: 0 };
  let left = busy;
  const http: StreamHttp = async (method, path, init) => {
    const headersRA = ra === undefined ? undefined : Number(ra) * 1000;
    if (method === "POST" && path.endsWith("/subs/stream")) {
      if ((init.json as any).restart === false) {
        s.checksAt.push(t0());
        if (left-- > 0) return { status: code, body: { detail: "busy" }, retryAfterMs: headersRA };
      }
      return { status: 200, body: { token: "a".repeat(24), offset: s.len } };
    }
    if (method === "PUT") {
      s.puts++;
      if (s.puts === 1) return { status: code, body: { detail: "busy" }, retryAfterMs: headersRA };
      s.len += init.body!.length;
      return { status: 200, body: { offset: s.len } };
    }
    if (path.endsWith("/complete")) { s.completes++; return { status: 202, body: { sub: { id: "x" } } }; }
    return { status: 404, body: {} };
  };
  return { s, http };
}

async function drive(st: LightStream, size: number, maxSec: number) {
  st.push(0, new Uint8Array(size));
  const done = st.finish();
  let settled = false;
  void done.finally(() => { settled = true; });
  for (let i = 0; i < maxSec && !settled; i++) {
    mock.timers.tick(1000);
    for (let k = 0; k < 10; k++) await new Promise<void>((ok) => setImmediate(ok));
  }
  return done;
}

test("stream: 429 Retry-After 20 x4 => resume checks >= 20 s apart, not 1-3 s; then it completes (fake timers)", async () => {
  mock.timers.enable({ apis: ["setTimeout", "Date"], now: 0 });
  try {
    const { s, http } = busyServer(429, 4, "20", () => Date.now());
    const st = new LightStream(http, "stk", { uploadId: "k#1", filename: "L.fit", size: 1024, rig: "asiair" }, { minChunk: 1 });
    const r = await drive(st, 1024, 400);
    assert.equal(r?.status, 202, `stream completed (broken: ${st.broken})`);
    assert.equal(s.checksAt.length, 5, `checks at ${s.checksAt}`);
    assert.ok(s.checksAt[0] >= 20000, `first check ${s.checksAt[0]} ms after the 429 (>= 20 s)`);
    for (let i = 1; i < s.checksAt.length; i++) assert.ok(s.checksAt[i] - s.checksAt[i - 1] >= 20000, `check ${i} came ${s.checksAt[i] - s.checksAt[i - 1]} ms after the last`);
    assert.equal(s.completes, 1);
    assert.equal(st.broken, null);
  } finally { mock.timers.reset(); }
});

test("stream: 503 Retry-After 60 x6 (more than putRetries=5) does not break the stream (busy answers do not use up putRetries)", async () => {
  mock.timers.enable({ apis: ["setTimeout", "Date"], now: 0 });
  try {
    const { s, http } = busyServer(503, 6, "60", () => Date.now());
    const st = new LightStream(http, "stk", { uploadId: "k#1", filename: "L.fit", size: 1024, rig: "asiair" }, { minChunk: 1 });
    const r = await drive(st, 1024, 1200);
    assert.equal(r?.status, 202, `completed (broken: ${st.broken})`);
    assert.deepEqual(st.waits, [60000, 60000, 60000, 60000, 60000, 60000, 60000]);
    assert.equal(s.checksAt.length, 7);
  } finally { mock.timers.reset(); }
});

test("stream: Retry-After 600 is capped per wait at 120 s; a server busy past the budget breaks it", async () => {
  mock.timers.enable({ apis: ["setTimeout", "Date"], now: 0 });
  try {
    const { http } = busyServer(429, 1000, "600", () => Date.now());
    const st = new LightStream(http, "stk", { uploadId: "k#1", filename: "L.fit", size: 1024, rig: "asiair" }, { minChunk: 1, busyBudgetMs: 5 * 60_000 });
    const r = await drive(st, 1024, 1000);
    assert.equal(r, null);
    assert.match(st.broken!, /server busy for/);
    assert.ok(st.waits.every((w) => w === 120000), `waits ${st.waits}`);
  } finally { mock.timers.reset(); }
});

test("stream: without Retry-After the old linear backoff and the putRetries limit still apply", async () => {
  mock.timers.enable({ apis: ["setTimeout", "Date"], now: 0 });
  try {
    const { http } = busyServer(503, 1000, undefined, () => Date.now());
    const st = new LightStream(http, "stk", { uploadId: "k#1", filename: "L.fit", size: 1024, rig: "asiair" }, { minChunk: 1 });
    const r = await drive(st, 1024, 100);
    assert.equal(r, null);
    assert.deepEqual(st.waits, [1000, 2000, 3000, 4000, 5000]);
    assert.match(st.broken!, /failed 6 times/);
  } finally { mock.timers.reset(); }
});
