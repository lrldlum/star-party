// Repro for QA IPA d8683d1 P3-3 (evidence-ipa-d8683d1-qa/repro/readrange_unhandled.test.mts), ported to the suite.
// SmbFile.readRange left its in-flight READ promises without a rejection handler while it awaited onChunk. A
// connection drop during that await (watch preempts calibration: conn.drop() -> SmbClient.close() rejects every
// pending request) raised unhandled rejections: a crash in Node, LogBox in an RN dev build, logged in release.
import { test } from "node:test";
import assert from "node:assert/strict";
import { SmbFile } from "../src/asiair/smb/client";

test("P3-3: a drop while onChunk is awaited rejects readRange once, with no unhandled rejections", async () => {
  let unhandled = 0;
  const onUnhandled = () => { unhandled++; };
  process.on("unhandledRejection", onUnhandled);
  try {
    const rejects: ((e: Error) => void)[] = [];
    const fake: any = Object.create(SmbFile.prototype);
    fake.tree = { client: { maxRead: 1024 } };
    let n = 0;
    let closed: Error | null = null;
    fake.read = (_at: number, len: number) =>
      closed ? Promise.reject(closed) : n++ === 0 ? Promise.resolve(new Uint8Array(len)) : new Promise<Uint8Array>((_, rej) => rejects.push(rej));
    let err: any = null;
    await fake.readRange(0, 8192, async () => {
      await new Promise((r) => setTimeout(r, 20));
      const e = new Error("closed");
      closed = e;
      for (const r of rejects) r(e); // conn.drop() while the chunk is being written / uploaded
      await new Promise((r) => setTimeout(r, 50));
    }, 4).catch((e: any) => { err = e; });
    await new Promise((r) => setTimeout(r, 50));
    assert.equal(err?.message, "closed", "the real awaiter still sees the error");
    assert.equal(unhandled, 0, `unhandled: ${unhandled}`);
  } finally {
    process.off("unhandledRejection", onUnhandled);
  }
});
