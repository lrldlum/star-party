// QA 9b3ee71 B2: two Save taps after a photo-upload failure leave ONE rig, and the retry only re-sends the photo.
import { test } from "node:test";
import assert from "node:assert/strict";
import { initialRigSave, saveRigFlow, type RigSaveDeps } from "../src/rigSave";

function fakeServer(photoFailures: number) {
  const rigs: { id: number; spec: unknown }[] = [];
  const calls: string[] = [];
  let fails = photoFailures;
  const deps: RigSaveDeps = {
    createRig: async (spec) => { calls.push("POST rig"); const r = { id: 100 + rigs.length, spec }; rigs.push(r); return { id: r.id }; },
    updateRig: async (id, spec) => { calls.push(`PUT rig ${id}`); rigs.find((r) => r.id === id)!.spec = spec; },
    uploadPhoto: async (id) => { calls.push(`POST photo ${id}`); if (fails-- > 0) throw new Error("Not Found"); },
    makeDefault: async (id) => { calls.push(`POST default ${id}`); },
  };
  return { rigs, calls, deps };
}

test("two Save taps after a photo failure leave one rig; the retry re-uploads only the photo", async () => {
  const srv = fakeServer(1);
  const spec = { name: "Backyard EAA" };
  const o = { hasPhoto: true, makeDefault: true, existing: false };
  const first = await saveRigFlow(initialRigSave(null), spec, o, srv.deps);
  assert.equal(first.ok, false);
  assert.equal(first.failed, "photo");
  assert.match(first.error!, /Rig saved, but the photo didn't upload: Not Found/);
  const second = await saveRigFlow(first.state, spec, o, srv.deps);
  assert.equal(second.ok, true);
  assert.equal(srv.rigs.length, 1);
  assert.deepEqual(srv.calls, ["POST rig", "POST photo 100", "POST photo 100", "POST default 100"]);
});

test("an edit between the failure and the retry updates the same rig (PUT), never a new one", async () => {
  const srv = fakeServer(1);
  const o = { hasPhoto: true, makeDefault: false, existing: false };
  const first = await saveRigFlow(initialRigSave(null), { name: "A" }, o, srv.deps);
  const second = await saveRigFlow(first.state, { name: "B" }, o, srv.deps);
  assert.equal(second.ok, true);
  assert.equal(srv.rigs.length, 1);
  assert.deepEqual(srv.calls, ["POST rig", "POST photo 100", "PUT rig 100", "POST photo 100"]);
});

test("editing an existing rig PUTs it", async () => {
  const srv = fakeServer(0);
  srv.rigs.push({ id: 7, spec: {} });
  const r = await saveRigFlow(initialRigSave(7), { name: "X" }, { hasPhoto: false, makeDefault: false, existing: true }, srv.deps);
  assert.equal(r.ok, true);
  assert.deepEqual(srv.calls, ["PUT rig 7"]);
});
