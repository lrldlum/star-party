// v5 Live View + multi-user zero-desync pure rules (Nov 23 2026).
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  addedSince, applyDelete, isNearBottom, mergeMessages, nameColor, HOST_COLOR, NAME_COLORS, NEAR_BOTTOM_PX, newMessagesLabel,
  onNewMessages, reconcileTail, showCounter, systemRow, type ChatMessage,
} from "../src/chatSync";
import { applyMembersEvent, applyPartyResponse, beginFetch, initialRoom, stackEventIsNewer, viewerDropped } from "../src/partySync";
import { clampScale, coverSize, doubleTap, panBounds, rubber, shouldLoadFull, viewportRect, wheelZoom, FULL_RES_MIN_SCALE } from "../src/zoom";
import { rootStripHidden, uploadStripModel } from "../src/uploadStrip";
import { cardArtKey } from "../src/v5/artKey";
import { sameOriginServer } from "../src/serverConfig";
import { isRoomOpen, reconnectNow, subscribeParty } from "../src/partySocket";

const msg = (id: number, over: Partial<ChatMessage> = {}): ChatMessage => ({
  id, kind: "chat", body: `m${id}`, display_name: "A", user_id: 1, created_at: "2026-11-23T00:00:00Z", deleted: false, ...over,
});

// ---- chat merge
test("mergeMessages dedupes by id and keeps strict ascending order whatever order WS / POST / poll arrive in", () => {
  let list: ChatMessage[] = [];
  list = mergeMessages(list, [msg(3)]);            // WS echo
  list = mergeMessages(list, [msg(1), msg(2)]);    // catch-up poll
  list = mergeMessages(list, [msg(3)]);            // POST reply (duplicate)
  assert.deepEqual(list.map((m) => m.id), [1, 2, 3]);
  const same = mergeMessages(list, [msg(2)]);
  assert.equal(same, list, "unchanged merge returns the same array (no re-render)");
});

test("deletes are sticky: a stale copy can never resurrect a deleted message", () => {
  let list = mergeMessages([], [msg(1), msg(2)]);
  list = applyDelete(list, 2);
  assert.equal(list[1].deleted, true);
  assert.equal(list[1].body, "");
  list = mergeMessages(list, [msg(2)]); // stale poll fetched before the delete
  assert.equal(list[1].deleted, true);
  list = reconcileTail(list, [msg(1), msg(2)]); // stale tail
  assert.equal(list[1].deleted, true);
});

test("reconcileTail converges missed messages and missed deletes after a reconnect", () => {
  const local = mergeMessages([], [msg(1), msg(2), msg(3)]);
  const tail = [msg(2, { deleted: true, body: "" }), msg(3), msg(4), msg(5)];
  const out = reconcileTail(local, tail, [2]);
  assert.deepEqual(out.map((m) => [m.id, m.deleted]), [[1, false], [2, true], [3, false], [4, false], [5, false]]);
  assert.equal(reconcileTail(out, tail, [2]), out, "identity when nothing changed");
});

test("name colours: host always pri, guests deterministic from the palette", () => {
  assert.equal(nameColor(5, true), HOST_COLOR);
  assert.equal(nameColor(5, false), nameColor(5, false));
  assert.ok(NAME_COLORS.includes(nameColor(9, false)));
});

test("system rows: Master updated lead with layers icon; joins/leaves get users", () => {
  assert.deepEqual(systemRow("Master updated · 97 subs · 388 min integration"), { icon: "layers", lead: "Master updated", rest: " · 97 subs · 388 min integration" });
  assert.equal(systemRow("Guest left the party").icon, "users");
  assert.equal(systemRow("Party started").icon, "star");
  const framing = "Framing lock v2 (suggested settings, not a command): M42 · RA 83.800° Dec -5.400° · rotation 1.0°. The ASIAIR stays read-only.";
  assert.equal(systemRow(framing).rest, framing);
});

// ---- QA P2-M2 scroll rules
test("P2-M2: near bottom is within 80 px of the end", () => {
  assert.equal(NEAR_BOTTOM_PX, 80);
  assert.equal(isNearBottom({ contentHeight: 1000, layoutHeight: 400, offsetY: 600 }), true);
  assert.equal(isNearBottom({ contentHeight: 1000, layoutHeight: 400, offsetY: 520 }), true);
  assert.equal(isNearBottom({ contentHeight: 1000, layoutHeight: 400, offsetY: 519 }), false);
});

test("P2-M2: auto-scroll only near the bottom or after your own send; otherwise count for the chip", () => {
  const added = [msg(10, { user_id: 2 }), msg(11, { user_id: 3 })];
  assert.deepEqual(onNewMessages({ nearBottom: true, justSent: false, unseen: 0 }, added, 1), { scroll: true, unseen: 0 });
  assert.deepEqual(onNewMessages({ nearBottom: false, justSent: true, unseen: 4 }, added, 1), { scroll: true, unseen: 0 });
  assert.deepEqual(onNewMessages({ nearBottom: false, justSent: false, unseen: 1 }, added, 1), { scroll: false, unseen: 3 });
  // my own echo (from another tab) while scrolled up does not count
  assert.deepEqual(onNewMessages({ nearBottom: false, justSent: false, unseen: 0 }, [msg(12, { user_id: 1 })], 1), { scroll: false, unseen: 0 });
  assert.deepEqual(onNewMessages({ nearBottom: false, justSent: false, unseen: 2 }, [], 1), { scroll: false, unseen: 2 });
  assert.equal(newMessagesLabel(0), "New messages ↓");
  assert.equal(newMessagesLabel(1), "1 new message ↓");
  assert.equal(newMessagesLabel(3), "3 new messages ↓");
  const prev = [msg(1), msg(2)];
  assert.deepEqual(addedSince(prev, [...prev, msg(3)]).map((m) => m.id), [3]);
  assert.deepEqual(addedSince(prev, prev), []);
  assert.equal(showCounter(459, 500), false);
  assert.equal(showCounter(460, 500), true);
});

// ---- party reconciliation
test("party sync: an out-of-order GET reply never overwrites a newer one", () => {
  let st = initialRoom();
  let t1: number, t2: number;
  [st, t1] = beginFetch(st);
  [st, t2] = beginFetch(st);
  st = applyPartyResponse(st, t2, { party: { id: 1, member_count: 3 }, members: [{ id: 1 }, { id: 2 }, { id: 3 }] });
  const after = applyPartyResponse(st, t1, { party: { id: 1, member_count: 2 }, members: [{ id: 1 }, { id: 2 }] });
  assert.equal(after, st, "stale reply dropped");
});

test("party sync: a members event replaces the list atomically and a GET that left earlier cannot regress it", () => {
  let st = initialRoom();
  let t: number;
  [st, t] = beginFetch(st);
  st = applyPartyResponse(st, t, { party: { id: 1, is_member: true, member_count: 2 }, members: [{ id: 1, display_name: "H", is_host: true }, { id: 2, display_name: "G", is_host: false }] });
  let t2: number;
  [st, t2] = beginFetch(st); // request leaves
  st = applyMembersEvent(st, { members: [{ id: 1, display_name: "H", is_host: true }, { id: 2, display_name: "G", is_host: false }, { id: 3, display_name: "G2", is_host: false }], member_count: 3 });
  st = applyPartyResponse(st, t2, { party: { id: 1, is_member: true, member_count: 2 }, members: [{ id: 1, display_name: "H", is_host: true }, { id: 2, display_name: "G", is_host: false }] });
  assert.equal(st.data.members.length, 3);
  assert.equal(st.data.party.member_count, 3);
  assert.equal(viewerDropped(st, 2), false);
  st = applyMembersEvent(st, { members: [{ id: 1, display_name: "H", is_host: true }], member_count: 1 });
  assert.equal(viewerDropped(st, 2), true, "a members event without me -> re-fetch now");
});

test("party sync: the live preview never goes backwards within a stack", () => {
  let st = initialRoom();
  let a: number, b: number;
  [st, a] = beginFetch(st);
  st = applyPartyResponse(st, a, { party: { id: 1, stack: { engine_stack_id: "s9", stack_version: 5, preview_version: 5 } } });
  [st, b] = beginFetch(st);
  st = applyPartyResponse(st, b, { party: { id: 1, stack: { engine_stack_id: "s9", stack_version: 4, preview_version: 4 } } });
  assert.equal(st.data.party.stack.stack_version, 5);
  assert.equal(stackEventIsNewer(st, { version: 6 }), true);
  assert.equal(stackEventIsNewer(st, { version: 5 }), false);
});

// ---- zoom
test("zoom: clamp, rubber band, pan bounds, double tap 2.5x, wheel zoom about the cursor", () => {
  assert.equal(clampScale(0.5), 1);
  assert.equal(clampScale(20), 8);
  assert.equal(rubber(5, 0, 4), 4 + 0.35);
  assert.equal(rubber(-2, 0, 4), -0.7);
  assert.equal(rubber(2, 0, 4), 2);
  assert.deepEqual(panBounds(2, 390, 456, 390, 456), { x: 195, y: 228 });
  assert.deepEqual(panBounds(1, 390, 456, 390, 456), { x: 0, y: 0 });
  assert.deepEqual(doubleTap({ scale: 1, x: 0, y: 0 }, 40, -20), { scale: 2.5, x: -60, y: 30 });
  assert.deepEqual(doubleTap({ scale: 3, x: 10, y: 10 }, 0, 0), { scale: 1, x: 0, y: 0 });
  const z = wheelZoom({ scale: 1, x: 0, y: 0 }, -300, 50, 0);
  assert.ok(z.scale > 1.5 && z.scale < 1.6);
  assert.deepEqual(wheelZoom({ scale: 1.1, x: 5, y: 5 }, 600, 0, 0), { scale: 1, x: 0, y: 0 });
});

test("zoom: cover fit fills the stage; mini-map rect tracks the viewport", () => {
  assert.deepEqual(coverSize(390, 456, 1.5), { w: 684, h: 456 });
  const r = viewportRect({ scale: 2, x: 0, y: 0 }, 400, 300, 400, 300);
  assert.deepEqual(r, { left: 0.25, top: 0.25, width: 0.5, height: 0.5 });
  assert.deepEqual(viewportRect({ scale: 1, x: 0, y: 0 }, 400, 300, 400, 300), { left: 0, top: 0, width: 1, height: 1 });
});

test("P3a: full.jpg only while scale > 1.5 and magnified past the preview, evaluated live (never latched)", () => {
  assert.equal(FULL_RES_MIN_SCALE, 1.5);
  assert.equal(shouldLoadFull(1, 1000, 100, 3), false, "never at 1x even if the preview is tiny");
  assert.equal(shouldLoadFull(1.5, 1000, 100, 3), false);
  assert.equal(shouldLoadFull(4, 390, 1200, 3), true);
  assert.equal(shouldLoadFull(2, 390, 1200, 3), false, "preview still sharp at 2x");
  // back to 1x -> false again (no latch)
  assert.equal(shouldLoadFull(1, 390, 1200, 3), false);
});

// ---- upload strip
test("UploadStrip model: uploading / paused / failed / watching / finished; root dock hides on its own party", () => {
  const job = { phase: "uploading" };
  const p = { percent: 93, label: "M31 lights", done: false, failed: 0, uploaded: 17, total: 20 };
  const up = uploadStripModel(job, p, { status: "watching" }, 390)!;
  assert.equal(up.state, "uploading");
  assert.equal(up.lead, "Uploading 17/20 · ");
  assert.equal(up.percent, "93%");
  assert.equal(up.watching, true);
  assert.equal(uploadStripModel(job, p, { status: "watching" }, 375)!.watching, false, "no watching suffix on the SE");
  assert.equal(uploadStripModel({ phase: "paused" }, p, null, 390)!.retry, true);
  assert.equal(uploadStripModel({ phase: "done" }, { ...p, failed: 2 }, null, 390)!.state, "failed");
  const w = uploadStripModel({ phase: "done" }, { ...p, done: true }, { status: "watching", found: 3 }, 390, () => "9:41 PM")!;
  assert.equal(w.state, "watching");
  assert.equal(w.height, 40);
  assert.equal(w.sub, "last check 9:41 PM · 3 found");
  assert.equal(uploadStripModel(null, p, null, 390), null);
  assert.equal(rootStripHidden("/party/45", "45"), true);
  assert.equal(rootStripHidden("/party/44", "45"), false);
  assert.equal(rootStripHidden("/asiair/transfer", "45"), true);
  assert.equal(rootStripHidden("/library", "45"), false);
});

test("card art key by target", () => {
  assert.equal(cardArtKey("M31"), "m31");
  assert.equal(cardArtKey("Andromeda Galaxy"), "m31");
  assert.equal(cardArtKey(null, "Orion Nebula night"), "m42");
  assert.equal(cardArtKey("NGC 7000"), "ngc7000");
  assert.equal(cardArtKey("IC 342"), "m45");
  assert.equal(cardArtKey(), "m45");
});

// ---- unified web
test("same-origin web: only when the backend marks the page; the Mac launcher (no marker) keeps its server", () => {
  const loc = { origin: "https://party.example.com" };
  assert.equal(sameOriginServer({ window: { location: loc, __STARPARTY_SAME_ORIGIN__: true } }), "https://party.example.com");
  const meta = { querySelector: (q: string) => (q.includes("starparty-api") ? { getAttribute: () => "same-origin" } : null) };
  assert.equal(sameOriginServer({ window: { location: loc, document: meta } }), "https://party.example.com");
  assert.equal(sameOriginServer({ window: { location: { origin: "http://127.0.0.1:8780" }, document: { querySelector: () => null } } }), null);
  assert.equal(sameOriginServer({}), null, "native: no window");
  assert.equal(sameOriginServer({ window: { location: { origin: "null" }, __STARPARTY_SAME_ORIGIN__: true } }), null);
});

// ---- socket
class FakeWS {
  static all: FakeWS[] = [];
  readyState = 0; url: string; sent: string[] = [];
  onopen?: () => void; onmessage?: (e: any) => void; onerror?: () => void; onclose?: (e: any) => void;
  constructor(url: string) { this.url = url; FakeWS.all.push(this); }
  send(s: string) { this.sent.push(s); }
  close() { this.readyState = 3; this.onclose?.({ code: 1000 }); }
  open() { this.readyState = 1; this.onopen?.(); }
  drop(code: number) { this.readyState = 3; this.onclose?.({ code }); }
}
const tick = () => new Promise((r) => setImmediate(r));

test("socket: every (re)open fires onOpen (screens re-fetch); reconnectNow skips the backoff", async () => {
  FakeWS.all = [];
  const timers: (() => void)[] = [];
  const cleared: any[] = [];
  const deps = { url: async () => "https://srv.example", token: async () => "tok", WebSocketImpl: FakeWS as any,
    setTimer: (fn: () => void) => { timers.push(fn); return timers.length as any; }, clearTimer: (t: any) => cleared.push(t) };
  let opens = 0; const closes: any[] = [];
  const off = subscribeParty("71", { onMessage: () => {}, onOpen: () => opens++, onClose: (c) => closes.push(c) }, deps);
  await tick();
  FakeWS.all[0].open();
  assert.equal(opens, 1);
  assert.equal(isRoomOpen("71"), true);
  assert.equal(reconnectNow("71"), false, "no-op while open");
  FakeWS.all[0].drop(1006);
  assert.deepEqual(closes, [1006]);
  assert.equal(timers.length, 1, "backoff scheduled");
  assert.equal(reconnectNow("71"), true, "foreground: reconnect at once");
  assert.equal(cleared.length, 1, "pending backoff cleared");
  await tick();
  assert.equal(FakeWS.all.length, 2);
  FakeWS.all[1].open();
  assert.equal(opens, 2, "re-open fires onOpen again -> authoritative re-fetch");
  off();
});

test("socket: 4403 marks the room dead; the next subscribe after re-joining gets a fresh socket", async () => {
  FakeWS.all = [];
  const timers: (() => void)[] = [];
  const deps = { url: async () => "https://srv.example", token: async () => "tok", WebSocketImpl: FakeWS as any,
    setTimer: (fn: () => void) => { timers.push(fn); return 0 as any; } };
  const off1 = subscribeParty("72", { onMessage: () => {} }, deps);
  await tick();
  FakeWS.all[0].open();
  FakeWS.all[0].drop(4403); // left the party
  assert.equal(timers.length, 0, "no reconnect loop when not a member");
  assert.equal(reconnectNow("72"), false);
  const got: any[] = [];
  const off2 = subscribeParty("72", { onMessage: (d) => got.push(d) }, deps); // re-joined
  await tick();
  assert.equal(FakeWS.all.length, 2);
  FakeWS.all[1].open();
  FakeWS.all[1].onmessage!({ data: JSON.stringify({ type: "chat", message: { id: 1 } }) });
  assert.equal(got.length, 1);
  off1(); // the old unsubscribe must not close the new room
  assert.equal(FakeWS.all[1].readyState, 1);
  off2();
  assert.equal(FakeWS.all[1].readyState, 3);
});
