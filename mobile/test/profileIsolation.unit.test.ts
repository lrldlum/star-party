// QA B3 (ff06f8f): a signed-out `?profile=carol` tab was served as bob through the browser's shared st_session cookie,
// and the socket fell back to that cookie on a bad token. The web app is Bearer-only: every web fetch omits cookies
// and the room socket never opens without this profile's own token.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { subscribeParty } from "../src/partySocket";

const SRC = path.join(__dirname, "..", "src");
const read = (p: string) => fs.readFileSync(path.join(SRC, p), "utf8");

test("B3: profile tabs omit cookies; a host guest session may include them", () => {
  const api = read("api.ts");
  assert.match(api, /credentials: "omit"/);
  assert.match(api, /credentials: "include"/);
  assert.match(api, /webProfileName\(\)/);
  const calls = api.match(/await fetch\([^;]*\)/gs) ?? [];
  assert.ok(calls.length >= 3, "api(), the fallback hop and the upload PUT");
  for (const c of calls) assert.match(c, /fetchCredentials|FETCH_CREDENTIALS/, `fetch without a credentials policy: ${c.slice(0, 80)}`);
  assert.match(read("asiair/rn/controller.ts"), /\{ \.\.\.FETCH_CREDENTIALS, method, headers, body, signal: ctrl\.signal \}/);
  assert.match(read("asiair/rn/network.web.ts"), /fetch\("\/api\/mac-discover", \{ credentials: "omit"/);
  // no other raw fetch in src/ (a new one must opt in to credentials:"omit" too)
  const offenders: string[] = [];
  const walk = (d: string) => {
    for (const e of fs.readdirSync(d, { withFileTypes: true })) {
      const p = path.join(d, e.name);
      if (e.isDirectory()) walk(p);
      else if (/\.tsx?$/.test(e.name)) {
        for (const m of fs.readFileSync(p, "utf8").matchAll(/(?<![\w.])fetch\(([^)]{0,200})/g)) {
          if (!/credentials|fetchCredentials|FETCH_CREDENTIALS/.test(fs.readFileSync(p, "utf8").slice(m.index!, m.index! + 400))) offenders.push(`${path.relative(SRC, p)}: ${m[0]}`);
        }
      }
    }
  };
  walk(SRC);
  assert.deepEqual(offenders, []);
});

class FakeWS {
  static all: FakeWS[] = [];
  readyState = 0; url: string; sent: string[] = [];
  onopen?: () => void; onmessage?: (e: any) => void; onerror?: () => void; onclose?: (e: any) => void;
  constructor(url: string) { this.url = url; FakeWS.all.push(this); }
  send(s: string) { this.sent.push(s); }
  close() { this.readyState = 3; this.onclose?.({ code: 1000 }); }
  open() { this.readyState = 1; this.onopen?.(); }
}

test("B3: no token for this ?profile= -> no socket at all (it could only bind to another tab's cookie)", async () => {
  FakeWS.all = [];
  const closes: any[] = [];
  const deps = { url: async () => "https://srv.example", token: async () => null, WebSocketImpl: FakeWS as any,
    setTimer: () => { throw new Error("must not retry without a token"); } };
  const off = subscribeParty("901", { onMessage: () => {}, onClose: (c) => closes.push(c) }, deps as any);
  await new Promise((r) => setImmediate(r));
  assert.equal(FakeWS.all.length, 0);
  assert.deepEqual(closes, [4401]);
  off();
  // after sign-in a new subscribe gets a socket and authenticates with its own token first
  const off2 = subscribeParty("901", { onMessage: () => {} }, { ...deps, token: async () => "carol-token" } as any);
  await new Promise((r) => setImmediate(r));
  assert.equal(FakeWS.all.length, 1);
  FakeWS.all[0].open();
  assert.deepEqual(FakeWS.all[0].sent, [JSON.stringify({ type: "auth", token: "carol-token" })]);
  off2();
});

test("B3: a 4401 close (token rejected) stops reconnecting until a new subscribe", async () => {
  FakeWS.all = [];
  const timers: any[] = [];
  const deps = { url: async () => "https://srv.example", token: async () => "revoked", WebSocketImpl: FakeWS as any,
    setTimer: (fn: () => void) => { timers.push(fn); return 0 as any; } };
  const off = subscribeParty("902", { onMessage: () => {} }, deps as any);
  await new Promise((r) => setImmediate(r));
  FakeWS.all[0].open();
  FakeWS.all[0].onclose!({ code: 4401 });
  assert.equal(timers.length, 0);
  off();
});
