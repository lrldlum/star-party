// The upload queue survives an api restart, for lights and calibration (Nov 22 2026 regression: after a restart
// the app hopped to another server and looped "Uploading ... 52/52 MB" on 401s; calibration never landed).
// A real HTTP server on localhost is stopped mid-upload (connections cut, port refused) and started again.
import { test } from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo, Socket } from "node:net";
import { httpSender, MemoryQueueStore, UploadQueue } from "../src/asiair/uploadQueue";
import { _resetRecover, recoverServer } from "../src/serverConfig";

function fakeApi() {
  const got = new Map<string, string>(); // upload_id -> frame_type (dedup, like the server)
  let requests = 0;
  let killNext = 0; // cut this many requests mid-body (the process dies)
  const sockets = new Set<Socket>();
  const handler = (req: http.IncomingMessage, res: http.ServerResponse) => {
    if (req.method === "GET" && req.url === "/api/health") { res.end(JSON.stringify({ ok: true, service: "stacktogether" })); return; }
    requests++;
    if (killNext > 0) { killNext--; req.socket.destroy(); return; }
    const chunks: Buffer[] = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", () => {
      const body = Buffer.concat(chunks).toString("latin1");
      const uid = /name="upload_id"\r\n\r\n([^\r]+)/.exec(body)?.[1] ?? "?";
      const ft = /name="frame_type"\r\n\r\n([^\r]+)/.exec(body)?.[1] ?? "light";
      got.set(uid, ft);
      res.setHeader("content-type", "application/json");
      res.end(JSON.stringify({ sub: { id: got.size, status: "queued" } }));
    });
  };
  let srv = http.createServer(handler);
  srv.on("connection", (s) => { sockets.add(s); s.on("close", () => sockets.delete(s)); });
  return {
    got, get requests() { return requests; },
    killNextRequest() { killNext = 1; },
    async start(port = 0) {
      await new Promise<void>((r) => srv.listen(port, "127.0.0.1", r));
      return (srv.address() as AddressInfo).port;
    },
    async stop() { for (const s of sockets) s.destroy(); await new Promise<void>((r) => srv.close(() => r())); },
    async restart(port: number, downMs: number) {
      await this.stop();
      await new Promise((r) => setTimeout(r, downMs)); // port refused meanwhile
      srv = http.createServer(handler);
      srv.on("connection", (s) => { sockets.add(s); s.on("close", () => sockets.delete(s)); });
      await this.start(port);
    },
  };
}

test("an api restart mid-upload: every light and calibration frame lands on the same server, once", { timeout: 30000 }, async () => {
  _resetRecover();
  const api = fakeApi();
  const port = await api.start();
  let server = `http://127.0.0.1:${port}`;
  const hops: string[] = [];
  // The production config names a different (healthy) server: the app must NOT move there during a restart.
  const prodNet = async (url: string) => {
    if (url.startsWith("https://cfg.example")) return { ok: true, status: 200, text: async () => JSON.stringify({ api: "https://prod.example" }) };
    if (url.startsWith("https://prod.example")) return { ok: true, status: 200, text: async () => JSON.stringify({ ok: true, service: "stacktogether" }) };
    return fetch(url);
  };
  const errors: string[] = [];
  let q!: UploadQueue;
  // The other server does not know this session (exactly what the live api answered in the regression).
  const fetchImpl = (async (url: any, init?: any) => String(url).startsWith("https://prod.example")
    ? new Response(JSON.stringify({ detail: "Unauthorized" }), { status: 401, headers: { "content-type": "application/json" } })
    : fetch(url, init)) as typeof fetch;
  const send = httpSender({ baseUrl: () => server, filePart: () => new Blob([new Uint8Array(64 * 1024)]), fetchImpl });
  q = new UploadQueue(new MemoryQueueStore(), send, {
    baseDelayMs: 50, maxDelayMs: 300, online: () => true,
    // exactly what controller.ts does on a network-type failure
    onUploadError: (_item, e) => {
      errors.push(e.kind);
      void recoverServer(server, async (u) => { hops.push(u); server = u; },
        { checkCurrent: true, minGapMs: 0, f: prodNet as any, configUrl: "https://cfg.example/server.json" }).then(() => q.wake());
    },
  });
  await q.init();
  const items = [
    { name: "Light_1.fit", frameType: "light" as const }, { name: "Light_2.fit", frameType: "light" as const },
    { name: "Bias_1.fit", frameType: "bias" as const }, { name: "Dark_1.fit", frameType: "dark" as const },
    { name: "Flat_1.fit", frameType: "flat" as const }, { name: "Flat_2.fit", frameType: "flat" as const },
  ];
  for (const it of items) await q.enqueue({ sourceKey: it.name, localPath: `/tmp/${it.name}`, filename: it.name, stackId: "s1", frameType: it.frameType, bytes: 65536 });

  api.killNextRequest(); // the first send dies with the process
  const pump = q.pump();
  await new Promise((r) => setTimeout(r, 30));
  await api.restart(port, 1500); // ~1.5 s of "connection refused"
  await pump;
  const deadline = Date.now() + 10000;
  while (q.items.some((i) => i.state !== "done") && Date.now() < deadline) { await q.pump(); await new Promise((r) => setTimeout(r, 100)); }
  await api.stop();

  assert.deepEqual(q.items.map((i) => i.state), items.map(() => "done"), JSON.stringify(q.items.map((i) => [i.filename, i.state, i.error])));
  assert.deepEqual(hops, [], "the app must stay on its server through a restart");
  assert.equal(server, `http://127.0.0.1:${port}`);
  assert.ok(errors.length >= 1, "the restart was felt (at least one failed attempt)");
  const fts = [...api.got.values()].sort();
  assert.deepEqual(fts, ["bias", "dark", "flat", "flat", "light", "light"]);
  assert.equal(api.got.size, items.length); // each upload_id exactly once on the server
});
