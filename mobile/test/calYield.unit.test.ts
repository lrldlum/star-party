// QA ec77050 P2-5: a light the live watch finds mid-calibration goes ahead of the calibration copy in hand
// (which stops, keeps its .part and resumes right after), not after it and every remaining flat/dark/bias.
import { test } from "node:test";
import assert from "node:assert/strict";
import { copyCalibrationYielding } from "../src/asiair/pipeline";

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

test("the calibration copy in hand gives way to a new light, then resumes from its .part", async () => {
  const log: string[] = [];
  const part: Record<string, number> = {};
  let yieldFlag = false;
  let watchBusy: Promise<void> | null = null;
  let current: Promise<any> | null = null;
  const SIZE = 10; // pieces per file
  const copy = async (name: string) => { // resumable copy, honours the yield signal between pieces
    let have = part[name] ?? 0;
    if (have) log.push(`resume ${name}@${have}`);
    while (have < SIZE) {
      if (yieldFlag && name.startsWith("Flat")) { part[name] = have; log.push(`yield ${name}@${have}`); return [{ outcome: "aborted" }]; }
      await sleep(5); have++;
    }
    part[name] = have; log.push(`done ${name}`);
    return [{ outcome: have === SIZE ? "downloaded" : "error" }];
  };
  const cal = ["Flat_1", "Flat_2", "Flat_3"];
  const job = copyCalibrationYielding(cal, {
    copyOne: copy, beforeEach: async () => { if (watchBusy) await watchBusy; }, stopped: () => false, onCopy: (p) => { current = p; },
  });
  // the watch finds Light_9 while Flat_2 is being copied
  while (!log.includes("done Flat_1")) await sleep(2);
  await sleep(20);
  watchBusy = (async () => {
    yieldFlag = true;
    if (current) await current;
    yieldFlag = false;
    await copy("Light_9");
  })();
  await watchBusy; watchBusy = null;
  const results = await job;
  assert.deepEqual(log.filter((l) => !l.startsWith("resume")).map((l) => l.split("@")[0]),
    ["done Flat_1", "yield Flat_2", "done Light_9", "done Flat_2", "done Flat_3"]);
  const resumed = log.find((l) => l.startsWith("resume Flat_2@"));
  assert.ok(resumed && Number(resumed.split("@")[1]) > 0, "Flat_2 resumed from its .part, not from zero");
  assert.equal(results.length, 3);
  assert.ok(results.every((r) => r.outcome === "downloaded"));
});

test("a real Stop is not mistaken for a hand-over", async () => {
  let stopped = false;
  const done: string[] = [];
  const r = await copyCalibrationYielding(["Dark_1", "Dark_2"], {
    copyOne: async (f) => { stopped = true; done.push(f); return [{ outcome: "aborted" }]; },
    beforeEach: async () => {}, stopped: () => stopped,
  });
  assert.deepEqual(done, ["Dark_1"]);
  assert.deepEqual(r, [{ outcome: "aborted" }]);
});
