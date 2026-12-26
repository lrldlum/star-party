import assert from "node:assert/strict";
import { test } from "node:test";
import { formatStartsAt, fromLocalInput, scheduleError, toLocalInput } from "../src/partySchedule";
import { pushSupported } from "../src/pushSupport";
import fs from "node:fs";
import path from "node:path";

const HERE = path.dirname(new URL(import.meta.url).pathname);

test("upcoming start times read as Starts Sat 8:00 PM", () => {
  const start = new Date("2026-12-26T20:00:00");
  const label = formatStartsAt(start.toISOString(), new Date("2026-12-25T12:00:00"), undefined);
  assert.match(label, /^Starts /);
  assert.match(label, /8:00/);
  assert.equal(formatStartsAt(start.toISOString(), new Date("2026-12-27T12:00:00")), "");
  assert.equal(formatStartsAt(null), "");
});

test("schedule helpers convert local inputs and reject an end before the start", () => {
  const iso = fromLocalInput("2026-12-26T20:00");
  assert.ok(iso);
  assert.equal(toLocalInput(iso).startsWith("2026-12-26T"), true);
  assert.equal(scheduleError("2026-12-26T20:00", "2026-12-26T19:00"), "End time must be after the start time.");
  assert.equal(scheduleError("", ""), "");
});

test("push registration no-ops on web and unsupported platforms", () => {
  assert.equal(pushSupported("web"), false);
  assert.equal(pushSupported("windows"), false);
  assert.equal(pushSupported("ios"), true);
  assert.equal(pushSupported("android"), true);
  const source = fs.readFileSync(path.join(HERE, "../src/pushNotifications.ts"), "utf8");
  assert.match(source, /reason: "unsupported"/);
  assert.match(source, /Platform.OS/);
});

test("create, settings, discover cards, and prefs expose schedule and RSVP", () => {
  const create = fs.readFileSync(path.join(HERE, "../app/party/create.tsx"), "utf8");
  const settings = fs.readFileSync(path.join(HERE, "../app/party/settings.tsx"), "utf8");
  const desktop = fs.readFileSync(path.join(HERE, "../src/StarboardPartyList.tsx"), "utf8");
  const join = fs.readFileSync(path.join(HERE, "../src/StarboardJoin.tsx"), "utf8");
  const phone = fs.readFileSync(path.join(HERE, "../src/PhonePartyCard.tsx"), "utf8");
  const profile = fs.readFileSync(path.join(HERE, "../app/profile/index.tsx"), "utf8");
  const appSettings = fs.readFileSync(path.join(HERE, "../src/Starboard.tsx"), "utf8");
  assert.match(create, /SessionScheduleFields/);
  assert.match(create, /session_starts_at/);
  assert.match(settings, /save-schedule/);
  assert.match(settings, /SessionScheduleFields/);
  assert.match(desktop, /formatStartsAt/);
  assert.match(desktop, /RSVP/);
  assert.match(join, /join-rsvp-/);
  assert.match(phone, /RSVP/);
  assert.match(profile, /NotificationPrefs/);
  assert.match(appSettings, /NotificationPrefs/);
});
