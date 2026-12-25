import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {
  FAILOVER_BANNER, canDemote, canPromote, demoteBody, failoverBanner, isCohost, promoteBody, resumeKeepsProgress, roleBadge,
} from "../src/cohost";
import { dashboardState, type TelemetryPayload } from "../src/dashboardModel";

const HERE = __dirname;

test("co-host badge is shown for role co-host and hidden for the host", () => {
  assert.equal(roleBadge({ is_host: true, role: "host" }), "HOST");
  assert.equal(roleBadge({ is_host: false, role: "co-host" }), "CO-HOST");
  assert.equal(roleBadge({ is_host: false, role: "co_host" }), "CO-HOST");
  assert.equal(roleBadge({ is_host: false, role: "contributor" }), null);
  assert.equal(isCohost({ role: "co-host" }), true);
});

test("only the host can promote or demote from the contributors panel", () => {
  const amy = { id: 2, display_name: "Amy", role: "contributor" };
  const cohost = { id: 2, display_name: "Amy", role: "co-host" };
  assert.equal(canPromote({ is_host: true }, amy), true);
  assert.equal(canPromote({ is_host: false }, amy), false);
  assert.equal(canDemote({ is_host: true }, cohost), true);
  assert.equal(canDemote({ is_host: false }, cohost), false);
  assert.deepEqual(promoteBody(), { role: "co-host" });
  assert.deepEqual(demoteBody(), { role: "contributor" });
});

test("failover banner uses the party status copy", () => {
  assert.equal(failoverBanner({ failover: { active: true } }), FAILOVER_BANNER);
  assert.equal(failoverBanner({ failover: { active: false } }), null);
  assert.equal(FAILOVER_BANNER, "Primary host offline — Co-host took over");
});

test("dashboard rows carry the co-host flag from the member list", () => {
  const payload: TelemetryPayload = {
    live: true,
    party: { name: "Orion", target: "M42", live: true, status: "open" },
    preview: { version: 1, age_s: 2, paused: false },
    array: [{ member_id: "2", name: "Amy", host: false, status: "idle", hours_accepted: 0 }],
    members: [],
    totals: { online: 0, array_size: 1, integration_hours: 0, frames_accepted: 0, frames_rejected: 0, frames_received: 0 },
    storage: { used_bytes: 0, free_bytes: 1 },
  };
  const view = dashboardState(payload, "host", new Date(), {
    members: [{ id: 2, display_name: "Amy", is_host: false, role: "co-host" }],
  });
  assert.equal(view.rigs[0].cohost, true);
  assert.equal(view.rigs[0].memberId, "2");
});

test("resume keeps stacked progress and does not force a rejoin", () => {
  assert.equal(resumeKeepsProgress({ rejoin_required: false, already_stacked: ["aaa"], accepted_count: 1 }), true);
  assert.equal(resumeKeepsProgress({ rejoin_required: true }), false);
});

test("Windows contributors panel and room list include co-host actions and the banner", () => {
  const dash = fs.readFileSync(path.join(HERE, "../src/starboard/LiveDashboard.tsx"), "utf8");
  const room = fs.readFileSync(path.join(HERE, "../src/RoomList.tsx"), "utf8");
  const phone = fs.readFileSync(path.join(HERE, "../src/DashboardPanel.tsx"), "utf8");
  const live = fs.readFileSync(path.join(HERE, "../src/StarboardLive.tsx"), "utf8");
  assert.match(dash, /failover-banner/);
  assert.match(dash, /Make co-host/);
  assert.match(dash, /Remove co-host/);
  assert.match(dash, /Co-Host/);
  assert.match(room, /CO-HOST/);
  assert.match(room, /Make co-host/);
  assert.match(phone, /failover-banner/);
  assert.match(phone, /CO-HOST/);
  assert.match(live, /\/heartbeat/);
  assert.match(live, /\/replica/);
  assert.match(live, /handback/);
});
