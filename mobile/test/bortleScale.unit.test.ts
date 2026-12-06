import assert from "node:assert/strict";
import { test } from "node:test";
import { bortleFromSqm, publicBortle, sourceLabel } from "../src/bortleScale";

test("SQM boundaries belong to the darker class", () => {
  assert.equal(bortleFromSqm(21.99), 1);
  assert.equal(bortleFromSqm(21.69), 3);
  assert.equal(bortleFromSqm(21.25), 4);
  assert.equal(bortleFromSqm(20.85), 5);
  assert.equal(bortleFromSqm(18.37), 9);
  assert.equal(bortleFromSqm(15.9), null);
  assert.equal(bortleFromSqm(22.51), null);
});

test("a party chip is the class and the source, never a coordinate", () => {
  assert.deepEqual(publicBortle({ bortle: 4, source: "estimated" }), { bortle: 4, source: "estimated" });
  assert.equal(sourceLabel("sqm"), "SQM measured");
  assert.equal(sourceLabel("manual"), "Manual");
  assert.equal(publicBortle({ bortle: null }), null);
});
