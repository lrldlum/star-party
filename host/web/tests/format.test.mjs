import assert from "node:assert/strict";
import test from "node:test";

import { formatAgo, formatBytes, pulledCount, usedPercent } from "../static/js/format.js";
import { POLL_BACKOFF_MS, POLL_OK_MS, createGeneration, nextDelay } from "../static/js/poll.js";

test("relative time uses the host page wording", () => {
  const now = 1_700_000_000_000;
  assert.equal(formatAgo(null, now), "no frames yet");
  assert.equal(formatAgo(now / 1000 - 2, now), "just now");
  assert.equal(formatAgo(now / 1000 - 12, now), "12 s ago");
  assert.equal(formatAgo(now / 1000 - 60, now), "1 min ago");
  assert.equal(formatAgo(now / 1000 - 120, now), "2 min ago");
  assert.equal(formatAgo(now / 1000 - 3600, now), "1 h ago");
  assert.equal(formatAgo(now / 1000 - 7200, now), "2 h ago");
  assert.equal(formatAgo(now / 1000 - 86400, now), "1 d ago");
});

test("byte sizes use 1024-based units", () => {
  assert.equal(formatBytes(0), "0 B");
  assert.equal(formatBytes(1536), "1.5 KiB");
  assert.equal(formatBytes(12 * 2 ** 30), "12.0 GiB");
  assert.equal(formatBytes(100 * 2 ** 30), "100.0 GiB");
});

test("storage percent stays on the bar", () => {
  assert.equal(usedPercent(50, 0), 0);
  assert.equal(usedPercent(50, 100), 50);
  assert.equal(usedPercent(150, 100), 100);
});

test("recovered frames replace a zero Pulled count and keep a mixed count labeled", () => {
  assert.deepEqual(pulledCount(0, 0), { label: "Pulled", value: "0" });
  assert.deepEqual(pulledCount(0, 4), { label: "Recovered", value: "4" });
  assert.deepEqual(pulledCount(2, 4), { label: "Pulled", value: "2 (4 recovered)" });
});

test("a sign-in generation makes the first 401 stale", () => {
  const sessions = createGeneration();
  const probe = sessions.current();
  const signedIn = sessions.bump();
  assert.equal(sessions.stale(probe), true);
  assert.equal(sessions.stale(signedIn), false);
});

test("status polling backs off from 2s to 10s", () => {
  assert.equal(POLL_OK_MS, 2000);
  assert.equal(POLL_BACKOFF_MS, 10000);
  assert.equal(nextDelay(true), 2000);
  assert.equal(nextDelay(false), 10000);
});
