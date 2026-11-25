// QA 9b3ee71 B2 (P2): Save on a new rig POSTs the rig, then uploads the photo. When the upload failed, a second Save
// used to POST again and create a second rig. The flow now keeps the rig id from the first successful save: a retry
// only re-sends what did not go through (the photo, then "make active"), and PUTs the rig only if it was edited.
export type RigSaveState = { rigId: number | null; savedSpec: string | null; photoDone: boolean; defaultDone: boolean };
export type RigSaveDeps = {
  createRig: (spec: unknown) => Promise<{ id: number }>;
  updateRig: (id: number, spec: unknown) => Promise<unknown>;
  uploadPhoto: (id: number) => Promise<unknown>;
  makeDefault: (id: number) => Promise<unknown>;
};
export type RigSaveResult = { state: RigSaveState; ok: boolean; error: string | null; failed: "rig" | "photo" | "default" | null };

export const initialRigSave = (id: number | null): RigSaveState => ({ rigId: id, savedSpec: null, photoDone: false, defaultDone: false });

export async function saveRigFlow(st: RigSaveState, spec: unknown, o: { hasPhoto: boolean; makeDefault: boolean; existing: boolean },
  deps: RigSaveDeps): Promise<RigSaveResult> {
  const state = { ...st };
  const specKey = JSON.stringify(spec);
  const msg = (e: unknown, fallback: string) => (e instanceof Error && e.message ? e.message : fallback);
  try {
    if (state.rigId == null) {
      const r = await deps.createRig(spec);
      state.rigId = Number(r.id);
      state.savedSpec = specKey;
    } else if (state.savedSpec !== specKey && (o.existing || state.savedSpec != null)) {
      await deps.updateRig(state.rigId, spec);
      state.savedSpec = specKey;
    } else if (state.savedSpec == null) {
      state.savedSpec = specKey;
    }
  } catch (e) {
    return { state, ok: false, error: msg(e, "Could not save the rig."), failed: "rig" };
  }
  if (o.hasPhoto && !state.photoDone) {
    try { await deps.uploadPhoto(state.rigId!); state.photoDone = true; } catch (e) {
      return { state, ok: false, error: `Rig saved, but the photo didn't upload: ${msg(e, "try again")}. Tap Save to retry the photo.`, failed: "photo" };
    }
  }
  if (o.makeDefault && !state.defaultDone) {
    try { await deps.makeDefault(state.rigId!); state.defaultDone = true; } catch (e) {
      return { state, ok: false, error: `Rig saved, but it couldn't be made active: ${msg(e, "try again")}.`, failed: "default" };
    }
  }
  return { state, ok: true, error: null, failed: null };
}
