import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { dashboardState, mergeContributorRows, plural, sessionDataLabel, storageForRole } from "../src/dashboardModel";
import { dedupeRigNames } from "../src/libraryUtils";

const HERE = path.dirname(new URL(import.meta.url).pathname);
const NOW = new Date("2026-12-06T20:00:00Z");

test("FI-1 phone live preview keeps the stack aspect ratio and contain fit", () => {
  const panel = fs.readFileSync(path.join(HERE, "../src/DashboardPanel.tsx"), "utf8");
  assert.match(panel, /aspectRatio: 6248 \/ 4176/);
  assert.match(panel, /resizeMode="contain"/);
  assert.match(panel, /objectFit: "contain"/);
});

test("FI-2 dashboard scroll leaves Session Stats clear of the tab bar", () => {
  const room = fs.readFileSync(path.join(HERE, "../app/party/[id].tsx"), "utf8");
  assert.match(room, /paddingBottom: 36/);
  assert.match(room, /style=\{\{ flex: 1, minHeight: 0 \}\}/);
  assert.match(room, /testID="phone-session-stats"|DashboardPanel/);
});

test("FI-3 contributor rows merge a missing rig_id and keep a joined guest", () => {
  const merged = mergeContributorRows([
    { member_id: "1", rig_id: null, name: "QA100 Rig A Host", host: true, status: "imaging", hours_accepted: 0.2 },
    { member_id: "1", rig_id: 1, rig_name: "QA100 Rig A", name: "QA100 Rig A Host", host: true, status: "imaging", hours_accepted: 0.4 },
  ]);
  assert.equal(merged.length, 1);
  assert.equal(merged[0].rig_id, 1);
  assert.equal(Math.round((merged[0].hours_accepted || 0) * 10) / 10, 0.6);
  const view = dashboardState({
    live: true,
    party: { name: "QA", target: "IC 342", live: true },
    array: [
      { member_id: "1", rig_id: null, name: "QA100 Rig A Host", host: true, status: "imaging", hours_accepted: 0.2 },
      { member_id: "1", rig_id: 1, rig_name: "QA100 Rig A", name: "QA100 Rig A Host", host: true, status: "imaging", hours_accepted: 0.4 },
    ],
    totals: { online: 2, array_size: 2, integration_hours: 0.6, frames_accepted: 5, frames_rejected: 0, frames_received: 5 },
  }, "host", NOW, { members: [{ id: 1, display_name: "QA100 Rig A Host", is_host: true }, { id: 2, display_name: "Joined guest", is_host: false }] });
  assert.equal(view.rigs.length, 2);
  assert.equal(view.rigs.some((row) => row.name === "Joined guest"), true);
  assert.equal(view.activeCount, 1);
  assert.equal(plural(view.activeCount, "Active Rig", "Active Rigs"), "1 Active Rig");
});

test("FI-4 session data uses used_bytes or the free storage line", () => {
  assert.equal(sessionDataLabel(0.3, null, true), "0.3 GB");
  assert.equal(sessionDataLabel(null, "Host PC · 40 GB free of 48 GB", true), "Host PC · 40 GB free of 48 GB");
  const host = storageForRole({ free_gb: 40, total_gb: 48, free_pct: 83 }, "host");
  assert.equal(host.line, "Host PC · 40 GB free of 48 GB");
  const routes = fs.readFileSync(path.join(HERE, "../../backend/app/party_routes.py"), "utf8");
  assert.match(routes, /storage_bytes/);
  assert.match(routes, /used_bytes/);
  assert.match(routes, /party.host_user_id == viewer.id/);
});

test("FI-5 tools sheet badges stay single line", () => {
  const room = fs.readFileSync(path.join(HERE, "../src/RoomList.tsx"), "utf8");
  assert.match(room, /flexShrink: 0/);
  assert.match(room, /numberOfLines=\{1\}>HOST/);
  assert.match(room, /numberOfLines=\{1\}>YOU/);
  assert.match(room, /fontSize: 12/);
});

test("FI-6 and FI-7 phone type and contrast tokens", () => {
  const room = fs.readFileSync(path.join(HERE, "../app/party/[id].tsx"), "utf8");
  const chat = fs.readFileSync(path.join(HERE, "../src/PartyChat.tsx"), "utf8");
  const look = fs.readFileSync(path.join(HERE, "../src/StackLookPanel.tsx"), "utf8");
  const badge = fs.readFileSync(path.join(HERE, "../src/v5/ui.tsx"), "utf8");
  const styles = fs.readFileSync(path.join(HERE, "../src/asiair/rn/styles.ts"), "utf8");
  assert.match(room, /dashKicker: \{ color: colors\.ink2.*fontSize: 12/);
  assert.match(room, /calBtnText: \{ color: colors\.acc/);
  assert.match(room, /done: \{ color: colors\.acc/);
  assert.match(chat, /LIVE CHAT/);
  assert.match(chat, /fontSize: 12/);
  assert.match(look, /color: colors\.acc/);
  assert.match(badge, /fontSize: 12/);
  assert.match(badge, /#B91C1C/);
  assert.match(styles, /colors\.acc/);
});

test("FI-8 and FI-14 pluralize rigs and participants", () => {
  assert.equal(plural(1, "rig", "rigs"), "1 rig");
  assert.equal(plural(1, "Active Rig", "Active Rigs"), "1 Active Rig");
  assert.equal(plural(1, "Participant", "Participants"), "1 Participant");
  const timeline = fs.readFileSync(path.join(HERE, "../src/PhoneTimeline.tsx"), "utf8");
  assert.match(timeline, /1 rig/);
});

test("FI-9 library rig names collapse case and underscore variants", () => {
  assert.deepEqual(dedupeRigNames(["QA100 Rig A", "QA100_Rig_A"]), ["QA100 Rig A"]);
});

test("FI-10 iPhone calibration picker does not send users to the Windows app", () => {
  const picker = fs.readFileSync(path.join(HERE, "../src/CalibrationPicker.tsx"), "utf8");
  assert.match(picker, /Choose files from this iPhone/);
  assert.match(picker, /isDesktopHostShell\(\)/);
  assert.match(picker, /expo-document-picker/);
});

test("FI-11 Discover Join posts membership before opening the room", () => {
  const join = fs.readFileSync(path.join(HERE, "../app/party/join.tsx"), "utf8");
  assert.match(join, /joinDirect/);
  assert.match(join, /\/join/);
  assert.match(join, /onPrimary=\{\(\) => joinDirect\(p.id\)\}/);
});

test("FI-12 phone touch targets stay at least 44pt", () => {
  const back = fs.readFileSync(path.join(HERE, "../src/BackButton.tsx"), "utf8");
  const room = fs.readFileSync(path.join(HERE, "../app/party/[id].tsx"), "utf8");
  const chat = fs.readFileSync(path.join(HERE, "../src/PartyChat.tsx"), "utf8");
  const picker = fs.readFileSync(path.join(HERE, "../src/CalibrationPicker.tsx"), "utf8");
  assert.match(back, /minHeight: 44/);
  assert.match(room, /minHeight: 44/);
  assert.match(chat, /minHeight: 44/);
  assert.match(picker, /minHeight: 44/);
});
