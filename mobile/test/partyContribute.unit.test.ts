import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  COLLECT_IMAGES_HOWTO,
  COLLECT_IMAGES_LABEL,
  START_IMAGING_SESSION_LABEL,
  contributeWarning,
  partyHasMemberSubs,
  rigIsConnected,
} from "../src/partyContribute";
import { classifyHostReadiness, CPU_ONLY_BODY, INCAPABLE_BODY } from "../src/hostReadiness";

const base = {
  signedIn: true,
  isMember: true,
  spectator: false,
  closed: false,
  profileSubCount: 0,
  partyHasMySubs: false,
  rigConnected: false,
};

test("no-subs and rig-not-connected warning covers both missing, one missing, and both satisfied", () => {
  const both = contributeWarning(base);
  assert.equal(both.show, true);
  assert.equal(both.missingSubs, true);
  assert.equal(both.missingRig, true);
  assert.match(both.title, /No subs loaded/);
  assert.match(both.body, /not connected to your rig/);

  const subsOnly = contributeWarning({ ...base, rigConnected: true });
  assert.equal(subsOnly.show, true);
  assert.equal(subsOnly.missingSubs, true);
  assert.equal(subsOnly.missingRig, false);
  assert.equal(subsOnly.title, "No subs loaded in this Star Party yet");

  const rigOnly = contributeWarning({ ...base, partyHasMySubs: true });
  assert.equal(rigOnly.show, true);
  assert.equal(rigOnly.missingSubs, false);
  assert.equal(rigOnly.missingRig, true);
  assert.equal(rigOnly.title, "Not connected to your rig");

  const ready = contributeWarning({ ...base, partyHasMySubs: true, rigConnected: true });
  assert.equal(ready.show, false);
  assert.equal(ready.missingSubs, false);
  assert.equal(ready.missingRig, false);

  const partySubsClearProfileGap = contributeWarning({ ...base, partyHasMySubs: true, rigConnected: true });
  assert.equal(partySubsClearProfileGap.show, false);
});

test("no-subs warning follows this party's subs, not the lifetime profile total (F-5)", () => {
  // A returning contributor with lifetime subs who has sent nothing to this party still gets the warning.
  const returning = contributeWarning({ ...base, profileSubCount: 40, partyHasMySubs: false, rigConnected: true });
  assert.equal(returning.show, true);
  assert.equal(returning.missingSubs, true);
  assert.equal(returning.title, "No subs loaded in this Star Party yet");
  assert.doesNotMatch(returning.title + returning.body, /under your profile/);
  // Lifetime total of zero does not matter once this party has the member's subs.
  assert.equal(contributeWarning({ ...base, profileSubCount: 0, partyHasMySubs: true, rigConnected: true }).show, false);
  // Profile stats still loading (null) no longer hides a missing-subs warning.
  assert.equal(contributeWarning({ ...base, profileSubCount: null, rigConnected: true }).missingSubs, true);
});

test("contribute warning stays hidden for guests, spectators, and ended parties", () => {
  assert.equal(contributeWarning({ ...base, signedIn: false }).show, false);
  assert.equal(contributeWarning({ ...base, isMember: false }).show, false);
  assert.equal(contributeWarning({ ...base, spectator: true }).show, false);
  assert.equal(contributeWarning({ ...base, closed: true }).show, false);
});

test("party subs and rig connection helpers", () => {
  assert.equal(partyHasMemberSubs({ last_sub_at: "2026-12-25T01:00:00Z" }), true);
  assert.equal(partyHasMemberSubs({ last_sub_at: null }, 3), true);
  assert.equal(partyHasMemberSubs({ last_sub_at: null }, 0), false);
  assert.equal(rigIsConnected("connected", false), true);
  assert.equal(rigIsConnected("idle", true), true);
  assert.equal(rigIsConnected("idle", false), false);
});

test("Collect images from rig label and how-to guidance replace Start imaging session", () => {
  assert.equal(COLLECT_IMAGES_LABEL, "Collect images from rig");
  assert.match(COLLECT_IMAGES_HOWTO, /Start imaging on your rig first/);
  assert.match(COLLECT_IMAGES_HOWTO, /collect images from your rig/);
  const room = readFileSync(new URL("../app/party/[id].tsx", import.meta.url), "utf8");
  const banner = readFileSync(new URL("../src/ContributeBanner.tsx", import.meta.url), "utf8");
  assert.match(room, /COLLECT_IMAGES_LABEL/);
  assert.match(room, /CollectImagesHowto/);
  assert.match(room, /contribute-warning|ContributeBanner/);
  assert.doesNotMatch(room, new RegExp(START_IMAGING_SESSION_LABEL));
  assert.doesNotMatch(room, /Upload from ASIAIR/);
  assert.match(banner, /COLLECT_IMAGES_HOWTO/);
  assert.match(banner, /collect-images-howto/);
});

test("dashboard banner keeps the Collect images from rig CTA on same-origin phone/web views (F-2)", () => {
  const room = readFileSync(new URL("../app/party/[id].tsx", import.meta.url), "utf8");
  assert.match(room, /showCollect=\{isMember && party\.my_role !== "spectator" && !closed\}/);
  assert.doesNotMatch(room, /showCollect=\{[^}]*!phoneGuest/);
  const dash = room.split('testID="live-dashboard-scroll"', 2)[1].split("<DashboardPanel", 1)[0];
  assert.match(dash, /<PrimaryButton title=\{COLLECT_IMAGES_LABEL\}/);
  assert.doesNotMatch(dash, /!phoneGuest/);
});

test("host readiness classifies GPU ready, CPU-only warning, and incapable host", () => {
  const gpu = classifyHostReadiness({ capable: true, backend: "cuda", gpu_name: "Test GPU", gpu: true });
  assert.equal(gpu.kind, "gpu_ready");
  assert.equal(gpu.show_warning, false);
  assert.equal(gpu.blocks_hosting, false);

  const cpu = classifyHostReadiness({ capable: true, backend: "cpu", gpu_name: null, gpu: false });
  assert.equal(cpu.kind, "cpu_only");
  assert.equal(cpu.show_warning, true);
  assert.equal(cpu.blocks_hosting, false);
  assert.equal(cpu.body, CPU_ONLY_BODY);

  const metal = classifyHostReadiness({ capable: true, backend: "metal", gpu_name: "Apple GPU", gpu: true });
  assert.equal(metal.kind, "gpu_ready");
  assert.equal(metal.show_warning, false);

  const incapable = classifyHostReadiness({ capable: false, backend: "cpu", reason: "Stacking engine is not available." });
  assert.equal(incapable.kind, "incapable");
  assert.equal(incapable.show_warning, true);
  assert.equal(incapable.blocks_hosting, false);
  assert.match(incapable.body, new RegExp(INCAPABLE_BODY.slice(0, 40)));

  const disk = classifyHostReadiness({ capable: true, backend: "cuda", gpu: true, disk_full: true });
  assert.equal(disk.kind, "incapable");
});
