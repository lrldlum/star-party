// QA B4 (ff06f8f): after the host changes the target, every client must drop the old stack. The old guard compared
// `stack.stack_id`, which the API never sends (it sends `engine_stack_id`), so undefined === undefined kept v4 forever.
import { test } from "node:test";
import assert from "node:assert/strict";
import { applyPartyResponse, beginFetch, initialRoom, keepPreviousStack, stackIdentity, type RoomState } from "../src/partySync";

const eng = (id: string | undefined, v: number, extra: any = {}) =>
  ({ ...(id ? { engine_stack_id: id } : {}), name: "M42", stack_version: v, preview_version: v, accepted_count: v,
     preview_url: `/api/engine/stacks/${id ?? "x"}/live/preview.png?v=${v}`, ...extra });

function apply(st: RoomState, party: any): RoomState {
  const [s1, tick] = beginFetch(st);
  return applyPartyResponse(s1, tick, { party });
}

test("B4: target change clearing the active stack (v4 -> null) clears it on screen", () => {
  let st = apply(initialRoom(), { id: 1, target_id: 10, stack: eng("a", 4) });
  assert.equal(st.data.party.stack.preview_version, 4);
  st = apply(st, { id: 1, target_id: 11, stack: null });
  assert.equal(st.data.party.stack, null);
});

test("B4: target change to an EMPTY shared stack (version 0, no preview) replaces the old engine stack", () => {
  let st = apply(initialRoom(), { id: 1, target_id: 10, stack: eng("a", 4) });
  const empty = { name: "M13", target_id: 11, accepted_count: 0, stack_version: 0, preview_url: null, status: "waiting" };
  st = apply(st, { id: 1, target_id: 11, stack: empty });
  assert.deepEqual(st.data.party.stack, empty);
  assert.equal(st.data.party.stack.preview_url, null);
});

test("B4: a new engine_stack_id with a LOWER version is a brand-new stack (old a v9 -> new b v1)", () => {
  let st = apply(initialRoom(), { id: 1, target_id: 10, stack: eng("a", 9) });
  st = apply(st, { id: 1, target_id: 10, stack: eng("b", 1) });
  assert.equal(st.data.party.stack.engine_stack_id, "b");
  assert.equal(st.data.party.stack.preview_version, 1);
  // and across a target change too
  st = apply(st, { id: 1, target_id: 12, stack: eng("c", 1) });
  assert.equal(st.data.party.stack.engine_stack_id, "c");
});

test("B4: a missing engine_stack_id is never 'the same stack' as another one", () => {
  assert.equal(stackIdentity({ stack_version: 4 }), null);
  assert.equal(stackIdentity(null), null);
  assert.equal(stackIdentity(eng("a", 1)), "engine:a");
  assert.equal(stackIdentity({ target_id: 7, stack_version: 2 }), "target:7");
  assert.notEqual(stackIdentity({ target_id: 7 }), stackIdentity(eng("7", 1)));
  // both ids missing: the reply wins (never undefined === undefined)
  assert.equal(keepPreviousStack({ target_id: 1, stack: eng(undefined, 4) }, { target_id: 1, stack: eng(undefined, 3) }), false);
  // one side missing: the reply wins
  let st = apply(initialRoom(), { id: 1, target_id: 10, stack: eng("a", 4) });
  st = apply(st, { id: 1, target_id: 10, stack: eng(undefined, 2) });
  assert.equal(st.data.party.stack.preview_version, 2);
  assert.equal(st.data.party.stack.engine_stack_id, undefined);
});

test("B4: the SAME engine_stack_id still rejects a stale out-of-order lower version (v4 -> v3 ignored)", () => {
  let st = apply(initialRoom(), { id: 1, target_id: 10, stack: eng("a", 4) });
  st = apply(st, { id: 1, target_id: 10, stack: eng("a", 3) });
  assert.equal(st.data.party.stack.preview_version, 4);
  st = apply(st, { id: 1, target_id: 10, stack: eng("a", 5) });
  assert.equal(st.data.party.stack.preview_version, 5);
  // same shared target stack too
  st = apply(initialRoom(), { id: 1, target_id: 10, stack: { target_id: 10, stack_version: 6 } });
  st = apply(st, { id: 1, target_id: 10, stack: { target_id: 10, stack_version: 5 } });
  assert.equal(st.data.party.stack.stack_version, 6);
});

test("B4: the stage drops the old image when the stack identity changes or the preview is cleared", async () => {
  const fs = await import("node:fs");
  const src = fs.readFileSync(new URL("../src/ZoomableLiveImage.tsx", import.meta.url), "utf8");
  assert.match(src, /const identity = stackIdentity\(stack\);/);
  assert.match(src, /setShown\(null\);\s*setFullShown\(null\);\s*\}, \[identity\]\)/);
  assert.match(src, /if \(!uri\) \{ setShown\(null\); setFullShown\(null\); \}/);
});

test("B4: the WS target event clears the stack at once and drops a GET that left before the change", async () => {
  const { applyTargetEvent } = await import("../src/partySync");
  let st = apply(initialRoom(), { id: 1, target_id: 10, stack: eng("a", 4) });
  const [s1, staleTick] = beginFetch(st); // GET leaves before the host's PATCH lands
  st = applyTargetEvent(s1, { target_id: 11, stack: null });
  assert.equal(st.data.party.stack, null);
  assert.equal(st.data.party.target_id, 11);
  st = applyPartyResponse(st, staleTick, { party: { id: 1, target_id: 10, stack: eng("a", 4) } });
  assert.equal(st.data.party.stack, null, "the stale pre-change reply is dropped");
  st = apply(st, { id: 1, target_id: 11, stack: eng("b", 1) });
  assert.equal(st.data.party.stack.engine_stack_id, "b");
});
