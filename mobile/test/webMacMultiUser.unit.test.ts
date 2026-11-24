import assert from "node:assert/strict";
import test from "node:test";
import { resolveProfileFromUrl, sanitizeProfile, webStorageKey } from "../src/storage/webProfile";
import { resolveSmbBridgeUrl } from "../src/asiair/rn/transport.web";

test("webProfile isolates localStorage keys per ?profile= tag and keeps default unprefixed", () => {
  assert.equal(resolveProfileFromUrl("?profile=user1"), "user1");
  assert.equal(resolveProfileFromUrl("?profile=user-2_test!@#"), "user-2_test");
  assert.equal(resolveProfileFromUrl("", "user2"), "user2");
  assert.equal(webStorageKey("st_token", null), "st_token");
  assert.equal(webStorageKey("st_token", "user1"), "sp_user1_st_token");
  assert.equal(webStorageKey("st_token", "user2"), "sp_user2_st_token");
  assert.notEqual(webStorageKey("st_token", "user1"), webStorageKey("st_token", "user2"));
  assert.equal(sanitizeProfile("   "), null);
});

test("resolveSmbBridgeUrl supports same-origin Mac Launcher bridge and explicit QA ws URLs", () => {
  assert.equal(
    resolveSmbBridgeUrl("same-origin", { protocol: "http:", host: "127.0.0.1:8780" }),
    "ws://127.0.0.1:8780/smb-bridge",
  );
  assert.equal(
    resolveSmbBridgeUrl("same-origin", { protocol: "https:", host: "example.local:8443" }),
    "wss://example.local:8443/smb-bridge",
  );
  assert.equal(resolveSmbBridgeUrl("ws://127.0.0.1:18790/"), "ws://127.0.0.1:18790");
  assert.equal(resolveSmbBridgeUrl(""), null);
});
