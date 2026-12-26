import test from "node:test";
import assert from "node:assert/strict";
import { dashboardState, type TelemetryPayload } from "../src/dashboardModel";
import { formatStackWeightBreakdown, formatStackWeightPct, stackWeightTitle } from "../src/stackWeight";
import { subDetailRows } from "../src/SubDetails.rows";

test("stack weight formatting shows share and the noise, sharpness, overlap breakdown", () => {
  assert.equal(formatStackWeightPct({ stack_weight_pct: 12.44 }), "12.4%");
  assert.equal(formatStackWeightPct({ weight_pct: 50 }), "50.0%");
  assert.equal(formatStackWeightPct({}), "—");
  assert.equal(
    formatStackWeightBreakdown({ noise: 1, sharpness: 0.82, overlap: 0.95 }),
    "Noise 1.00 · Sharpness 0.82 · Overlap 0.95",
  );
  assert.match(stackWeightTitle({ stack_weight_pct: 33.3, weight_breakdown: { noise: 0.9, sharpness: 1, overlap: 1 } }), /Stack weight 33.3%/);
});

test("sub details list the stack weight and breakdown", () => {
  const rows = subDetailRows({
    exptime_s: 60, filter: null, fwhm_px: 1.8, star_count: 40,
    stack_weight_pct: 18.2, weight_breakdown: { noise: 1.1, sharpness: 0.9, overlap: 0.8 },
  });
  assert.deepEqual(rows.find((row) => row.label === "Stack weight"), { label: "Stack weight", value: "18.2%" });
  assert.equal(rows.find((row) => row.label === "Weight breakdown")?.value, "Noise 1.10 · Sharpness 0.90 · Overlap 0.80");
});

test("dashboard contributor rows carry stack weight share and per-sub pills", () => {
  const payload: TelemetryPayload = {
    live: true,
    party: { name: "Orion", target: "M42", live: true, status: "open" },
    array: [{
      member_id: "amy", name: "Amy", host: true, status: "imaging", hours_accepted: 1.2,
      stack_weight_pct: 62.5, weight_breakdown: { noise: 1, sharpness: 0.95, overlap: 1 },
    }],
    members: [{ member_id: "amy", frames_accepted: 2, frames_rejected: 0, hours_accepted: 1.2 }],
    totals: { frames_accepted: 2, frames_rejected: 0, integration_hours: 1.2 },
    subs: [{ id: "s1", member: "amy", filename: "light_0001.fits", stack_weight_pct: 40, weight_breakdown: { noise: 1, sharpness: 1, overlap: 1 } }],
  };
  const view = dashboardState(payload, "host", new Date("2026-12-06T20:00:00Z"));
  assert.equal(view.rigs[0].stackWeightText, "62.5%");
  assert.match(view.rigs[0].stackWeightDetail, /Sharpness 0.95/);
  assert.equal(view.rigs[0].subs[0].stackWeightText, "40.0%");
});
