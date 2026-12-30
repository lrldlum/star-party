import { test } from "node:test";
import assert from "node:assert/strict";
import { subscribeParty } from "../src/partySocket";

class FakeWS {
  static all: FakeWS[] = [];
  readyState = 0; url: string; sent: string[] = [];
  onopen?: () => void; onmessage?: (e: any) => void; onerror?: () => void; onclose?: (e: any) => void;
  constructor(url: string) { this.url = url; FakeWS.all.push(this); }
  send(s: string) { this.sent.push(s); }
  close() { this.readyState = 3; this.onclose?.({ code: 1000 }); }
  open() { this.readyState = 1; this.onopen?.(); }
}

test("one socket per party however many subscribers; reconnects; closes with the last subscriber", async () => {
  FakeWS.all = [];
  const timers: (() => void)[] = [];
  const deps = { url: async () => "https://srv.example", token: async () => "tok", WebSocketImpl: FakeWS as any,
    setTimer: (fn: () => void) => { timers.push(fn); return 0 as any; } };
  const got: any[] = [];
  const a = subscribeParty("7", { onMessage: (d) => got.push(["a", d]) }, deps);
  const b = subscribeParty("7", { onMessage: (d) => got.push(["b", d]) }, deps);
  await new Promise((r) => setImmediate(r));
  assert.equal(FakeWS.all.length, 1);
  assert.equal(FakeWS.all[0].url, "wss://srv.example/ws/parties/7");
  FakeWS.all[0].open();
  assert.deepEqual(FakeWS.all[0].sent, [JSON.stringify({ type: "auth", token: "tok" })]);
  FakeWS.all[0].onmessage!({ data: JSON.stringify({ type: "stack", version: 3 }) });
  assert.equal(got.length, 2);
  FakeWS.all[0].onclose!({ code: 1006 }); // tunnel drop
  assert.equal(timers.length, 1);
  timers[0]();
  await new Promise((r) => setImmediate(r));
  assert.equal(FakeWS.all.length, 2);
  a();
  assert.equal(FakeWS.all[1].readyState, 0); // b still listening
  b();
  assert.equal(FakeWS.all[1].readyState, 3);
  subscribeParty("8", { onMessage: () => {} }, deps)();
});

test("a same-origin cookie session opens a socket and does not send an auth frame", async () => {
  FakeWS.all = [];
  const deps = {
    url: async () => "https://srv.example",
    token: async () => null,
    cookieSession: true,
    WebSocketImpl: FakeWS as any,
  };
  const off = subscribeParty("9", { onMessage: () => {}, onOpen: () => {} }, deps);
  await new Promise((r) => setImmediate(r));
  assert.equal(FakeWS.all.length, 1);
  FakeWS.all[0].open();
  assert.deepEqual(FakeWS.all[0].sent, []);
  off();
});
