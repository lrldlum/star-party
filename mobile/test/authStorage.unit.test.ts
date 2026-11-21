// Unit tests: the session survives a keychain (SecureStore) that throws, returns null, or loses writes.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRobustStore, type KV } from "../src/storage/robustStore";

function memKV(): KV & { map: Map<string, string> } {
  const map = new Map<string, string>();
  return {
    map,
    async get(k) { return map.get(k) ?? null; },
    async set(k, v) { map.set(k, v); },
    async del(k) { map.delete(k); },
  };
}
const throwing: KV = {
  async get() { throw new Error("keychain unavailable"); },
  async set() { throw new Error("errSecInteractionNotAllowed"); },
  async del() { throw new Error("keychain unavailable"); },
};
// set resolves but nothing is ever readable: the failure mode seen on the phone (login 200, then no token).
const blackHole: KV = { async get() { return null; }, async set() {}, async del() {} };

test("login keeps the token when SecureStore throws on every call", async () => {
  const file = memKV();
  const s = createRobustStore(throwing, file);
  await s.write("st_token", "jwt-abc");
  assert.equal(await s.read("st_token"), "jwt-abc");
  assert.equal(s.lastWrite("st_token"), "file");
  // A cold start (new store, same file) still finds it.
  assert.equal(await createRobustStore(throwing, file).read("st_token"), "jwt-abc");
});

test("login keeps the token when SecureStore writes succeed but reads return null", async () => {
  const file = memKV();
  const s = createRobustStore(blackHole, file);
  await s.write("st_token", "jwt-abc");
  assert.equal(await s.read("st_token"), "jwt-abc");
  assert.equal(s.lastWrite("st_token"), "file");
  assert.equal(await createRobustStore(blackHole, file).read("st_token"), "jwt-abc");
});

test("with no working storage at all, the session still lives in memory and write never throws", async () => {
  const s = createRobustStore(throwing, throwing);
  await s.write("st_token", "jwt-abc");
  assert.equal(await s.read("st_token"), "jwt-abc");
  assert.equal(s.lastWrite("st_token"), "memory");
});

test("a write that fails once is retried after deleting the stale item", async () => {
  const secure = memKV();
  let failures = 1;
  const flaky: KV = { ...secure, async set(k, v) { if (failures-- > 0) throw new Error("duplicate item"); return secure.set(k, v); } };
  const file = memKV();
  const s = createRobustStore(flaky, file);
  await s.write("st_token", "jwt-abc");
  assert.equal(s.lastWrite("st_token"), "secure");
  assert.equal(secure.map.get("st_token"), "jwt-abc");
  assert.equal(file.map.size, 0);
});

test("setToken(null) clears memory, SecureStore and the file", async () => {
  const secure = memKV();
  const file = memKV();
  file.map.set("st_token", "old");
  secure.map.set("st_token", "old");
  const s = createRobustStore(secure, file);
  await s.write("st_token", null);
  assert.equal(await s.read("st_token"), null);
  assert.equal(secure.map.size + file.map.size, 0);
  assert.equal(await createRobustStore(secure, file).read("st_token"), null);
});

test("a healthy keychain is used directly and a stale file copy is removed", async () => {
  const secure = memKV();
  const file = memKV();
  file.map.set("st_token", "stale");
  const s = createRobustStore(secure, file);
  await s.write("st_token", "fresh");
  assert.equal(secure.map.get("st_token"), "fresh");
  assert.equal(file.map.has("st_token"), false);
  assert.equal(await createRobustStore(secure, file).read("st_token"), "fresh");
});
