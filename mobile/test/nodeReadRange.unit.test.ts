// QA 263bb4b P3: the Node sink has readRange, so Node e2e runs take the same resumable path as iOS (spilled light
// streams and calibration from the phone's copy) instead of silently falling back to a whole multipart upload.
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { nodeSink } from "../src/asiair/node/fs";
import { resumableSend } from "../src/asiair/streamUpload";

test("node sink readRange returns exact byte ranges (and short at EOF)", async () => {
  const p = join(mkdtempSync(join(tmpdir(), "rr-")), "f.bin");
  const data = new Uint8Array(10_000).map((_, i) => i % 251);
  writeFileSync(p, data);
  assert.ok(nodeSink.readRange, "readRange present");
  assert.deepEqual([...(await nodeSink.readRange!(p, 1234, 100))], [...data.subarray(1234, 1334)]);
  assert.equal((await nodeSink.readRange!(p, 9_990, 100)).length, 10);
});

test("calibration over the resumable protocol from a Node copy resumes at the server's offset", async () => {
  const p = join(mkdtempSync(join(tmpdir(), "rr-")), "bias.fit");
  const size = 9 * 1024 * 1024 + 17;
  const data = new Uint8Array(size).map((_, i) => (i * 7) % 256);
  writeFileSync(p, data);
  const got = new Uint8Array(size);
  let have = 5 * 1024 * 1024; // the server already holds 5 MB from a pre-empted attempt
  got.set(data.subarray(0, have));
  const puts: number[] = [];
  const http = async (method: string, path: string, init: any) => {
    if (method === "POST" && /stream$/.test(path)) return { status: 200, body: { token: "t", offset: have } };
    if (method === "PUT") {
      const off = Number(init.headers["Upload-Offset"]);
      got.set(init.body, off); have = off + init.body.length; puts.push(init.body.length);
      return { status: 200, body: { offset: have } };
    }
    return { status: 200, body: { sub: { id: "b" } } };
  };
  const r = await resumableSend(http as any, (pp, o, n) => nodeSink.readRange!(pp, o, n),
    { id: "u", localPath: p, filename: "bias.fit", bytes: size, rig: "asiair", frameType: "bias", stackId: "s" });
  assert.equal(r.status, 200);
  assert.equal(r.resumedAt, 5 * 1024 * 1024);
  assert.equal(puts.reduce((a, b) => a + b, 0), size - 5 * 1024 * 1024, "only the missing bytes were sent");
  assert.deepEqual(Buffer.from(got).equals(Buffer.from(data)), true);
});
