import assert from "node:assert/strict";
import { test } from "node:test";
import { partyTitle, sortParties, targetHints } from "../src/partyUtils";

test("party title prefers the target, then says voting", () => {
  assert.equal(partyTitle({ id: 3, status: "live", target: { name: "M45 · Pleiades", ra: 56.85, dec: 24.1 } }), "M45 · Pleiades");
  assert.equal(partyTitle({ id: 4, status: "voting", target: null }), "Voting on a target");
  assert.equal(partyTitle({ id: 5, status: "live", target: null }), "Party 5");
});

test("parties you are in come first, then newest", () => {
  const list = [{ id: 1, is_member: false }, { id: 3, is_member: true }, { id: 7, is_member: false }, { id: 2, is_member: true }] as any;
  assert.deepEqual(sortParties(list).map((p: any) => p.id), [3, 2, 7, 1]);
});

test("target hints: FITS OBJECT header and folder, newest session first, plan folders flagged", () => {
  const groups = [
    { target: "M45", newest: 10, subs: [{ root: "Autorun/Light", meta: {} }] },
    { target: "NGC7000", newest: 20, subs: [{ root: "Plan/Light", meta: { object: "NGC 7000" } }] },
    { target: "Unsorted", newest: 5, subs: [{ root: "Autorun/Light", meta: {} }] },
    { target: "M45", newest: 1, subs: [{ root: "Autorun/Light", meta: {} }] },
  ];
  assert.deepEqual(targetHints(groups), [
    { object: "NGC 7000", plan: "NGC7000", folder: undefined },
    { object: undefined, plan: undefined, folder: "M45" },
  ]);
});
