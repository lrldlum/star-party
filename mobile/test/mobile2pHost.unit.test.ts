import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  HOST_MODE_MOBILE_2P,
  HOST_MODE_PC,
  hostModeChoices,
  isMobile2pParty,
  MOBILE_2P_BATTERY_NOTE,
  MOBILE_2P_CAP_MESSAGE,
  MOBILE_2P_KEEP_AWAKE_NOTE,
  MOBILE_HOST_LABEL,
  mobileHostGuidance,
  PC_HOST_NOTE,
} from "../src/hosting";

test("UI mode selection offers Mobile Host (2-Person) on a phone", () => {
  const phone = hostModeChoices(false);
  assert.equal(phone.length, 1);
  assert.equal(phone[0].mode, HOST_MODE_MOBILE_2P);
  assert.equal(phone[0].title, MOBILE_HOST_LABEL);
  assert.match(phone[0].detail, /preview-resolution/);
  assert.match(PC_HOST_NOTE, /PC or GPU/);
  const desktop = hostModeChoices(true);
  assert.deepEqual(desktop.map((choice) => choice.mode), [HOST_MODE_PC, HOST_MODE_MOBILE_2P]);
});

test("mobile host guidance covers battery, thermals, keep-awake, and the PC note", () => {
  const lines = mobileHostGuidance().join(" ");
  assert.match(lines, /battery/i);
  assert.match(lines, /hot/i);
  assert.match(MOBILE_2P_KEEP_AWAKE_NOTE, /awake/);
  assert.match(MOBILE_2P_BATTERY_NOTE, /plugged in/);
  assert.match(PC_HOST_NOTE, /full-resolution raw stacking/);
  assert.match(MOBILE_2P_CAP_MESSAGE, /2 people/);
  assert.match(MOBILE_2P_CAP_MESSAGE, /third person cannot join/);
});

test("create and live screens show mode selection, keep-awake, and the 2-person guide", () => {
  const create = readFileSync(new URL("../app/party/create.tsx", import.meta.url), "utf8");
  const list = readFileSync(new URL("../app/party/index.tsx", import.meta.url), "utf8");
  const live = readFileSync(new URL("../app/party/[id].tsx", import.meta.url), "utf8");
  const join = readFileSync(new URL("../app/party/join.tsx", import.meta.url), "utf8");
  assert.match(create, /host-mode-selection/);
  assert.match(create, /hostModeChoices/);
  assert.match(create, /MobileHostGuide/);
  assert.match(list, /MobileHostGuide/);
  assert.match(list, /HOST_MODE_MOBILE_2P/);
  assert.match(live, /star-party-mobile-host/);
  assert.match(live, /activateKeepAwakeAsync/);
  assert.match(live, /MobileHostGuide/);
  assert.match(join, /MOBILE_2P_CAP_MESSAGE/);
  assert.equal(isMobile2pParty({ host_mode: "mobile_2p" }), true);
  assert.equal(isMobile2pParty({ host_mode: "pc", max_members: null }), false);
});
