import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  assertPhoneMayHost,
  defaultHostMode,
  HOST_MODE_MOBILE_2P,
  HOST_MODE_PC,
  partyActions,
  phoneCanHostParty,
  PHONE_CANNOT_HOST,
} from "../src/hosting";

test("a phone can host Mobile Host (2-Person) and cannot host a full PC party", () => {
  assert.equal(phoneCanHostParty(false, HOST_MODE_MOBILE_2P), true);
  assert.equal(phoneCanHostParty(false), true);
  assert.equal(phoneCanHostParty(false, HOST_MODE_PC), false);
  assert.deepEqual(partyActions(false), ["create", "join"]);
  assert.doesNotThrow(() => assertPhoneMayHost(false, HOST_MODE_MOBILE_2P));
  assert.throws(() => assertPhoneMayHost(false, HOST_MODE_PC), new RegExp(PHONE_CANNOT_HOST.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")));
});

test("the Windows desktop window can still host", () => {
  assert.equal(phoneCanHostParty(true), true);
  assert.deepEqual(partyActions(true), ["create", "join"]);
  assert.doesNotThrow(() => assertPhoneMayHost(true));
  assert.equal(defaultHostMode(true), HOST_MODE_PC);
  assert.equal(defaultHostMode(false), HOST_MODE_MOBILE_2P);
});

test("the phone party screen offers join and Mobile Host create", () => {
  const screen = readFileSync(new URL("../app/party/index.tsx", import.meta.url), "utf8");
  const parties = readFileSync(new URL("../src/parties.ts", import.meta.url), "utf8");
  assert.match(screen, /partyActions\(/);
  assert.match(screen, /actions\.includes\("create"\)/);
  assert.match(screen, /Mobile Host \(2-Person\)/);
  assert.match(parties, /assertPhoneMayHost/);
  const create = parties.slice(parties.indexOf("export async function createParty"));
  assert.match(create.slice(0, 500), /host_mode/);
});
