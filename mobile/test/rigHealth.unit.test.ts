import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {
  dashboardState,
  formatFrameCount,
  formatHealthAgo,
  formatHfr,
  healthFromAge,
  healthLabel,
  type TelemetryPayload,
} from "../src/dashboardModel";

const NOW = new Date("2026-12-06T20:00:00Z");

test("health classification covers active, slow, stale, and idle", () => {
  assert.equal(healthFromAge(null), "idle");
  assert.equal(healthFromAge(12), "active");
  assert.equal(healthFromAge(119), "active");
  assert.equal(healthFromAge(120), "slow");
  assert.equal(healthFromAge(599), "slow");
  assert.equal(healthFromAge(600), "stale");
  assert.equal(healthFromAge(1799), "stale");
  assert.equal(healthFromAge(1800), "idle");
  assert.equal(healthFromAge(400, 300), "active");
  assert.equal(healthLabel("active"), "Active");
  assert.equal(healthLabel("slow"), "Slow");
  assert.equal(healthLabel("stale"), "Stale");
  assert.equal(healthLabel("idle"), "Idle");
});

test("relative timestamps, frame counts, and HFR formatting stay compact", () => {
  assert.equal(formatHealthAgo(12), "12s ago");
  assert.equal(formatHealthAgo(240), "4m ago");
  assert.equal(formatHealthAgo(3600), "1h ago");
  assert.equal(formatHealthAgo(3900), "1h 5m ago");
  assert.equal(formatHealthAgo(null), "—");
  assert.equal(formatFrameCount(12, 14), "12 / 14");
  assert.equal(formatFrameCount(0, 0), "0 / 0");
  assert.equal(formatHfr(1.84, 1.91), "1.8 / 1.9 px");
  assert.equal(formatHfr(1.8, 1.9, 2.44, 2.51), "2.4 / 2.5″");
  assert.equal(formatHfr(null, null), "—");
});

test("dashboard rows read real telemetry health fields", () => {
  const payload: TelemetryPayload = {
    live: true,
    party: { name: "Orion", target: "M42", live: true },
    array: [
      {
        member_id: "1",
        name: "Alex",
        host: true,
        status: "imaging",
        filter: "L",
        exposure_s: 120,
        last_frame_at: "2026-12-06T19:59:48Z",
        last_frame_received_at: "2026-12-06T19:59:48Z",
        frames_accepted: 11,
        frames_received: 12,
        health: "active",
        hfr_latest_px: 1.8,
        hfr_median_px: 1.9,
        hfr_latest_as: 2.4,
        hfr_median_as: 2.5,
      },
      {
        member_id: "2",
        name: "Sam",
        status: "idle",
        filter: "Ha",
        exposure_s: 180,
        last_frame_at: "2026-12-06T19:40:00Z",
        last_frame_received_at: "2026-12-06T19:40:00Z",
        frames_accepted: 4,
        frames_received: 5,
        health: "stale",
        hfr_latest_px: 3.1,
        hfr_median_px: 3.0,
      },
      {
        member_id: "3",
        name: "Pat",
        status: "idle",
        frames_accepted: 0,
        frames_received: 0,
        health: "idle",
      },
    ],
    members: [],
    totals: { online: 1, array_size: 3, frames_accepted: 15, frames_rejected: 2, frames_received: 17, integration_hours: 1 },
  };
  const view = dashboardState(payload, "joiner", NOW);
  const byName = Object.fromEntries(view.rigs.map((row) => [row.name, row]));
  assert.equal(byName.Alex.framesText, "11 / 12");
  assert.equal(byName.Alex.hfrText, "2.4 / 2.5″");
  assert.equal(byName.Alex.lastFrameText, "12s ago");
  assert.equal(byName.Alex.health, "active");
  assert.equal(byName.Alex.healthLabel, "Active");
  assert.equal(byName.Sam.health, "stale");
  assert.equal(byName.Sam.lastFrameText, "20m ago");
  assert.equal(byName.Sam.hfrText, "3.1 / 3.0 px");
  assert.equal(byName.Pat.health, "idle");
  assert.equal(byName.Pat.framesText, "0 / 0");
  assert.equal(byName.Pat.lastFrameText, "—");
});

test("Windows and phone Contributors panels render the health badges", () => {
  const windows = fs.readFileSync(path.join(__dirname, "../src/starboard/LiveDashboard.tsx"), "utf8");
  const phone = fs.readFileSync(path.join(__dirname, "../src/DashboardPanel.tsx"), "utf8");
  assert.match(windows, /HFR \{rig.hfrText\}/);
  assert.match(windows, /health-\$\{rig.health\}/);
  assert.match(windows, /rig.framesText/);
  assert.match(windows, /rig.hfrText/);
  assert.match(windows, /rig.lastFrameText/);
  assert.match(phone, /health-\$\{rig.health\}/);
  assert.match(phone, /rig.framesText/);
  assert.match(phone, /rig.hfrText/);
  assert.match(phone, /rig.lastFrameText/);
});
