// Party calibration card: a cross for a 294 with no darks, a muted cross for a 2600, and the join-request line.
import { test } from "node:test";
import assert from "node:assert/strict";
import { RUIN, groupLine, joinDarksWarning, partyCalibrationView } from "../src/partyCalibrationModel";

test("party card: 294 without darks warns and crosses Darks; 2600 without darks does not fail", () => {
  const view = partyCalibrationView({
    insufficient: true,
    warning: `Amy's Wide (ZWO ASI294MC Pro) has 0 matching darks (need 15). ${RUIN}`,
    cameras: [
      {
        camera: "ZWO ASI294MC Pro", needs_darks: true, darks: "required", status: "insufficient",
        reason: "Amp glow: darks are required.",
        kinds: [
          { kind: "flat", label: "Flats", mark: "cross", count: 0, required: true },
          { kind: "darkflat", label: "Dark flats", mark: "cross", count: 0, required: false },
          { kind: "dark", label: "Darks", mark: "cross", count: 0, required: true },
          { kind: "bias", label: "Bias", mark: "cross", count: 0, required: false },
        ],
        gaps: [{ detail: "Amy's Wide (ZWO ASI294MC Pro) has 0 matching darks (need 15)." }],
      },
      {
        camera: "ZWO ASI2600MC Pro", needs_darks: false, darks: "not_required", status: "sufficient",
        reason: "Flats plus dark flats or bias are enough; darks are not required.",
        kinds: [
          { kind: "flat", label: "Flats", mark: "check", count: 20, required: true },
          { kind: "darkflat", label: "Dark flats", mark: "check", count: 20, required: false },
          { kind: "dark", label: "Darks", mark: "cross", count: 0, required: false },
          { kind: "bias", label: "Bias", mark: "cross", count: 0, required: false },
        ],
      },
    ],
  });
  assert.ok(view);
  assert.equal(view.title, "Party calibration");
  assert.ok(view.banner?.includes("Amy's Wide"));
  assert.ok(view.banner?.includes(RUIN));
  const glow = view.cameras[0];
  const cooled = view.cameras[1];
  assert.equal(glow.kinds.find((kind) => kind.kind === "dark")?.text, "✗ Darks · 0");
  assert.equal(glow.kinds.find((kind) => kind.kind === "dark")?.tone, "bad");
  assert.equal(glow.gaps[0], "Amy's Wide (ZWO ASI294MC Pro) has 0 matching darks (need 15).");
  assert.equal(cooled.kinds.find((kind) => kind.kind === "flat")?.text, "✓ Flats · 20");
  assert.equal(cooled.kinds.find((kind) => kind.kind === "flat")?.tone, "ok");
  assert.equal(cooled.kinds.find((kind) => kind.kind === "dark")?.tone, "muted");
  assert.equal(view.banner?.includes("Justin"), false);
});

test("join-request line: a 294 with no darks warns; a 2600 does not; darks already uploaded stay quiet", () => {
  const line = joinDarksWarning({ camera: "ZWO ASI294MC Pro", calibration: { darks: false } });
  assert.equal(line, `Needs darks (amp glow) and has none. ${RUIN}`);
  assert.equal(joinDarksWarning({ camera: "ZWO ASI294MM Pro", calibration: { known: false, darks: null } })?.includes("amp glow"), true);
  assert.equal(joinDarksWarning({ camera: "ZWO ASI294MC Pro", calibration: { darks: true } }), null);
  assert.equal(joinDarksWarning({ camera: "ZWO ASI2600MC Pro", calibration: { darks: false } }), null);
  assert.equal(joinDarksWarning({ camera: null, calibration: { darks: false } }), null);
  assert.equal(joinDarksWarning({ camera: "QHY268C", calibration: { darks: false } }),
    `Darks recommended for this camera, and has none. ${RUIN}`);
});

test("a group line uses the header fields and nothing else", () => {
  assert.equal(
    groupLine({ kind: "dark", gain: 120, offset: 30, exposure_s: 180, temperature_c: -10, count: 15, members: [{ display_name: "Amy", count: 15 }] }),
    "Darks · gain 120 · offset 30 · 180 s · -10 °C · 15 frames · Amy",
  );
  assert.equal(groupLine({ kind: "flat", exposure_s: 0.2, count: 1, members: [] }), "Flats · 0.2 s · 1 frame");
});

test("guests get no card", () => {
  assert.equal(partyCalibrationView(null), null);
  assert.equal(partyCalibrationView(undefined), null);
});

test("Wave 2 phone and Windows live screens keep their layout and show party calibration", () => {
  const fs = require("node:fs") as typeof import("node:fs");
  const path = require("node:path") as typeof import("node:path");
  const room = fs.readFileSync(path.join(__dirname, "../app/party/[id].tsx"), "utf8");
  const windows = fs.readFileSync(path.join(__dirname, "../src/StarboardLive.tsx"), "utf8");
  assert.match(room, /testID="live-hud"/);
  assert.match(room, /<PhoneImmersive/);
  assert.match(room, /<PartyCalibrationCard calibration=\{party\.party_calibration\}/);
  assert.match(room, /inspect-\$\{tab\}/);
  assert.match(room, /"calibration"/);
  assert.match(windows, /<LiveDashboard/);
  assert.match(windows, /<PartyCalibrationStarboard calibration=\{party\?\.party_calibration\}/);
  const dash = fs.readFileSync(path.join(__dirname, "../src/starboard/LiveDashboard.tsx"), "utf8");
  assert.match(dash, /party-calibration-fold/);
});
