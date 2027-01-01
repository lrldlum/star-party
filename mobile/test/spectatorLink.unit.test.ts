import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {
  SPECTATOR_COPY, SPECTATOR_REVOKE, SPECTATOR_SHARE, spectatorActionLabel,
  spectatorPayloadIsPublic, spectatorShareMessage, spectatorWatchUrl,
} from "../src/spectatorLink";

const HERE = path.dirname(new URL(import.meta.url).pathname);

test("spectator watch URLs stay on the party server and never invent a host", () => {
  assert.equal(spectatorWatchUrl("https://party.example:8741/", "sps_abc"), "https://party.example:8741/watch/sps_abc");
  assert.equal(spectatorActionLabel("desktop"), SPECTATOR_COPY);
  assert.equal(spectatorActionLabel("mobile"), SPECTATOR_SHARE);
  assert.match(spectatorShareMessage("Backyard Night", "https://party.example/watch/sps_abc"), /Backyard Night/);
  assert.equal(SPECTATOR_REVOKE, "Revoke Spectator Link");
});

test("public spectator payloads reject coordinates, emails, and stack ids", () => {
  assert.equal(spectatorPayloadIsPublic({
    target_name: "M42", frame_count: 3, contributors: [{ name: "Amy", rig: "RedCat" }],
  }), true);
  assert.equal(spectatorPayloadIsPublic({ latitude: 12.34, longitude: -56.78 }), false);
  assert.equal(spectatorPayloadIsPublic({ email: "host@example.com" }), false);
  assert.equal(spectatorPayloadIsPublic({ stack_id: "abc123" }), false);
});

test("Windows live more-menu and phone tools sheet expose the spectator link actions", () => {
  const live = fs.readFileSync(path.join(HERE, "../src/StarboardLive.tsx"), "utf8");
  const room = fs.readFileSync(path.join(HERE, "../app/party/[id].tsx"), "utf8");
  const page = fs.readFileSync(path.join(HERE, "../../backend/app/templates/spectator.html"), "utf8");
  assert.match(live, /SPECTATOR_COPY/);
  assert.match(live, /data-testid="spectator-copy"/);
  assert.match(live, /data-testid="spectator-revoke"/);
  assert.match(live, /\/spectator-link/);
  assert.match(room, /SPECTATOR_SHARE/);
  assert.match(room, /testID="spectator-share"/);
  assert.match(room, /testID="spectator-revoke"/);
  assert.match(page, /Read-only live view/);
  assert.match(page, /Total integration/);
  assert.match(page, /Contributors/);
  assert.match(page, /Red-Light Mode/);
  assert.match(page, /Target facts/);
  assert.match(live, /Walk-up QR|WALKUP_QR_LABEL/);
  assert.equal(page.includes("Upload from ASIAIR"), false);
  assert.equal(page.includes("latitude"), false);
});
