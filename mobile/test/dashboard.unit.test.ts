import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { dashboardState, exposureLine, formatChatTime, goalFields, goalLabel, liveTimeLabel, rigOpacity, rigTitle, sessionDataLabel, storageForRole, uploadText, type TelemetryPayload } from "../src/dashboardModel";

const NOW = new Date("2026-12-06T20:00:00Z");

type TelemetryRow = NonNullable<TelemetryPayload["array"]>[number];

function rig(partial: TelemetryRow): TelemetryRow {
  return { member_id: partial.name, name: partial.name, host: false, target: "M42", filter: "L", exposure_s: 60, upload_state: "accepted", upload_progress: null, queued_count: 0, ...partial };
}

function payload(rows: TelemetryRow[], extra: Partial<TelemetryPayload> = {}): TelemetryPayload & { array: TelemetryRow[] } {
  return {
    live: rows.some((row) => row.status !== "offline"),
    party: { name: "Orion", target: "M42", live: true, status: "open" },
    preview: { version: 4, age_s: 12, paused: false },
    array: rows,
    members: rows.map((row) => ({ member_id: row.member_id, frames_accepted: 4, frames_received: 5, frames_rejected: 1, accept_rate: 0.8, hours_uploaded: 1, hours_accepted: 0.8 })),
    totals: { online: rows.filter((row) => row.status !== "offline").length, array_size: rows.length, integration_hours: 1.5, accept_rate: 0.8, frames_accepted: 4, frames_rejected: 1, frames_received: 5, by_filter: { L: { integration_s: 3600, frames_accepted: 4 } } },
    storage: { used_bytes: 100, free_bytes: 300, free_pct: 75, free_gb: 0.3, total_gb: 0.4 },
    ...extra,
  };
}

test("rig rows keep imaging, uploading, idle and offline, with the approved opacities", () => {
  assert.equal(rigOpacity("imaging"), 1);
  assert.equal(rigOpacity("uploading"), 1);
  assert.equal(rigOpacity("idle"), 0.85);
  assert.equal(rigOpacity("offline"), 0.55);
  const view = dashboardState(payload([
    rig({ name: "Amy", status: "imaging", upload_state: "accepted" }),
    rig({ name: "Sam", status: "uploading", upload_state: "uploading", upload_progress: 81 }),
    rig({ name: "Eve", status: "uploading", upload_state: "queued", queued_count: 9 }),
    rig({ name: "Dev", status: "imaging", upload_state: "rejected" }),
    rig({ name: "Leo", status: "offline", upload_state: "failed" }),
    rig({ name: "Jenna", status: "idle" }),
  ]), "joiner", NOW);
  const byName = Object.fromEntries(view.rigs.map((row) => [row.name, row]));
  assert.equal(byName.Amy.status, "imaging");
  assert.equal(byName.Amy.opacity, 1);
  assert.equal(byName.Amy.upload, "Synced");
  assert.equal(byName.Sam.upload, "Uploading 81%");
  assert.equal(byName.Sam.progress, 81);
  assert.equal(byName.Eve.upload, "Queued · 9");
  assert.equal(byName.Dev.upload, "Last rejected");
  assert.equal(byName.Leo.status, "offline");
  assert.equal(byName.Leo.opacity, 0.55);
  assert.equal(byName.Leo.upload, "Failed");
  assert.equal(byName.Jenna.status, "idle");
  assert.equal(byName.Jenna.opacity, 0.85);
  assert.equal(view.countsLabel, "2 imaging · 2 uploading · 1 idle · 1 offline");
  const cloudy = dashboardState(payload([rig({ name: "Deck OSC", status: "clouds" }), rig({ name: "Unknown", status: "paused" })]), "host", NOW);
  const cloudyByName = Object.fromEntries(cloudy.rigs.map((row) => [row.name, row]));
  assert.equal(cloudyByName["Deck OSC"].status, "clouds");
  assert.equal(cloudyByName.Unknown.status, "offline");
});

test("filter goals sum across rigs and the percent is integrated over that sum", () => {
  const view = dashboardState({
    party: { name: "Orion", target: "NGC 2244", live: true },
    live: true,
    array: [rig({ name: "North", status: "imaging" })],
    members: [],
    totals: { online: 1, array_size: 1, integration_hours: 1.5, accept_rate: 1, frames_accepted: 16, frames_rejected: 0, frames_received: 16, by_filter: { L: { integration_s: 5400, frames_accepted: 16 }, Ha: { integration_s: 1200, frames_accepted: 4 } } },
    filter_goals: [{ member_id: "1", goals: { L: 4 } }, { member_id: "2", goals: { L: 2 } }],
    preview: { version: 1, age_s: 1 },
    storage: null,
  }, "host", NOW);
  const byName = Object.fromEntries(view.filters.map((row) => [row.name, row]));
  assert.equal(byName.L.goalHours, 6);
  assert.equal(byName.L.hoursNumber, 1.5);
  assert.equal(byName.L.percent, 0.25);
  assert.equal(byName.Ha.goalHours, null);
  assert.equal(byName.Ha.percent, null);
  assert.equal(byName.L.percent, byName.L.hoursNumber / (byName.L.goalHours || 1));
});

test("an empty party shows dashes and the v5 empty line", () => {
  const view = dashboardState({ party: { name: "Orion", target: "M42", live: false }, live: false, array: [], members: [], totals: { online: 0, array_size: 0, frames_received: 0, frames_accepted: 0, frames_rejected: 0, accept_rate: null, integration_hours: 0, by_filter: {} }, preview: { version: 0, age_s: null }, storage: null }, "host", NOW);
  assert.equal(view.empty, true);
  assert.equal(view.onlineLabel, "—");
  assert.equal(view.integration, "—");
  assert.equal(view.accept, "—");
  assert.equal(view.live, false);
  assert.equal(view.rigs.length, 0);
});

test("the joiner view hides host byte counts and keeps the free-space line", () => {
  const storage = { used_bytes: 363.8e9, free_bytes: 148.2e9, free_pct: 29, free_gb: 148.2, total_gb: 512 };
  const host = storageForRole(storage, "host");
  const joiner = storageForRole(storage, "joiner");
  assert.equal(host.showsBytes, true);
  assert.match(host.line || "", /GB used/);
  assert.equal(joiner.showsBytes, false);
  assert.equal(joiner.usedGb, null);
  assert.equal(joiner.line, "Host PC · 148 GB free of 512 GB");
  assert.equal(JSON.stringify(joiner).includes("used_bytes"), false);
  const view = dashboardState(payload([rig({ name: "Maya", status: "imaging" })], { storage }), "joiner", NOW);
  assert.equal(view.storage.showsBytes, false);
  assert.equal(view.storage.line, "Host PC · 148 GB free of 512 GB");
});

test("upload labels cover synced, percent, queue, rejected and failed", () => {
  assert.deepEqual(uploadText("accepted", null, 0), { text: "Synced", progress: null });
  assert.deepEqual(uploadText("uploading", 81, 0), { text: "Uploading 81%", progress: 81 });
  assert.deepEqual(uploadText("queued", null, 9), { text: "Queued · 9", progress: null });
  assert.equal(uploadText("rejected", null, 0).text, "Last rejected");
  assert.equal(uploadText("failed", null, 0).text, "Failed");
});

test("Dashboard is the first Live View tab and Histogram sits in the more menu", () => {
  const room = fs.readFileSync(path.join(__dirname, "../app/party/[id].tsx"), "utf8");
  const panel = fs.readFileSync(path.join(__dirname, "../src/DashboardPanel.tsx"), "utf8");
  assert.match(panel, /testID=\{`live-tab-\$\{id\}`\}/);
  assert.doesNotMatch(panel, /live-tab-histogram/);
  const dashboard = panel.indexOf('["dashboard", "Dashboard"]');
  const frames = panel.indexOf('["frames", "Frames"]');
  const timeline = panel.indexOf('["timeline", "Timeline"]');
  assert.ok(dashboard >= 0 && dashboard < frames && frames < timeline);
  assert.match(room, /useState<"dashboard" \| "frames" \| "timeline">\("dashboard"\)/);
  assert.match(room, /label="Histogram"/);
  assert.match(room, /testID="open-histogram"/);
  assert.match(room, /testID="live-hud"/);
  assert.match(room, /inspect-\$\{tab\}/);
  assert.match(room, /Live Stack/);
  assert.doesNotMatch(room, /testID="tab-chat"/);
  assert.doesNotMatch(room, /live-tab-histogram/);
});

test("the desktop shell keeps the a54ac1c Frames layout and the phone uses PhoneImmersive", () => {
  const room = fs.readFileSync(path.join(__dirname, "../app/party/[id].tsx"), "utf8");
  const windows = fs.readFileSync(path.join(__dirname, "../src/StarboardLive.tsx"), "utf8");
  assert.match(room, /Platform\.OS === "web"/);
  assert.match(room, /<StarboardLive partyId=/);
  const desktop = room.slice(room.indexOf("desktopShell || layout.isLandscape ? ("), room.indexOf("<PhoneImmersive"));
  assert.ok(desktop.length > 0, "desktop Frames branch is missing");
  assert.match(desktop, /\{stage\}/);
  assert.match(desktop, /\{chat\}/);
  assert.match(desktop, /\{topBar\}/);
  assert.match(desktop, /<LiveTabs tab=\{liveTab\}/);
  assert.doesNotMatch(desktop, /PhoneImmersive/);
  assert.match(room, /<ZoomableLiveImage\b/);
  assert.doesNotMatch(windows, /PhoneImmersive|DashboardPanel/);
  assert.match(windows, /data-testid="live-tab-frames"/);
  assert.match(windows, /data-testid="live-stage"/);
});

test("a member with two rigs keeps separate goals and each row shows x / goal", () => {
  const view = dashboardState({
    party: { name: "Orion", target: "NGC 2244", live: true, created_at: "2026-12-16T01:00:00Z" },
    live: true,
    array: [
      { member_id: "1", rig_id: "11", rig_name: "North pier", name: "Host", host: true, status: "imaging", filter: "L", exposure_s: 180, hours_accepted: 1.1, last_frame_at: "2026-12-06T19:58:12Z" },
      { member_id: "1", rig_id: "12", rig_name: "Deck OSC", name: "Host", host: true, status: "imaging", filter: "OSC / no filter", exposure_s: 240, hours_accepted: 0.5, last_frame_at: "2026-12-06T19:56:00Z" },
    ],
    members: [{ member_id: "1", hours_accepted: 1.6 }],
    totals: { online: 2, array_size: 2, integration_hours: 1.6, frames_accepted: 8, frames_rejected: 0, frames_received: 8, by_filter: { L: { integration_s: 3960 }, "OSC / no filter": { integration_s: 1800 } } },
    filter_goals: [{ rig_id: "11", goals: { L: 4 } }, { rig_id: "12", goals: { "OSC / no filter": 2 } }],
    preview: { version: 1, age_s: 1 },
    storage: { used_bytes: 8.6 * 1024 ** 3, free_bytes: 40 * 1024 ** 3 },
  }, "host", NOW);
  assert.equal(rigTitle({ name: "Host", rig_name: "North pier" }), "North pier");
  assert.equal(view.rigs[0].integrationText, "1.1 hr / 4.0 hr · 28%");
  assert.equal(view.rigs[1].name, "Deck OSC");
  assert.equal(view.rigs[1].integrationText, "0.5 hr / 2.0 hr · 25%");
  assert.equal(view.filters.find((row) => row.name === "L")?.goalHours, 4);
  assert.equal(view.filters.find((row) => row.name === "OSC / no filter")?.goalHours, 2);
  assert.match(view.rigs[0].exposureLine, /^L 180 s \(\d+:\d{2}\)$/);
  assert.match(exposureLine(null, 240, "2026-12-06T19:56:00Z", NOW, "imaging"), /^OSC \/ no filter 240 s /);
});

test("each rig's goal form lists only that rig's filters", () => {
  assert.deepEqual(goalFields(["L"], []), ["L"]);
  assert.deepEqual(goalFields(["OSC / no filter"], ["Ha"]), ["OSC / no filter", "Ha"]);
  assert.deepEqual(goalFields(["L"], []), ["L"]);
  const osc = goalFields(["OSC / no filter"]);
  const mono = goalFields(["L", "Ha"]);
  assert.equal(osc.includes("L"), false);
  assert.equal(mono.includes("OSC / no filter"), false);
  assert.deepEqual(goalLabel("OSC / no filter"), { text: "OSC", title: "OSC / no filter" });
  assert.deepEqual(goalLabel("Ha"), { text: "Ha" });
});

test("live time and session data stay filled while the party is live", () => {
  assert.equal(liveTimeLabel("2026-12-06T17:12:00Z", NOW, true), "2h 48m");
  assert.equal(liveTimeLabel(undefined, NOW, true), "0m");
  assert.equal(liveTimeLabel(undefined, NOW, false), "—");
  assert.equal(sessionDataLabel(8.6, null, true), "8.6 GB");
  assert.equal(sessionDataLabel(null, null, true), "—");
  assert.equal(sessionDataLabel(null, "Host PC · 40 GB free of 48 GB", true), "Host PC · 40 GB free of 48 GB");
  assert.equal(sessionDataLabel(null, null, false), "—");
  const closed = dashboardState(payload([rig({ name: "Amy", status: "uploading" })]), "host", NOW, { closed: true });
  assert.equal(closed.rigs[0].status, "idle");
});

test("chat stamps a UTC message in the viewer's zone", () => {
  const stamp = formatChatTime("2026-12-16T04:35:00", "America/New_York");
  assert.match(stamp, /11:35/);
  assert.match(stamp, /PM/);
});
