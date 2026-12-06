// The web room was still polling /api/parties, /me/rigs and /messages every 3 s while its socket was open.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createReload, shouldPoll } from "../src/livePoll";

test("an open party socket skips polling, and a closed one polls again", () => {
  assert.equal(shouldPoll(true), false);
  assert.equal(shouldPoll(false), true);
});

test("a burst of socket events reloads once", async () => {
  let n = 0;
  const reload = createReload(30);
  reload(() => { n += 1; });
  reload(() => { n += 1; });
  reload(() => { n += 1; });
  await new Promise((ok) => setTimeout(ok, 80));
  assert.equal(n, 1);
});
