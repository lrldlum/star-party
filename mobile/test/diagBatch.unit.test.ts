// A 50-event diag batch of long strings used to exceed the unsigned 64 KiB cap and get 413.
import { test } from "node:test";
import assert from "node:assert/strict";
import { configureDiag, diag, flush, _resetDiag } from "../src/diag";

test("a long diag batch is split under 64 KiB instead of being dropped", async () => {
  _resetDiag();
  try {
    configureDiag({
      server: () => "http://127.0.0.1",
      token: () => null,
      installId: () => "install-1",
    });
    for (let i = 0; i < 50; i++) {
      const fields: Record<string, string> = {};
      for (let k = 0; k < 8; k++) fields["f" + k] = "x".repeat(500);
      diag("bulk", fields);
    }
    const bodies: string[] = [];
    const fetchImpl = async (_url: string, init?: { body?: string }) => {
      bodies.push(String(init?.body ?? ""));
      return { status: 200 } as Response;
    };
    let sent = 0;
    while (sent < 50) {
      const n = await flush(fetchImpl as typeof fetch);
      assert.ok(n > 0, "a batch stalled");
      sent += n;
      assert.ok(bodies.length < 20, "the split ran away");
    }
    assert.ok(bodies.length >= 2, "one post would be over 64 KiB");
    const encoder = new TextEncoder();
    for (const body of bodies) assert.ok(encoder.encode(body).length < 64 * 1024, `batch is ${encoder.encode(body).length} bytes`);
    const events = bodies.flatMap((body) => JSON.parse(body).events as unknown[]);
    assert.equal(events.length, 50);
  } finally {
    _resetDiag();
  }
});

test("emoji and CJK are counted in UTF-8 bytes, and a 413 halves instead of dropping", async () => {
  _resetDiag();
  try {
    configureDiag({
      server: () => "http://127.0.0.1",
      token: () => null,
      installId: () => "install-1",
    });
    // "你" is 1 JS char and 3 bytes. "😀" is 2 chars and 4 bytes.
    // A batch that is under 60k characters can still be over 60 KiB.
    const note = "你".repeat(1500) + "😀".repeat(200);
    for (let i = 0; i < 20; i++) diag("bulk", { note, i: String(i) });
    const bodies: string[] = [];
    let calls = 0;
    const fetchImpl = async (_url: string, init?: { body?: string }) => {
      calls += 1;
      const body = String(init?.body ?? "");
      bodies.push(body);
      if (calls === 1) return { status: 413 } as Response;
      return { status: 200 } as Response;
    };
    const n = await flush(fetchImpl as typeof fetch);
    assert.ok(n > 0 && n < 20, "the 413 should send a smaller batch, not drop it");
    assert.ok(bodies.length >= 2);
    const encoder = new TextEncoder();
    const first = encoder.encode(bodies[0]).length;
    const second = encoder.encode(bodies[1]).length;
    assert.ok(second < first, "the retry is a halved batch");
    assert.ok(second < 64 * 1024);
    // String length would have treated this as smaller than it is on the wire.
    assert.ok(first > bodies[0].length);
  } finally {
    _resetDiag();
  }
});

test("the next flush starts from the size that got through, not 60 KiB again", async () => {
  _resetDiag();
  try {
    configureDiag({
      server: () => "http://127.0.0.1",
      token: () => null,
      installId: () => "install-1",
    });
    const note = "你".repeat(1500) + "😀".repeat(200);
    for (let i = 0; i < 20; i++) diag("bulk", { note, i: String(i) });
    const sizes: number[] = [];
    let calls = 0;
    const encoder = new TextEncoder();
    const fetchImpl = async (_url: string, init?: { body?: string }) => {
      calls += 1;
      const body = String(init?.body ?? "");
      sizes.push(encoder.encode(body).length);
      if (sizes.length === 1) return { status: 413 } as Response;
      return { status: 200 } as Response;
    };
    await flush(fetchImpl as typeof fetch);
    const refused = sizes[0];
    const before = sizes.length;
    for (let i = 0; i < 20; i++) diag("bulk", { note, i: String(i) });
    await flush(fetchImpl as typeof fetch);
    assert.equal(sizes.length, before + 1, "the next flush should not try the size that was refused");
    assert.ok(sizes[sizes.length - 1] < refused, `restarted at ${sizes[sizes.length - 1]} after a refusal of ${refused}`);
  } finally {
    _resetDiag();
  }
});
