// QA ec77050 P1-2: an installed build whose baked tunnel URL is dead follows the stable config to the live server,
// with no typing. Same call as app/_layout.tsx on launch (checkCurrent, minGapMs 0, sustainMs 0).
import { test } from "node:test";
import assert from "node:assert/strict";
import { _resetRecover, launchServerCheck, onServerStatus, recoverServer, serverStatus } from "../src/serverConfig";

const DEAD = "https://trains-represents-steering-occasionally.trycloudflare.com"; // the QA build's baked URL (DNS gone)
const LIVE = "https://deluxe-interval-convertible-stopped.trycloudflare.com";
const CFG = "https://raw.githubusercontent.com/lrldlum/starparty-config/main/server.json";

function net(apiInConfig: string) {
  const calls: string[] = [];
  const f = async (url: string) => {
    calls.push(url);
    if (url.startsWith(DEAD)) throw new TypeError("Network request failed"); // DNS failure
    if (url.startsWith(CFG)) return { ok: true, status: 200, text: async () => JSON.stringify({ api: apiInConfig }) };
    if (url === `${apiInConfig}/api/health`) return { ok: true, status: 200, text: async () => JSON.stringify({ ok: true, service: "stacktogether" }) };
    throw new TypeError("Network request failed");
  };
  return { f, calls };
}

test("launch: dead baked URL -> the config's live server is saved, no user input", async () => {
  _resetRecover();
  const saved: string[] = [];
  const { f, calls } = net(LIVE);
  const next = await recoverServer(DEAD, async (u) => { saved.push(u); }, { f: f as any, configUrl: CFG, checkCurrent: true, minGapMs: 0, sustainMs: 0 });
  assert.equal(next, LIVE);
  assert.deepEqual(saved, [LIVE]);
  assert.deepEqual(calls.map((c) => c.split("?")[0]), [`${DEAD}/api/health`, CFG, `${LIVE}/api/health`]); // checked the old one, read config, verified the new
});

test("launch: the config names a server that is not ours -> stay (never follow an unverified URL)", async () => {
  _resetRecover();
  const { f } = net("https://evil.example");
  const evil = async (u: string) => (u === "https://evil.example/api/health" ? { ok: true, status: 200, text: async () => "{\"ok\":true}" } : f(u));
  assert.equal(await recoverServer(DEAD, async () => assert.fail("must not switch"), { f: evil as any, configUrl: CFG, checkCurrent: true, minGapMs: 0, sustainMs: 0 }), null);
});

test("running app: Cloudflare 530 (tunnel gone) switches at once; a refused connection waits out a restart", async () => {
  _resetRecover();
  const { f } = net(LIVE);
  const saved: string[] = [];
  assert.equal(await recoverServer(DEAD, async (u) => { saved.push(u); }, { f: f as any, configUrl: CFG, reason: "dead_tunnel" }), LIVE);
  _resetRecover();
  assert.equal(await recoverServer(DEAD, async (u) => { saved.push(u); }, { f: f as any, configUrl: CFG }), null);
  assert.deepEqual(saved, [LIVE]);
});

test("launch (QA e8cd59c P3 + 263bb4b add-on): HTTP blip keeps the server, sustained HTTP outage follows after 45 s; 530 or NO HTTP answer (TLS EOF) follows the config at once", async () => {
  const OURS = "https://ours.trycloudflare.com";
  let clock = 0;
  const sleep = async (ms: number) => { clock += ms; };
  const health = (ok: boolean, status = 200) => ({ ok, status, text: async () => JSON.stringify({ ok: true, service: "stacktogether" }) });
  const mk = (answers: (number | "tls")[], cfgApi = LIVE) => {
    const calls: string[] = [];
    const f = async (url: string) => {
      calls.push(url);
      if (url.startsWith(CFG)) return { ok: true, status: 200, text: async () => JSON.stringify({ api: cfgApi }) };
      if (url === `${LIVE}/api/health`) return health(true);
      const a = answers.length > 1 ? answers.shift()! : answers[0];
      if (a === "tls") throw new TypeError("SSL routines::unexpected eof while reading"); // dead quick tunnel today
      return a === 200 ? health(true) : { ok: false, status: a, text: async () => "" };
    };
    return { f, calls };
  };
  const saved: string[] = [];
  // one 502 (api restart behind the tunnel), then back: stays, no config read
  _resetRecover(); clock = 0;
  let n = mk([502, 200]);
  assert.equal(await launchServerCheck(OURS, async () => assert.fail("must not move on a blip"), { f: n.f as any, configUrl: CFG, now: () => clock, sleep }), null);
  assert.ok(!n.calls.some((c) => c.startsWith(CFG)));
  // 502 for good: moves only after the sustained 45 s
  _resetRecover(); clock = 0;
  n = mk([502]);
  assert.equal(await launchServerCheck(OURS, async (u) => { saved.push(u); }, { f: n.f as any, configUrl: CFG, now: () => clock, sleep }), LIVE);
  assert.ok(clock >= 45000, `moved after ${clock} ms`);
  // 530 (tunnel gone): at once
  _resetRecover(); clock = 0;
  n = mk([530]);
  assert.equal(await launchServerCheck(OURS, async (u) => { saved.push(u); }, { f: n.f as any, configUrl: CFG, now: () => clock, sleep }), LIVE);
  assert.equal(clock, 0);
  // TLS EOF (no HTTP response, the a228a4f5 case): at once, with "Reconnecting…" shown meanwhile
  _resetRecover(); clock = 0;
  n = mk(["tls"]);
  const seen: boolean[] = [];
  const off = onServerStatus(() => seen.push(serverStatus().reconnecting));
  assert.equal(await launchServerCheck(OURS, async (u) => { saved.push(u); }, { f: n.f as any, configUrl: CFG, now: () => clock, sleep }), LIVE);
  off();
  assert.equal(clock, 0, "no 45 s wait for a TLS failure");
  assert.deepEqual(seen, [true, false], "Reconnecting… shown while waiting, cleared once switched");
  // TLS EOF but the config names this same server: keep probing it (Reconnecting… stays), move only if it changes
  _resetRecover(); clock = 0;
  n = mk(["tls", "tls", 200], OURS);
  assert.equal(await launchServerCheck(OURS, async () => assert.fail("same server"), { f: n.f as any, configUrl: CFG, now: () => clock, sleep }), null);
  assert.equal(serverStatus().reconnecting, false);
  // a local http dev server is never left, whatever the failure
  _resetRecover(); clock = 0;
  n = mk(["tls"]);
  assert.equal(await launchServerCheck("http://127.0.0.1:8751", async () => assert.fail("never leave a dev server"), { f: n.f as any, configUrl: CFG, now: () => clock, sleep }), null);
});

test("running app (263bb4b add-on): no HTTP answer follows the config at once; an http dev server never moves", async () => {
  _resetRecover();
  const { f } = net(LIVE);
  assert.equal(await recoverServer(DEAD, async () => {}, { f: f as any, configUrl: CFG, reason: "no_response" }), LIVE);
  _resetRecover();
  assert.equal(await recoverServer("http://127.0.0.1:8751", async () => assert.fail("dev"), { f: f as any, configUrl: CFG, reason: "no_response" }), null);
});
