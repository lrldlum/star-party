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
    for (const body of bodies) assert.ok(body.length < 64 * 1024, `batch is ${body.length} bytes`);
    const events = bodies.flatMap((body) => JSON.parse(body).events as unknown[]);
    assert.equal(events.length, 50);
  } finally {
    _resetDiag();
  }
});
