import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { MASTER_KIND_LABEL, sortMasters } from "../src/calibrationStatus";
import {
  buildButtonLabel,
  canBuildFinalMasters,
  isFinalMasterKind,
  jobStatusLabel,
  masterTitle,
} from "../src/finalMasters";

const HERE = path.dirname(new URL(import.meta.url).pathname);

test("Build final masters is host-only and only after the party is closed", () => {
  assert.equal(canBuildFinalMasters({ status: "live", is_host: true }), false);
  assert.equal(canBuildFinalMasters({ status: "closed", is_host: false }), false);
  assert.equal(canBuildFinalMasters({ status: "closed", is_host: true }), true);
  assert.equal(canBuildFinalMasters({ state: "ended", is_host: true }), true);
});

test("final master job labels cover queued, running, completed, and failed", () => {
  assert.equal(jobStatusLabel({ state: "queued" }), "Queued");
  assert.match(jobStatusLabel({ state: "running", message: "Building wide master" }), /wide/);
  assert.equal(jobStatusLabel({ state: "completed" }), "Final masters ready");
  assert.equal(jobStatusLabel({ state: "failed", error: "Missing retained raw FITS" }), "Missing retained raw FITS");
  assert.equal(buildButtonLabel({ state: "idle" }), "Build final masters");
  assert.equal(buildButtonLabel({ state: "running" }), "Building final masters…");
});

test("Library lists wide and detail masters ahead of calibration masters", () => {
  assert.equal(MASTER_KIND_LABEL.wide, "Wide master");
  assert.equal(MASTER_KIND_LABEL.detail, "Detail master");
  assert.equal(masterTitle("wide"), "Wide master");
  assert.equal(isFinalMasterKind("wide"), true);
  assert.equal(isFinalMasterKind("flat"), false);
  const rows = [
    { kind: "flat", stack_id: "s1", rig: "asiair" },
    { kind: "detail", stack_id: "s1", rig: "final" },
    { kind: "wide", stack_id: "s1", rig: "final" },
  ];
  assert.deepEqual(sortMasters(rows).map((row) => row.kind), ["wide", "detail", "flat"]);
});

test("desktop and phone Library render wide/detail masters with download actions", () => {
  const desktop = fs.readFileSync(path.join(HERE, "../src/StarboardLibrary.tsx"), "utf8");
  const phone = fs.readFileSync(path.join(HERE, "../app/library.tsx"), "utf8");
  const live = fs.readFileSync(path.join(HERE, "../src/StarboardLive.tsx"), "utf8");
  const lifecycle = fs.readFileSync(path.join(HERE, "../src/PartyLifecycle.tsx"), "utf8");
  assert.match(desktop, /lib-master-\$\{row.kind\}-downloads/);
  assert.match(desktop, /FITS/);
  assert.match(desktop, /TIFF/);
  assert.match(desktop, /PNG/);
  assert.match(desktop, /JPEG/);
  assert.match(phone, /isFinalMasterKind/);
  assert.match(phone, /FINAL_DOWNLOADS/);
  assert.match(live, /StarboardFinalMasters/);
  assert.match(live, /build-final-masters|StarboardFinalMasters/);
  assert.match(lifecycle, /FinalMastersPanel/);
  const panel = fs.readFileSync(path.join(HERE, "../src/StarboardFinalMasters.tsx"), "utf8");
  assert.match(panel, /Build final masters|buildButtonLabel/);
  assert.match(panel, /data-testid="build-final-masters"/);
  assert.match(panel, /final-masters-status/);
});
