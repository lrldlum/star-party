// Live Calibration Select buttons stay available when frames are missing or already Ready.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

function read(rel: string): string {
  return fs.readFileSync(path.join(ROOT, rel), "utf8");
}

test("Live Calibration rows always show a Select button for every frame kind", () => {
  const live = read("app/party/[id].tsx");
  assert.match(live, /kind: "dark"/);
  assert.match(live, /kind: "flat"/);
  assert.match(live, /kind: "bias"/);
  assert.match(live, /kind: "darkflat"/);
  assert.match(live, /live-cal-select-\$\{item\.kind\}/);
  assert.match(live, /live-cal-row-\$\{item\.kind\}/);
  assert.match(live, /live-cal-status-\$\{item\.kind\}/);
  assert.match(live, /Select \$\{item\.title\}/);
  assert.match(live, /ready \? "Ready" : "Missing"/);
  assert.doesNotMatch(live, /\{!ready &&[\s\S]*live-cal-select/);
  assert.match(live, /LiveCalibrationPicker/);
  assert.match(live, /setCalPickKind\(item\.kind\)/);
  assert.match(live, /<Pressable[\s\S]*live-cal-select-\$\{item\.kind\}/);
});

test("Live Select opens the real calibration file picker in a landscape Modal", () => {
  const picker = read("src/LiveCalibrationPicker.tsx");
  assert.match(picker, /CalibrationPicker/);
  assert.match(picker, /LANDSCAPE_MODAL_ORIENTATIONS/);
  assert.match(picker, /supportedOrientations=\{\[\.\.\.LANDSCAPE_MODAL_ORIENTATIONS\]\}/);
  assert.match(picker, /kinds=\{\[kind\]\}/);
  assert.match(picker, /useWindowDimensions/);
  assert.match(picker, /height: sheetH/);
  assert.match(read("src/CalibrationPicker.tsx"), /DocumentPicker\.getDocumentAsync/);
});

test("sidebar lists all seven phone tabs and replaces routes", () => {
  const bar = read("src/PhoneTabBar.tsx");
  for (const id of ["tab-home", "tab-parties", "tab-live", "tab-sky", "tab-library", "tab-calibration", "tab-equipment"]) {
    assert.match(bar, new RegExp(id));
  }
  assert.match(bar, /label: "Library"/);
  assert.match(bar, /label: "Calibration"/);
  assert.match(bar, /router\.replace/);
  assert.match(bar, /phone-tab-scroll/);
  assert.match(bar, /width: hidden \? 0 : width/);
  assert.match(read("app/calibration.tsx"), /phone-calibration|PhoneCalibration/);
  assert.match(read("app/library.tsx"), /phone-library/);
});
