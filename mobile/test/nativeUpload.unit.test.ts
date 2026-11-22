// Guard: a native file part ({uri}) must never reach the global fetch (Expo's fetch rejects it:
// "Unsupported FormDataPart implementation"). Plus an audit of every FormData in the app.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { httpSender, UploadAppError, type UploadItem } from "../src/asiair/uploadQueue";
import { sha256Js } from "../src/sha256";

const item = { id: "q1", sourceKey: "k", localPath: "/var/mobile/x/Light_0001.fit", filename: "Light_0001.fit", stackId: "abc", rig: "asiair", frameType: "flat", state: "queued", attempts: 0, nextAt: 0, bytes: 52188480 } as unknown as UploadItem;
const uriPart = (i: UploadItem) => ({ uri: "file://" + i.localPath, name: i.filename, type: "application/fits" });

test("a {uri} file part goes to the native uploader, never to fetch", async () => {
  let fetched = 0;
  const calls: any[] = [];
  const send = httpSender({
    baseUrl: () => "https://srv.example/", headers: () => ({ Authorization: "Bearer t" }), filePart: uriPart,
    fetchImpl: (async () => { fetched++; return new Response("{}"); }) as any,
    nativeUpload: async (o) => { calls.push(o); o.onProgress?.(10, 10); return { status: 202, body: JSON.stringify({ sub: { id: "p1" } }) }; },
  });
  const r = await send(item);
  assert.equal(fetched, 0);
  assert.equal(r.status, 202); assert.equal(r.body.sub.id, "p1");
  assert.equal(calls[0].url, "https://srv.example/api/stacks/abc/subs");
  assert.equal(calls[0].fileUri, "file:///var/mobile/x/Light_0001.fit");
  assert.deepEqual(calls[0].fields, { rig: "asiair", upload_id: "q1", frame_type: "flat" });
  assert.equal(calls[0].headers.Authorization, "Bearer t");
});

test("without XHR or a native uploader a {uri} part fails loudly (app error), still no fetch", async () => {
  let fetched = 0;
  const send = httpSender({ baseUrl: () => "https://srv.example", filePart: uriPart, fetchImpl: (async () => { fetched++; return new Response("{}"); }) as any });
  await assert.rejects(send(item), (e: unknown) => e instanceof UploadAppError);
  assert.equal(fetched, 0);
});

test("a Blob part (web/Node) still uses fetch + FormData", async () => {
  let body: any = null;
  const send = httpSender({ baseUrl: () => "https://srv.example", filePart: () => new Blob([new Uint8Array(4)]),
    fetchImpl: (async (_u: string, init: any) => { body = init.body; return new Response('{"ok":1}', { status: 200 }); }) as any });
  const r = await send(item);
  assert.equal(r.status, 200); assert.ok(body instanceof FormData);
});

function walk(dir: string, out: string[] = []) {
  for (const f of readdirSync(dir)) {
    const p = join(dir, f);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (/\.(ts|tsx)$/.test(f)) out.push(p);
  }
  return out;
}

test("audit: FormData is built in exactly one place (the upload sender, Blob parts only)", () => {
  const files = [...walk(join(__dirname, "../src")), ...walk(join(__dirname, "../app"))];
  const users = files.filter((f) => /new FormData\(/.test(readFileSync(f, "utf8"))).map((f) => f.split("/mobile/")[1]);
  assert.deepEqual(users, ["src/asiair/uploadQueue.ts"]);
  const q = readFileSync(join(__dirname, "../src/asiair/uploadQueue.ts"), "utf8");
  assert.match(q, /if \(native\) throw new UploadAppError/); // the guard right before the only fetch with a FormData body
});

test("sha256Js (Hermes fallback) matches node crypto", () => {
  for (const n of [0, 1, 55, 56, 63, 64, 65, 1000, 70000]) {
    const b = new Uint8Array(n).map((_, i) => (i * 7 + 3) & 255);
    assert.equal(sha256Js(b), createHash("sha256").update(b).digest("hex"), `n=${n}`);
  }
});

import { classifyUploadError, MemoryQueueStore, UploadQueue } from "../src/asiair/uploadQueue";

test("upload errors are classified, not all 'offline'", () => {
  assert.equal(classifyUploadError(new Error("Unsupported FormDataPart implementation")).kind, "app_error");
  assert.equal(classifyUploadError(new Error("Unsupported FormDataPart implementation")).retry, false);
  assert.equal(classifyUploadError(new Error("network error"), false).kind, "offline");
  assert.equal(classifyUploadError(new Error("network error"), true).kind, "server_unreachable");
  assert.equal(classifyUploadError(new Error("network error")).kind, "network");
  assert.equal(classifyUploadError(new Error("upload stalled for 60 s")).kind, "stalled");
  assert.equal(classifyUploadError(new Error("server took too long to answer")).kind, "timeout");
  assert.equal(classifyUploadError(new UploadAppError("x")).kind, "app_error");
});

test("queue: an app error fails the item with the real text (no endless 'offline' retries) and reports upload_error", async () => {
  const seen: any[] = [];
  const q = new UploadQueue(new MemoryQueueStore(), async () => { throw new Error("Unsupported FormDataPart implementation"); },
    { online: () => true, onUploadError: (_i, e) => seen.push(e) });
  await q.init();
  await q.enqueue({ sourceKey: "a", localPath: "/x/a.fit", filename: "a.fit", stackId: "s", frameType: "light" } as any);
  await q.pump();
  assert.equal(q.items[0].state, "failed");
  assert.equal(q.items[0].errorKind, "app_error");
  assert.match(q.items[0].error!, /App error, not the network: Unsupported FormDataPart/);
  assert.equal(seen[0].kind, "app_error");
  const q2 = new UploadQueue(new MemoryQueueStore(), async () => { throw new Error("network error"); }, { online: () => false });
  await q2.init();
  await q2.enqueue({ sourceKey: "b", localPath: "/x/b.fit", filename: "b.fit", stackId: "s", frameType: "light" } as any);
  await q2.pump();
  assert.equal(q2.items[0].state, "queued"); assert.equal(q2.items[0].errorKind, "offline");
  assert.match(q2.items[0].error!, /No internet on this phone/);
});
