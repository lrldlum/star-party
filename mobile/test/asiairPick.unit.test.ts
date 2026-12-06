import assert from "node:assert/strict";
import { test } from "node:test";
import { applySession, framesAfterStart, frameKey, matchTargets, pickDrive, presentDrives, sameTarget, type FrameLike } from "../src/asiair/sessionPick";

const light = (over: Partial<FrameLike> & { name: string; share: string; target: string }): FrameLike => ({
  size: 100, mtime: 0, ...over,
});

test("drive: newest share is chosen, a saved share stays", () => {
  const shares = [
    { name: "EMMC Images", newest: 1_000 },
    { name: "Udisk Images", newest: 5_000 },
    { name: "SD Images", newest: 2_000 },
  ];
  assert.equal(pickDrive(shares, null), "Udisk Images");
  assert.equal(pickDrive(shares, "EMMC Images"), "EMMC Images");
  assert.equal(pickDrive(shares, "gone"), "Udisk Images");
});

test("present drives hide a share that is not plugged in", () => {
  const drives = presentDrives(["EMMC Images", "Udisk Images", "Samba"]);
  assert.deepEqual(drives.map((d) => d.id), ["onboard", "usb"]);
  assert.deepEqual(presentDrives(["SD Images"]).map((d) => d.label), ["SD"]);
  assert.deepEqual(presentDrives(["Images"]), []);
});

test("alias: IC342 matches Caldwell 5, M31 matches NGC224 and Andromeda", () => {
  assert.equal(sameTarget("IC 342", "ic342"), true);
  assert.equal(sameTarget("Caldwell 5", "IC342"), true);
  assert.equal(sameTarget("M31", "NGC 224"), true);
  assert.equal(sameTarget("Andromeda Galaxy", "M31"), true);
  assert.equal(sameTarget("M42", "IC342"), false);
  assert.deepEqual(matchTargets(["IC342", "M31", "Caldwell 5"], "C5"), ["IC342", "Caldwell 5"]);
});

test("old frames are excluded; name+size+date dedupes a reconnect", () => {
  const partyStart = Date.parse("2026-12-04T22:00:00");
  const frames: FrameLike[] = [
    light({ name: "Light_old_20261203-210000_0001.fit", share: "EMMC Images", target: "IC342", mtime: partyStart - 86_400_000 }),
    light({ name: "Light_IC342_30.0s_Bin1_gain100_20261204-230000_0002.fit", share: "EMMC Images", target: "Caldwell 5", size: 50, mtime: partyStart - 1000 }),
    light({ name: "Light_other.fit", share: "Udisk Images", target: "M31", mtime: partyStart + 5000, dateObs: "2026-12-03T01:00:00" }),
    light({ name: "Light_new.fit", share: "EMMC Images", target: "IC342", size: 80, mtime: partyStart + 10_000 }),
  ];
  const first = applySession(frames, ["EMMC Images", "Udisk Images"], {
    savedDrive: null, savedFolder: null, target: "IC342", partyStart, seen: new Set(),
  });
  assert.equal(first.drive, "EMMC Images");
  assert.equal(first.folderChoice, null);
  assert.deepEqual(first.subs.map((s) => s.name), [
    "Light_IC342_30.0s_Bin1_gain100_20261204-230000_0002.fit",
    "Light_new.fit",
  ]);
  const seen = new Set(first.subs.map((s) => frameKey(s)));
  const again = framesAfterStart(first.subs, partyStart, seen);
  assert.deepEqual(again, []);
});
