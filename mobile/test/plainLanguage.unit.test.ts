import test from "node:test";
import assert from "node:assert/strict";
import {
  defaultPlainLanguage,
  filterDisplayName,
  formatExposureHours,
  framingLabel,
  resolvePlainLanguage,
  uiLabel,
} from "../src/plainLanguage";

test("plain-language labels replace the spectator jargon examples", () => {
  assert.equal(uiLabel("totalIntegration", false), "Total Integration");
  assert.equal(uiLabel("totalIntegration", true), "Total exposure so far");
  assert.equal(uiLabel("integrationByFilter", true), "Exposure by color filter");
  assert.equal(uiLabel("compatibleFraming", true), "Matching telescope view");
  assert.equal(filterDisplayName("OSC", true), "Color camera");
  assert.equal(filterDisplayName("OSC", false), "OSC");
  assert.equal(filterDisplayName("Ha", true), "Hydrogen (red)");
  assert.equal(framingLabel(true, true), "Matching telescope view");
  assert.equal(framingLabel(true, false), "Compatible framing");
});

test("plain-language exposure uses minutes for short totals", () => {
  assert.equal(formatExposureHours(0.3, false), "0.3 hr");
  assert.equal(formatExposureHours(0.3, true), "18 min");
  assert.equal(formatExposureHours(1.5, true), "1 hr 30 min");
  assert.equal(formatExposureHours(2, true), "2 hr");
});

test("plain language is on by default for spectators and stays toggleable", () => {
  assert.equal(defaultPlainLanguage("spectator"), true);
  assert.equal(defaultPlainLanguage("contributor"), false);
  assert.equal(defaultPlainLanguage("host"), false);
  assert.equal(resolvePlainLanguage("spectator", null), true);
  assert.equal(resolvePlainLanguage("spectator", false), false);
  assert.equal(resolvePlainLanguage("host", true), true);
  assert.equal(resolvePlainLanguage("contributor", null), false);
});
