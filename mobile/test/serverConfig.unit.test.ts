import { test } from "node:test";
import assert from "node:assert/strict";
import { _resetRecover, fetchConfiguredServer, isOurServer, recoverServer, validateConfig } from "../src/serverConfig";

const resp = (status: number, body: unknown) => ({ ok: status < 300, status, text: async () => typeof body === "string" ? body : JSON.stringify(body) });

function fakeNet(map: Record<string, ReturnType<typeof resp> | "down">) {
  const calls: string[] = [];
  const f = async (url: string) => {
    calls.push(url);
    const key = Object.keys(map).find((k) => url.startsWith(k));
    const v = key ? map[key] : "down";
    if (v === "down") throw new TypeError("Network request failed");
    return v;
  };
  return { f, calls };
}

test("config: https only, no credentials, sane", () => {
  assert.equal(validateConfig({ api: "https://new-url.trycloudflare.com/" }), "https://new-url.trycloudflare.com");
  assert.equal(validateConfig({ api: "http://new-url.trycloudflare.com" }), null);
  assert.equal(validateConfig({ api: "https://user:pw@x.example" }), null);
  assert.equal(validateConfig({ api: "javascript:alert(1)" }), null);
  assert.equal(validateConfig({ nope: 1 }), null);
  assert.equal(validateConfig("https://x.example"), null);
});

test("health must answer our signature", async () => {
  const { f } = fakeNet({ "https://ours.example/api/health": resp(200, { ok: true, service: "stacktogether" }),
    "https://other.example/api/health": resp(200, { ok: true }) });
  assert.equal(await isOurServer("https://ours.example", f as any), true);
  assert.equal(await isOurServer("https://other.example", f as any), false);
  assert.equal(await isOurServer("https://down.example", f as any), false);
});

test("a dead server switches to the configured one only after its health check", async () => {
  _resetRecover();
  const saved: string[] = [];
  const cfg = "https://raw.example/server.json";
  const { f } = fakeNet({ [cfg]: resp(200, { api: "https://new.trycloudflare.com" }),
    "https://new.trycloudflare.com/api/health": resp(200, { ok: true, service: "stacktogether" }) });
  const next = await recoverServer("https://old.trycloudflare.com", async (u) => { saved.push(u); }, { f: f as any, configUrl: cfg, checkCurrent: true });
  assert.equal(next, "https://new.trycloudflare.com");
  assert.deepEqual(saved, ["https://new.trycloudflare.com"]);

  _resetRecover();
  const bad = fakeNet({ [cfg]: resp(200, { api: "https://evil.example" }), "https://evil.example/api/health": resp(200, { ok: true, service: "other" }) });
  assert.equal(await recoverServer("https://old.trycloudflare.com", async (u) => { saved.push(u); }, { f: bad.f as any, configUrl: cfg }), null);
  assert.equal(saved.length, 1);

  _resetRecover(); // a healthy current server is kept
  const ok = fakeNet({ "https://cur.example/api/health": resp(200, { ok: true, service: "stacktogether" }) });
  assert.equal(await recoverServer("https://cur.example", async () => assert.fail(), { f: ok.f as any, configUrl: cfg, checkCurrent: true }), null);

  _resetRecover(); // no config URL in this build: nothing happens
  assert.equal(await fetchConfiguredServer("", ok.f as any), null);
});

test("a missing (404) or invalid config is ignored quietly: the stored/baked server stays", async () => {
  const cfg = "https://raw.example/server.json";
  for (const body of [resp(404, "404: Not Found"), resp(200, "<html>not json"), resp(200, { api: "http://plain.example" }), resp(200, { nope: true })]) {
    _resetRecover();
    const events: string[] = [];
    const { f } = fakeNet({ [cfg]: body });
    const next = await recoverServer("https://old.trycloudflare.com", async () => assert.fail("must not switch"),
      { f: f as any, configUrl: cfg, onEvent: (s) => events.push(s) });
    assert.equal(next, null);
    assert.deepEqual(events, []); // nothing reported, nothing shown
  }
  _resetRecover();
  const down = fakeNet({}); // config host unreachable
  assert.equal(await recoverServer("https://old.trycloudflare.com", async () => assert.fail(), { f: down.f as any, configUrl: cfg }), null);
});
