import test from "node:test";
import assert from "node:assert/strict";
import { manualKindsForRig, key, calibrationEndpoint, type Selection } from "../src/calibrationSelection";

test("picker targets a single rig and disables Auto after the first pick", () => {
  assert.equal(calibrationEndpoint(7), "/api/me/rigs/7/calibration");
  const rows: Selection[] = [{ kind: "flat", filter: "HA", source: "local", master: true, files: ["flat.fit"], warnings: [] }];
  assert.equal(key(" ha "), "HA");
  assert.equal(key("No filter"), "");
  assert.deepEqual(manualKindsForRig(rows), ["flat", "dark", "bias", "darkflat"]);
  assert.deepEqual(manualKindsForRig([]), []);
});
