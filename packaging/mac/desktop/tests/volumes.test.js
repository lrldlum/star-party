"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");
const volumes = require("../volumes");

test("mount table marks SMB shares", () => {
  const rows = volumes.parseMountTable(
    "//guest@asiair/EMMC%20Images on /Volumes/EMMC Images (smbfs, nodev)\n" +
    "/dev/disk4s1 on /Volumes/ASIAIR (exfat, local)\n",
  );
  assert.equal(rows[0].smb, true);
  assert.equal(rows[1].smb, false);
  assert.equal(rows[1].mount, "/Volumes/ASIAIR");
});

test("smbutil share names skip IPC$", () => {
  const names = volumes.parseSmbutilShares(
    "Share Type Comments\n----\nEMMC Images Disk\nUdisk Images Disk\nIPC$ Pipe\n2 shares listed\n",
  );
  assert.deepEqual(names, ["EMMC Images", "Udisk Images"]);
});

test("a mounted ASIAIR volume is discovered under the volumes root", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "sp-vol-"));
  const asiair = path.join(root, "ASIAIR");
  fs.mkdirSync(path.join(asiair, "Autorun", "Light"), { recursive: true });
  fs.mkdirSync(path.join(root, "Vacation"));
  const found = volumes.listMountedVolumes(root);
  assert.equal(found.some((row) => row.name === "ASIAIR" && row.asiair), true);
  assert.equal(found.some((row) => row.name === "Vacation" && row.asiair), false);
});
