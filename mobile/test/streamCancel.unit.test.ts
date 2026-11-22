// QA e8cd59c P1-A: Cancel/Replace must stop a light whose READ already ended (its tail PUTs + complete were running
// detached, 157 MB went up after Cancel). The stream stays tracked until finish() settles and abort reaches it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { LightStream, StreamRegistry, type StreamHttp } from "../src/asiair/streamUpload";
import { httpSender, type UploadItem } from "../src/asiair/uploadQueue";

function fakeServer() {
  const log: { method: string; path: string; bytes: number; at: number }[] = [];
  let have = 0;
  const http: StreamHttp = async (method, path, init) => {
    log.push({ method, path, bytes: init.body?.length ?? 0, at: Date.now() });
    if (method === "POST" && path.endsWith("/subs/stream")) { have = 0; return { status: 200, body: { token: "t".repeat(24), offset: 0 } }; }
    if (method === "PUT") {
      // a slow uplink: each PUT takes 200 ms unless aborted
      await new Promise<void>((ok, ko) => { const t = setTimeout(ok, 200); init.signal?.addEventListener("abort", () => { clearTimeout(t); ko(new Error("aborted")); }); });
      have += init.body!.length;
      return { status: 200, body: { offset: have } };
    }
    return { status: 202, body: { sub: { id: "s1", status: "pending" } } };
  };
  return { http, log };
}

test("cancel after the read ended: the finishing stream is still tracked, aborted at once, no more bytes, no complete", async () => {
  const { http, log } = fakeServer();
  const reg = new StreamRegistry<{ stream: LightStream; jobId?: string }>();
  const size = 24 * 1024 * 1024;
  const st = new LightStream(http, "stack1", { uploadId: "u1", filename: "L1.fit", size, rig: "asiair", jobId: "job-a" }, { maxBacklog: 64 * 1024 * 1024 });
  reg.set("k1", { stream: st, jobId: "job-a" });
  for (let off = 0; off < size; off += 1024 * 1024) st.push(off, new Uint8Array(1024 * 1024)); // the READ has ended
  const finishing = reg.finishTracked("k1");
  await new Promise((ok) => setTimeout(ok, 250)); // one PUT is through, the tail is going up
  assert.equal(reg.size, 1, "a finishing stream must stay tracked (it was deleted before finish() before)");
  const putsBefore = log.filter((x) => x.method === "PUT").length;
  const t0 = Date.now();
  reg.abortAll("cancelled");
  const res = await finishing;
  assert.equal(res, null);
  assert.ok(Date.now() - t0 < 100, "abort ends the in-flight PUT at once");
  assert.ok(st.cancelled);
  assert.equal(reg.size, 0);
  await new Promise((ok) => setTimeout(ok, 400));
  const after = log.filter((x) => x.at >= t0);
  assert.equal(after.filter((x) => x.method === "PUT").length, 0, "no PUT starts after Cancel");
  assert.equal(log.filter((x) => x.path.endsWith("/complete")).length, 0, "never completed");
  assert.ok(putsBefore >= 1);
  assert.equal((log[0] as any).method, "POST");
});

test("replace aborts only the old job's streams; the start carries job_id for the server's 409 backstop", async () => {
  const starts: any[] = [];
  const http: StreamHttp = async (method, path, init) => {
    if (method === "POST" && path.endsWith("/subs/stream")) { starts.push(init.json); return { status: 200, body: { token: "t".repeat(24), offset: 0 } }; }
    return { status: 200, body: { offset: init.body?.length ?? 0 } };
  };
  const reg = new StreamRegistry<{ stream: LightStream; jobId?: string }>();
  const a = new LightStream(http, "s", { uploadId: "a", filename: "a.fit", size: 10, rig: "asiair", jobId: "old" }, { minChunk: 1 });
  const b = new LightStream(http, "s", { uploadId: "b", filename: "b.fit", size: 10, rig: "asiair", jobId: "new" }, { minChunk: 1 });
  reg.set("a", { stream: a, jobId: "old" }); reg.set("b", { stream: b, jobId: "new" });
  a.push(0, new Uint8Array(5)); b.push(0, new Uint8Array(5));
  await new Promise((ok) => setTimeout(ok, 20));
  reg.abortAll("replaced", "old");
  assert.deepEqual([...reg.keys()], ["b"]);
  assert.ok(a.cancelled && !b.broken);
  assert.deepEqual(starts.map((x) => x.job_id).sort(), ["new", "old"]);
});

test("a plain (whole-file) upload carries its job_id too", async () => {
  let form: FormData | null = null;
  const send = httpSender({ baseUrl: () => "https://srv.example", filePart: () => new Blob([new Uint8Array(4)]),
    fetchImpl: (async (_u: string, init: any) => { form = init.body; return new Response("{}", { status: 202 }); }) as any });
  await send({ id: "q1", sourceKey: "k", localPath: "/x", filename: "L.fit", stackId: "s", rig: "asiair", frameType: "light", state: "queued", attempts: 0, nextAt: 0, jobId: "job-x" } as unknown as UploadItem);
  assert.equal((form as any).get("job_id"), "job-x");
});
