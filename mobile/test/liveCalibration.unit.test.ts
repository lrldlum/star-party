import assert from "node:assert/strict";
import { test } from "node:test";

import { savedPickBadges } from "../src/calibrationStatus";
import { coordinateWarningLabel, STARBOARD_SAVED_PICKS } from "../src/liveView";

test("saved picks become the Frames badge and an empty set stays Uncalibrated", () => {
  assert.deepEqual(savedPickBadges(["dark", "bias"]).map((badge) => badge.label), ["Darks", "Bias"]);
  assert.equal(savedPickBadges([])[0].label, "Uncalibrated");
  assert.equal(STARBOARD_SAVED_PICKS, "starboard-saved-picks");
});

test("a light with no coordinates is a warning chip, not a rejection", () => {
  assert.equal(coordinateWarningLabel(["coordinates_missing"]), "No coordinates - not checked against the target");
  assert.equal(coordinateWarningLabel(["different_target"]), null);
  assert.equal(coordinateWarningLabel([]), null);
});
