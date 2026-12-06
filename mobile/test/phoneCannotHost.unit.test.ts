import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { assertPhoneMayHost, partyActions, phoneCanHostParty, PHONE_CANNOT_HOST } from "../src/hosting";

test("a phone cannot create or host a party", () => {
  assert.equal(phoneCanHostParty(false), false);
  assert.deepEqual(partyActions(false), ["join"]);
  assert.throws(() => assertPhoneMayHost(false), new RegExp(PHONE_CANNOT_HOST.replace(/[.]/g, "\\.")));
});

test("the Windows desktop window can still host", () => {
  assert.equal(phoneCanHostParty(true), true);
  assert.deepEqual(partyActions(true), ["create", "join"]);
  assert.doesNotThrow(() => assertPhoneMayHost(true));
});

test("the phone party screen offers join and gates create on the desktop shell", () => {
  const screen = readFileSync(new URL("../app/party/index.tsx", import.meta.url), "utf8");
  const parties = readFileSync(new URL("../src/parties.ts", import.meta.url), "utf8");
  assert.match(screen, /partyActions\(/);
  assert.match(screen, /actions\.includes\("create"\)/);
  assert.match(parties, /assertPhoneMayHost\(isDesktopHostShell\(\)\)/);
  const create = parties.slice(parties.indexOf("export async function createParty"));
  assert.match(create.slice(0, 400), /assertPhoneMayHost/);
});
