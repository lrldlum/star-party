import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { moonPhaseCycle, moonPhaseName, moonIlluminationPercent } from "../src/skyForecastMath";
import {
  bortleColor,
  cloudIconKind,
  DEV_FORECAST_PRESETS,
  qualityColor,
  readDevForecastKey,
  seeingTier,
  transparencyTier,
} from "../src/skyTileConfig";
import { calibrationChipLabel, formatCaptureDate, rigCalibrationStatus } from "../src/rigCalibrationStatus";
import { downloadCountdownLabel, partyHasImagingData } from "../src/partyExpiry";
import { countLabel, hoursLabel as homeHoursLabel } from "../src/countLabel";
import { formatForecast } from "../src/skyForecastMath";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (rel: string) => fs.readFileSync(path.join(ROOT, rel), "utf8");

test("moon phase names cover the eight lunar phases from cycle position", () => {
  assert.equal(moonPhaseName(0), "new");
  assert.equal(moonPhaseName(0.12), "waxing-crescent");
  assert.equal(moonPhaseName(0.25), "first-quarter");
  assert.equal(moonPhaseName(0.38), "waxing-gibbous");
  assert.equal(moonPhaseName(0.5), "full");
  assert.equal(moonPhaseName(0.62), "waning-gibbous");
  assert.equal(moonPhaseName(0.75), "last-quarter");
  assert.equal(moonPhaseName(0.88), "waning-crescent");
  const cycle = moonPhaseCycle(new Date("2026-12-28T00:00:00Z"));
  assert.ok(cycle >= 0 && cycle < 1);
  assert.ok(moonIlluminationPercent(new Date("2026-12-28T00:00:00Z")) >= 0);
});

test("condition tiles use one threshold table for quality, clouds, and Bortle color", () => {
  assert.equal(transparencyTier("88%"), "good");
  assert.equal(transparencyTier("55%"), "mediocre");
  assert.equal(transparencyTier("22%"), "poor");
  assert.equal(seeingTier('1.1"'), "good");
  assert.equal(seeingTier('2.0"'), "mediocre");
  assert.equal(seeingTier('3.0"'), "poor");
  assert.equal(cloudIconKind(4), "starry");
  assert.equal(cloudIconKind(40), "few");
  assert.equal(cloudIconKind(55), "partly");
  assert.equal(cloudIconKind(92), "overcast");
  assert.equal(qualityColor("good"), "#15803D");
  assert.notEqual(bortleColor(3), bortleColor(9));
  assert.equal(readDevForecastKey("?dev_forecast=b"), "b");
  assert.equal(DEV_FORECAST_PRESETS.a.bortle, 3);
  assert.equal(DEV_FORECAST_PRESETS.c.cloud, 92);
});

test("dev forecast presets override live metrics for screenshots", () => {
  const preset = DEV_FORECAST_PRESETS.a;
  const forced = formatForecast({
    cloud: preset.cloud,
    transparency: preset.transparency,
    seeing: preset.seeing,
    moon: preset.moonPct,
    moonCycle: preset.moonCycle,
    bortle: preset.bortle,
  });
  assert.equal(forced.cloud, "4%");
  assert.equal(forced.bortle, "3");
  assert.equal(forced.moonPhase, "new");
  assert.match(read("src/skyForecast.ts"), /applyDevForecast/);
  assert.match(read("src/skyTileConfig.ts"), /dev_forecast/);
});

test("calibration status uses capture dates and the four rig kinds", () => {
  const rows = [
    { kind: "flat" as const, filter: "", source: "local" as const, master: false, files: ["a.fits"], warnings: [], metadata: [{ date_obs: "2026-12-28T02:00:00" }] },
  ];
  const flats = rigCalibrationStatus(rows, "flat", "Flats");
  const darks = rigCalibrationStatus(rows, "dark", "Darks");
  assert.equal(flats.ready, true);
  assert.equal(flats.capturedLabel, "Dec 28, 2026");
  assert.equal(calibrationChipLabel(flats), "Flats ✓ Dec 28, 2026");
  assert.equal(darks.ready, false);
  assert.equal(formatCaptureDate("2026-12-28"), "Dec 28, 2026");
});

test("count labels stay singular at one", () => {
  assert.equal(countLabel(1, "member"), "1 member");
  assert.equal(countLabel(2, "member"), "2 members");
  assert.equal(countLabel(1, "sub"), "1 sub");
  assert.equal(countLabel(1, "rig"), "1 rig");
  assert.equal(homeHoursLabel(1), "1.0 hr");
  assert.equal(homeHoursLabel(0), "0.0 hrs");
});

test("past-party download countdown and empty-party detection", () => {
  assert.equal(downloadCountdownLabel({ download_hours_left: 31 }), "Downloads expire in 31h");
  assert.equal(downloadCountdownLabel({ downloads_expired: true }), "Downloads expired");
  assert.equal(partyHasImagingData({ stack: { accepted_count: 0, received_count: 0 } }), false);
  assert.equal(partyHasImagingData({ stack: { accepted_count: 2 } }), true);
});

test("Gear and Calibration share one rig library and the live HUD has Home", () => {
  const gear = read("src/PhoneEquipment.tsx");
  const cal = read("src/PhoneCalibration.tsx");
  const live = read("app/party/[id].tsx");
  const hud = read("src/LiveHudBar.tsx");
  const home = read("app/(tabs)/tonight.tsx");
  assert.match(gear, /calibrationEndpoint/);
  assert.match(cal, /calibrationEndpoint/);
  assert.match(gear, /CalibrationDetailSheet/);
  assert.match(cal, /CalibrationDetailSheet/);
  assert.doesNotMatch(gear, /title: "Lights"/);
  assert.match(gear, /calibration-card-\$\{item.kind\}/);
  assert.match(hud, /label="Home"/);
  assert.match(hud, /label="Settings"/);
  assert.match(hud, /label="Full screen"/);
  assert.match(hud, /label="Collect from rig"/);
  assert.match(hud, /minHeight: 44/);
  assert.match(live, /LiveHudBar/);
  assert.match(live, /gestureEnabled|LiveHudBar/);
  assert.match(home, /ProceduralSkyCanvas/);
  assert.match(home, /height: 220/);
  assert.match(home, /home-logo/);
  assert.match(read("src/ProceduralSkyCanvas.tsx"), /bortle <= 3/);
  assert.match(read("src/CalibrationDetailSheet.tsx"), /sheet/);
  assert.match(read("src/CalibrationPicker.tsx"), /sheet \? null/);
  assert.match(read("src/PhoneEquipment.tsx"), /\+ Rotator/);
  assert.match(read("app/party/index.tsx"), /Past parties/);
  assert.doesNotMatch(read("app/party/index.tsx"), /Swipe left to delete/);
  assert.match(read("app/party/index.tsx"), /backgroundColor: "#DC2626"/);
  assert.match(read("app/party/index.tsx"), />Delete</);
  assert.match(read("src/PhonePartyCard.tsx"), /return "View"/);
  assert.match(read("src/communityFeed.ts"), /Orion Nebula stack/);
  assert.doesNotMatch(read("src/communityFeed.ts"), /\bridge\b/i);
  assert.match(read("src/OpticalTrain.tsx"), /slotLabel/);
  assert.match(read("app/_layout.tsx"), /fullScreenGestureEnabled: true/);
});
