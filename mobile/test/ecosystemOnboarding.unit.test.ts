import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { ECOSYSTEMS, adapterFor, getEcosystem, labelsFor, wizardConnectTitle } from "../src/ecosystems";
import { afterAuthPath, needsOnboarding } from "../src/onboarding";
import { STEP_TITLES, stepTitles } from "../src/asiair/wizard";

const HERE = path.dirname(new URL(import.meta.url).pathname);

test("registry covers SMB devices and folder-watcher apps", () => {
  const ids = ECOSYSTEMS.map((item) => item.id);
  for (const id of ["asiair", "seestar", "stellavita", "stellarmate", "nina", "apt", "eagle", "kstars", "indigo", "sharpcap"]) {
    assert.ok(ids.includes(id), id);
  }
  assert.equal(adapterFor("asiair"), "smb");
  assert.equal(adapterFor("seestar"), "smb");
  assert.equal(adapterFor("stellavita"), "smb");
  assert.equal(adapterFor("nina"), "folder");
  assert.equal(adapterFor("sharpcap"), "folder");
  assert.equal(adapterFor("nina", "smb"), "smb");
  assert.equal(getEcosystem("Seestar")?.models.includes("Seestar S50"), true);
});

test("dynamic button labels follow the selected ecosystem", () => {
  assert.equal(labelsFor(null).connect, "Connect to ASIAIR");
  assert.equal(labelsFor("asiair").connect_short, "Connect ASIAIR");
  assert.equal(labelsFor("seestar").connect_short, "Connect Seestar");
  assert.equal(labelsFor("stellavita").connect_short, "Connect StellaVita");
  assert.equal(labelsFor("nina").connect_short, "Watch N.I.N.A. Folder");
  assert.equal(labelsFor("apt").find, "Watch APT Folder");
  assert.equal(wizardConnectTitle("eagle"), "Connect EAGLE");
  assert.equal(STEP_TITLES.connect, "Connect ASIAIR");
  assert.equal(stepTitles("seestar").connect, "Connect Seestar");
  assert.equal(stepTitles("nina").connect, "Watch N.I.N.A. Folder");
  assert.equal(stepTitles(null).connect, "Connect ASIAIR");
});

test("onboarding gating sends incomplete accounts to setup", () => {
  assert.equal(needsOnboarding({ onboarding: { required: true } }), true);
  assert.equal(needsOnboarding({ user: { onboarding_required: true } }), true);
  assert.equal(needsOnboarding({ user: { ecosystem_id: null } }), true);
  assert.equal(needsOnboarding({ onboarding: { required: false }, user: { ecosystem_id: "asiair", onboarding_required: false } }), false);
  assert.equal(afterAuthPath({ onboarding: { required: true } }, "/(tabs)/tonight"), "/onboarding");
  assert.equal(afterAuthPath({ onboarding: { required: false } }, "/(tabs)/tonight"), "/(tabs)/tonight");
});

test("login, signup, capture, and equipment screens use the onboarding gate and dynamic labels", () => {
  const login = fs.readFileSync(path.join(HERE, "../app/login.tsx"), "utf8");
  const signup = fs.readFileSync(path.join(HERE, "../app/signup.tsx"), "utf8");
  const capture = fs.readFileSync(path.join(HERE, "../app/(tabs)/capture.tsx"), "utf8");
  const tonight = fs.readFileSync(path.join(HERE, "../app/(tabs)/tonight.tsx"), "utf8");
  const onboarding = fs.readFileSync(path.join(HERE, "../app/onboarding.tsx"), "utf8");
  const phone = fs.readFileSync(path.join(HERE, "../src/PhoneEquipment.tsx"), "utf8");
  const windows = fs.readFileSync(path.join(HERE, "../src/asiair/WindowsEquipment.tsx"), "utf8");
  assert.match(login, /afterAuthPath/);
  assert.match(signup, /afterAuthPath/);
  assert.match(tonight, /needsOnboarding/);
  assert.match(onboarding, /ecosystem-/);
  assert.match(onboarding, /Save and continue/);
  assert.match(capture, /gear\.connect/);
  assert.doesNotMatch(capture, /Connect to ASIAIR/);
  assert.match(phone, /gear\.find/);
  assert.match(windows, /gear\.find/);
});
