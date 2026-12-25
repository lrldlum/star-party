import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { isFramingLockChat, stickChatAlign, visibleChatBody } from "../src/chatDisplay";
import { systemRow } from "../src/chatSync";
import { humanRejectReason, lastRejectLine, rejectionsByMember } from "../src/rejectReasons";
import { ADD_CALIBRATION_FRAMES, UNCALIBRATED_BADGE, UNCALIBRATED_EXPLAIN, showsUncalibratedBadge } from "../src/uncalibratedCopy";
import { UPLOAD_PAUSE_BANNER, queuedSubCount, shouldKeepAwake, uploadPauseBanner } from "../src/uploadPause";
import { dashboardState } from "../src/dashboardModel";

const HERE = path.dirname(new URL(import.meta.url).pathname);
const FRAMING = "Framing lock v1 (suggested settings, not a command): NGC 2244 · RA 97.900° Dec +4.900° · rotation 0.0°. The ASIAIR stays read-only.";

test("framing-lock chat keeps the full announcement instead of the rotation tail", () => {
  assert.equal(visibleChatBody(FRAMING), FRAMING);
  assert.equal(isFramingLockChat(FRAMING), true);
  assert.equal(systemRow(FRAMING).rest, FRAMING);
  assert.equal(systemRow(FRAMING).rest.startsWith("Framing lock v1"), true);
  assert.notEqual(systemRow(FRAMING).rest, "rotation 0.0°. The ASIAIR stays read-only.");
});

test("a last chat row taller than the feed stays pinned to its first line", () => {
  assert.equal(stickChatAlign(120, 40), "last-start");
  assert.equal(stickChatAlign(40, 180), "end");
  const chat = fs.readFileSync(path.join(HERE, "../src/PartyChat.tsx"), "utf8");
  const dash = fs.readFileSync(path.join(HERE, "../src/starboard/LiveDashboard.tsx"), "utf8");
  const live = fs.readFileSync(path.join(HERE, "../src/StarboardLive.tsx"), "utf8");
  assert.match(chat, /stickChatAlign/);
  assert.match(chat, /visibleChatBody/);
  assert.match(dash, /scrollChatList/);
  assert.match(live, /scrollChatList/);
  const immersive = fs.readFileSync(path.join(HERE, "../src/PhoneImmersive.tsx"), "utf8");
  assert.match(immersive, /minHeight: 280/);
});

test("rejection reasons are human-readable on the dashboard and frames list", () => {
  assert.equal(humanRejectReason("trailed or elongated stars (eccentricity 0.72)"), "trailed stars");
  assert.equal(humanRejectReason("too few stars (4)"), "too few stars");
  assert.equal(humanRejectReason("this frame is of a different target"), "different target");
  assert.equal(humanRejectReason("coordinates_missing"), "no coordinates");
  const rows = [
    { name: "North pier", file: "a.fits", reason: "trailed stars" },
    { name: "South pier", file: "b.fits", reason: "too few stars (4)" },
  ];
  assert.equal(lastRejectLine(rows), "South pier: too few stars");
  assert.deepEqual(rejectionsByMember(rows).map((group) => group.name), ["North pier", "South pier"]);
  const view = dashboardState({
    live: true,
    party: { name: "Orion", target: "NGC 2244", live: true },
    array: [{ member_id: "1", name: "North pier", status: "imaging" }],
    members: [{ member_id: "1", frames_accepted: 4, frames_rejected: 2 }],
    totals: { frames_accepted: 4, frames_rejected: 2, frames_received: 6, integration_hours: 1 },
    rejections: rows,
  }, "host");
  assert.equal(view.lastRejectReason, "South pier: too few stars");
  assert.equal(view.rejections.length, 2);
  const dash = fs.readFileSync(path.join(HERE, "../src/starboard/LiveDashboard.tsx"), "utf8");
  const phone = fs.readFileSync(path.join(HERE, "../src/DashboardPanel.tsx"), "utf8");
  const frames = fs.readFileSync(path.join(HERE, "../src/StarboardLive.tsx"), "utf8");
  const immersive = fs.readFileSync(path.join(HERE, "../src/PhoneImmersive.tsx"), "utf8");
  assert.match(dash, /last-reject-reason/);
  assert.match(phone, /last-reject-reason/);
  assert.match(frames, /rejected-frames/);
  assert.match(immersive, /RejectedFramesList/);
});

test("Uncalibrated badge copy opens manual Add calibration frames", () => {
  assert.equal(UNCALIBRATED_BADGE, "⚠ Uncalibrated");
  assert.equal(UNCALIBRATED_EXPLAIN, "Your subs are stacked without flats/darks");
  assert.equal(ADD_CALIBRATION_FRAMES, "Add calibration frames");
  assert.equal(showsUncalibratedBadge(["Uncalibrated"]), true);
  assert.equal(showsUncalibratedBadge(["Flats", "Darks"]), false);
  const live = fs.readFileSync(path.join(HERE, "../src/StarboardLive.tsx"), "utf8");
  const room = fs.readFileSync(path.join(HERE, "../app/party/[id].tsx"), "utf8");
  const help = fs.readFileSync(path.join(HERE, "../src/UncalibratedHelp.tsx"), "utf8");
  assert.match(live, /uncalibrated-badge/);
  assert.match(live, /ADD_CALIBRATION_FRAMES/);
  assert.match(room, /UncalibratedHelp/);
  assert.match(help, /UNCALIBRATED_EXPLAIN/);
  assert.equal(live.includes("synthetic flat"), false);
  assert.equal(help.includes("synthetic"), false);
});

test("iPhone upload-pause banner counts queued subs and keeps the screen awake", () => {
  assert.equal(UPLOAD_PAUSE_BANNER, "Keep Star Party open. Locking the phone or switching apps pauses uploads; it resumes when you return.");
  assert.equal(queuedSubCount({ pending: 3, queued: 1 }), 3);
  const banner = uploadPauseBanner({ watching: true, uploading: false, queued: 2 });
  assert.equal(banner.visible, true);
  assert.equal(banner.queuedLine, "2 subs queued");
  assert.equal(uploadPauseBanner({ watching: true, desktop: true }).visible, false);
  assert.equal(shouldKeepAwake({ uploading: true, enabled: true }), true);
  assert.equal(shouldKeepAwake({ watching: true, enabled: false }), false);
  const layout = fs.readFileSync(path.join(HERE, "../app/_layout.tsx"), "utf8");
  const bannerSrc = fs.readFileSync(path.join(HERE, "../src/UploadPauseBanner.tsx"), "utf8");
  assert.match(layout, /UploadPauseBanner/);
  assert.match(layout, /UploadKeepAwake/);
  assert.match(bannerSrc, /expo-keep-awake/);
  assert.match(bannerSrc, /UPLOAD_PAUSE_BANNER|banner\.text/);
});
