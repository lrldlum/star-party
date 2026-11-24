// QA 263bb4b P2-3: after a server failure the queue checks GET /api/health before it sends a file again. Real HTTP
// server on 127.0.0.1 counting the bytes it receives: 52 MB files, the server fails 6 rounds (502, 502, 503, 530,
// 429 + Retry-After, 502) and then answers. Before: each round's "probe" was a whole file (313 MB). Now: health checks.
import { test } from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import { httpSender, MemoryQueueStore, UploadQueue } from "../src/asiair/uploadQueue";
import { isOurServer } from "../src/serverConfig";
import { LightStream } from "../src/asiair/streamUpload";

const SIZE = 52_188_480;

function failingServer(fails: number[]) {
  const st = { bytes: 0, uploads: 0, health: 0, rounds: 0 };
  let down = true;
  const srv = http.createServer((req, res) => {
    req.on("data", (c) => { st.bytes += c.length; });
    req.on("end", () => {
      const health = req.url?.startsWith("/api/health");
      if (health) st.health++; else st.uploads++;
      if (down && st.rounds < fails.length) {
        const code = fails[st.rounds];
        // a round is one failed answer, whatever was asked
        st.rounds++;
        if (st.rounds >= fails.length) down = false;
        res.writeHead(code, code === 429 ? { "Retry-After": "20" } : {});
        return res.end(JSON.stringify({ detail: "down" }));
      }
      res.writeHead(200, { "content-type": "application/json" });
      res.end(health ? JSON.stringify({ ok: true, service: "stacktogether" }) : JSON.stringify({ sub: { id: "s" + st.uploads, status: "processing" } }));
    });
  });
  return new Promise<{ url: string; st: typeof st; close: () => void }>((ok) => srv.listen(0, "127.0.0.1", () => {
    const a = srv.address() as any;
    ok({ url: `http://127.0.0.1:${a.port}`, st, close: () => srv.close() });
  }));
}

async function run(withProbe: boolean) {
  const s = await failingServer([502, 502, 503, 530, 429, 502]);
  const file = new Blob([new Uint8Array(SIZE)]);
  const send = httpSender({ baseUrl: () => s.url, filePart: () => file });
  let now = 0;
  const q = new UploadQueue(new MemoryQueueStore(), send, { now: () => now, baseDelayMs: 1000, random: () => 0.5,
    ...(withProbe ? { probe: () => isOurServer(s.url, fetch as any, 5000) } : {}) });
  await q.init();
  for (const f of ["a", "b"]) await q.enqueue({ sourceKey: f, localPath: "/" + f, filename: f + ".fit", stackId: "st", bytes: SIZE });
  for (let round = 0; round < 40 && q.stats().done < 2; round++) {
    await q.pump();
    now += Math.max(q.pausedForMs, 1);
  }
  q.stop();
  s.close();
  return { done: q.stats().done, ...s.st, probes: q.probes };
}

test("P2-3: a failing server gets health checks, not 52 MB files (bytes counted on a real HTTP server)", async () => {
  const before = await run(false);
  const after = await run(true);
  console.log("P2-3 bytes", JSON.stringify({ before, after }));
  assert.equal(before.done, 2);
  assert.equal(after.done, 2);
  const wastedBefore = before.bytes - 2 * SIZE, wastedAfter = after.bytes - 2 * SIZE;
  assert.ok(wastedBefore > 6 * SIZE * 0.95, `old behaviour sent ~6 whole files to the failing server (${wastedBefore})`);
  // The first failure is the upload that found the server down (it was up a moment before); every retry after it is a
  // health check of a few bytes.
  assert.ok(wastedAfter < SIZE + 64 * 1024, `only the attempt that found the server down is wasted (${wastedAfter} B)`);
  assert.equal(after.uploads, 3, "the failed first attempt, then each file once after the server answered");
  assert.equal(after.health, 6);
  assert.equal(after.probes.failed, 5);
});

test("P2-3: a broken stream PUT re-sends its chunk only after the small resume request answers", async () => {
  const put: number[] = [];
  let resumeFails = 4;
  const httpFn = async (method: string, path: string, init: any) => {
    if (method === "POST" && /stream$/.test(path)) {
      if (init.json.restart) return { status: 200, body: { token: "t", offset: 0 } };
      if (resumeFails-- > 0) return { status: 502, body: {} };
      return { status: 200, body: { token: "t", offset: 0 } };
    }
    if (method === "PUT") { put.push(init.body.length); return put.length === 1 ? { status: 502, body: {} } : { status: 200, body: { offset: init.body.length } }; }
    return { status: 200, body: { sub: { id: "x" } } };
  };
  const st = new LightStream(httpFn as any, "s", { uploadId: "u", filename: "f.fit", size: 4 * 1024 * 1024, rig: "asiair" }, { retryMs: 1, putRetries: 8, minChunk: 1 });
  st.push(0, new Uint8Array(4 * 1024 * 1024));
  const r = await st.finish();
  assert.equal(r?.status, 200);
  assert.deepEqual(put, [4 * 1024 * 1024, 4 * 1024 * 1024], "one failed PUT, 4 failed resume checks (no body), then one PUT");
});
