"use strict";

// The installed app copies resources/app/overlay onto the host folder at launch.
// A committed copy of host/core/app.py went stale and put an older host back on
// the TUF. The overlay has to be produced from this checkout at build time.

const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");

const HERE = __dirname;
const REPO = path.resolve(HERE, "../../..");

test("staged overlay bytes match the current tree", (t) => {
  const { stageOverlay, OVERLAY_MAP } = require("./overlay");
  const dest = fs.mkdtempSync(path.join(os.tmpdir(), "sp-overlay-"));
  t.after(() => fs.rmSync(dest, { recursive: true, force: true }));
  const staged = stageOverlay(REPO, dest);
  const { assertChunksPresent } = require("./overlay");
  assertChunksPresent(REPO, dest);
  assert.ok(staged.length >= 4);
  const sources = OVERLAY_MAP.map((row) => row[0]);
  assert.ok(sources.includes("host/core/app.py"));
  assert.ok(sources.includes("backend/app/webapp.py"));
  assert.ok(sources.includes("backend/app/static/starboard/starboard.css"));
  assert.ok(sources.includes("backend/app/static/starboard/blend.js"));
  assert.ok(sources.includes("backend/app/static/starboard/presets.js"));
  assert.ok(sources.includes("backend/app/blend_studio.py"));
  assert.ok(sources.includes("backend/app/static/starboard/login.mp4"));
  assert.ok(sources.includes("backend/app/party_logic.py"));
  assert.ok(sources.includes("host/asiair/smb_io.py"));
  for (const [srcRel, destRel] of OVERLAY_MAP) {
    const src = fs.readFileSync(path.join(REPO, ...srcRel.split("/")));
    const out = fs.readFileSync(path.join(dest, ...destRel.split("/")));
    assert.equal(Buffer.compare(src, out), 0, srcRel);
  }
  const runtime = require("./runtime");
  const plan = runtime.overlayPlan("C:\\StarParty\\StarPartyHost-60bb9dd3cb5b", dest, OVERLAY_MAP.map((row) => row[1]));
  assert.ok(plan.length >= 4);
  assert.ok(plan.some((row) => row.rel.endsWith("host/core/app.py")));
  assert.ok(plan.some((row) => row.rel.endsWith("static/host/sky.html")));
  assert.equal(plan.some((row) => row.rel.endsWith("config.json")), false);
  assert.equal(runtime.preservedRel("app/data/spool/keep.bin"), true);
});

test("the build stages the overlay and does not ship a saved bundle hash", () => {
  const sh = fs.readFileSync(path.join(HERE, "build_installer.sh"), "utf8");
  assert.match(sh, /node overlay\.js/);
  assert.equal(sh.includes("e5fc179a47aabd4d121f6576a0458322"), false);
  const tracked = execFileSync("git", ["ls-files", "packaging/windows/desktop/overlay"], {
    cwd: REPO,
    encoding: "utf8",
  });
  assert.equal(tracked.trim(), "");
});
