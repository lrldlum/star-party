// QA ec77050 P1-2: an installed build whose baked tunnel URL is dead follows the stable config to the live server,
// with no typing. Same call as app/_layout.tsx on launch (checkCurrent, minGapMs 0, sustainMs 0).
import { test } from "node:test";
import assert from "node:assert/strict";
import { _resetRecover, launchServerCheck, recoverServer } from "../src/serverConfig";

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

test("launch (QA e8cd59c P3): one blip keeps the server; a sustained outage follows the config; 530 at once", async () => {
  const OURS = "https://ours.trycloudflare.com";
  let clock = 0;
  const sleep = async (ms: number) => { clock += ms; };
  const health = (ok: boolean, status = 200) => ({ ok, status, text: async () => JSON.stringify({ ok: true, service: "stacktogether" }) });
  const mk = (answers: (number | "refused")[]) => {
    const calls: string[] = [];
    const f = async (url: string) => {
      calls.push(url);
      if (url.startsWith(CFG)) return { ok: true, status: 200, text: async () => JSON.stringify({ api: LIVE }) };
      if (url === `${LIVE}/api/health`) return health(true);
      const a = answers.length > 1 ? answers.shift()! : answers[0];
      if (a === "refused") throw new TypeError("Network request failed");
      return a === 200 ? health(true) : { ok: false, status: a, text: async () => "" };
    };
    return { f, calls };
  };
  // one refused probe, then back: stays
  _resetRecover(); clock = 0;
  let net1 = mk(["refused", 200]);
  assert.equal(await launchServerCheck(OURS, async () => assert.fail("must not move on a blip"), { f: net1.f as any, configUrl: CFG, now: () => clock, sleep }), null);
  // refused for good: moves only after the sustained 45 s
  _resetRecover(); clock = 0;
  const saved: string[] = [];
  net1 = mk(["refused"]);
  assert.equal(await launchServerCheck(OURS, async (u) => { saved.push(u); }, { f: net1.f as any, configUrl: CFG, now: () => clock, sleep }), LIVE);
  assert.ok(clock >= 45000, `moved after ${clock} ms`);
  // 530 (tunnel gone): at once
  _resetRecover(); clock = 0;
  net1 = mk([530]);
  assert.equal(await launchServerCheck(OURS, async (u) => { saved.push(u); }, { f: net1.f as any, configUrl: CFG, now: () => clock, sleep }), LIVE);
  assert.equal(clock, 0);
});
