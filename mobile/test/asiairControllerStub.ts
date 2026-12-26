// Test harness only. The live-room browser fixture depicts an active live room
// whose viewer already has subs and whose rig is connected, so the #104
// contribute warning does not take vertical space from the picture.
// The real controller starts at phase "idle", which would show that warning.
const state = {
  phase: "connected", wifi: null, steps: [], host: null, via: null, shares: [], error: null,
  listing: false, groups: [], listedAt: null,
  transfer: { active: false, current: null, bytes: 0, total: 0, fileIndex: 0, fileCount: 0, results: [] },
  live: { on: false, share: null, target: null, intervalSec: 10, ticks: 0, lastTickAt: null, lastError: null },
  queue: { queued: 0, uploading: 0, done: 0, failed: 0, skipped: 0, recent: [] },
  preupload: { enabled: true, skipped: 0, lastReason: null },
  partyId: null, stackId: null, stackName: null,
  pairedHost: null, drive: null, folder: null, folderChoice: null, targetName: null, partyStartMs: null, timeNotice: null,
  send: { active: false, progress: null, sent: [], error: null, errorKind: null },
  sources: [], calibration: { flat: [], dark: [], bias: [], darkflat: [] },
  job: null, progress: null, appState: "active", watch: null, upload: null,
};
export const asiair = { subscribe: () => () => {}, get: () => state, pauseWatch() {}, resumeWatch() {}, stopWatch() {}, setPreuploadGate() {}, forceSkippedUploads() {} };
export function useAsiair() { return state; }
