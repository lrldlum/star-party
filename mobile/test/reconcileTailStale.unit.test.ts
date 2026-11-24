// Repro for QA IPA d8683d1 P2-1 (evidence-ipa-d8683d1-qa/repro/reconcile_tail_stale.test.mts), ported to the suite.
// PartyChat's 30 s fullTail() applies reconcileTail(prev, tail). When the tail response is slow (server busy) and
// messages newer than the tail arrive meanwhile via WS / the POST reply, the old reconcileTail dropped them (it kept
// only prev ids < the tail's lowest id). catchUp (?after_id=lastId) never refetched them because a later message had
// already raised lastId, so they reappeared only at the next fullTail (up to 30 s later). Live: Host missed 3/30.
import { test } from "node:test";
import assert from "node:assert/strict";
import { lastId, mergeMessages, reconcileTail, type ChatMessage } from "../src/chatSync";

const msg = (id: number, over: Partial<ChatMessage> = {}): ChatMessage => ({
  id, kind: "chat", body: `m${id}`, user_id: 1, display_name: "u", created_at: "2026-11-24T20:04:00Z", deleted: false, ...over,
});
const range = (a: number, b: number) => Array.from({ length: b - a + 1 }, (_, i) => a + i);

test("P2-1: a stale (slow) tail never drops messages newer than the tail window", () => {
  let feed = mergeMessages([], range(1, 10).map((i) => msg(i)));
  const staleTail = range(1, 10).map((i) => msg(i));                // read on the server before 11-13 existed
  feed = mergeMessages(feed, [msg(11)]);                             // WS
  feed = mergeMessages(feed, [msg(12)]);                             // own POST reply
  feed = mergeMessages(feed, [msg(13)]);                             // WS
  feed = reconcileTail(feed, staleTail, []);                         // the slow tail response lands
  feed = mergeMessages(feed, [msg(14)]);                             // a later message via WS
  assert.equal(lastId(feed), 14, "catchUp would ask ?after_id=14 and never refetch 11-13");
  const ids = feed.map((m) => m.id);
  const missing = [11, 12, 13, 14].filter((i) => !ids.includes(i));
  assert.deepEqual(missing, [], `missing ${JSON.stringify(missing)}`);
  assert.deepEqual(ids, range(1, 14));
});

test("P2-1: the tail is still authoritative inside its own [lo, hi] window", () => {
  // Local 5 is gone on the server (inside the window) -> dropped; 12 is newer than the window -> kept; 1 is older -> kept.
  const prev = [1, 3, 4, 5, 6, 12].map((i) => msg(i));
  const tail = [3, 4, 6].map((i) => msg(i, { body: `server${i}` }));
  const out = reconcileTail(prev, tail, []);
  assert.deepEqual(out.map((m) => m.id), [1, 3, 4, 6, 12]);
  assert.equal(out.find((m) => m.id === 4)?.body, "server4", "server copy wins inside the window");
});
