import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { CHAT_MIN_WITH_KEYBOARD, computeLiveStageLayout, desktopPhoneSize, formatLiveMeta, FRAMES_FILL_LAYOUT, framesWindowSize, frameStageHeight, guestWatchLine, liveMetaParts, membersLabel, NO_INSETS, pinchCenterInBox, resolveIsLandscape } from "../src/liveLayout";

const ROOT = path.resolve(__dirname, "..");

test("portrait layout puts target image on top and chat underneath (390x844 and SE 375x667)", () => {
  const p = computeLiveStageLayout(390, 844, { top: 47, bottom: 34, left: 0, right: 0 });
  assert.equal(p.isLandscape, false);
  assert.equal(p.direction, "column");
  assert.equal(p.imageWidth, 390);
  assert.equal(p.chatWidth, 390);
  assert.equal(p.imageHeight, 456, "54 % of the window on tall phones");
  assert.equal(p.bottomPad, 34);
  const se = computeLiveStageLayout(375, 667);
  assert.equal(se.imageHeight, 317, "47.5 % on short phones so chat keeps room");
  assert.ok(667 - se.imageHeight >= 340);
});

test("landscape layout puts target image on left and live chat panel on right, inside the safe area", () => {
  const l = computeLiveStageLayout(844, 390, { top: 0, bottom: 21, left: 59, right: 59 });
  assert.equal(l.isLandscape, true);
  assert.equal(l.direction, "row");
  assert.equal(l.imageHeight, 390);
  assert.equal(l.imageWidth + l.chatWidth, 844);
  assert.equal(l.chatWidth, 320);
  assert.equal(l.chatPadR, 59, "chat content clears the right notch inset");
  assert.equal(l.hudPadL, 59, "HUD clears the left notch inset");
  const pad = computeLiveStageLayout(1180, 760);
  assert.equal(pad.chatWidth, 380, "iPad caps the sidebar");
  assert.equal(pad.imageWidth, 800);
  const collapsed = computeLiveStageLayout(844, 390, NO_INSETS, { chatCollapsed: true });
  assert.equal(collapsed.chatWidth, 0);
  assert.equal(collapsed.imageWidth, 844);
});

test("desktop Live View uses the phone column, so a 1280x800 window stays portrait and keeps the chat", () => {
  const wide = desktopPhoneSize(1280, 800, false);
  assert.deepEqual(wide, { width: 1280, height: 800 });
  const phone = desktopPhoneSize(1280, 800, true);
  assert.deepEqual(phone, { width: 390, height: 800 });
  assert.equal(resolveIsLandscape(phone.width, phone.height), false);
  const lay = computeLiveStageLayout(phone.width, phone.height);
  assert.equal(lay.isLandscape, false);
  assert.equal(lay.direction, "column");
  assert.equal(lay.imageWidth, 390);
  assert.equal(lay.chatWidth, 390);
  assert.equal(lay.imageHeight, 432, "54% of the column, the phone's fixed picture height");
  assert.ok(phone.height - lay.imageHeight >= 340, "chat, calibration row and composer stay on screen");
});

test("frames tab at 1024 px fills the window and reflows image and chat", () => {
  assert.equal(FRAMES_FILL_LAYOUT, "live-layout-frames-fill-window");
  const size = framesWindowSize(1024, 640);
  assert.deepEqual(size, { width: 1024, height: 640 });
  const lay = computeLiveStageLayout(size.width, size.height);
  assert.equal(lay.isLandscape, true);
  assert.equal(lay.imageWidth + lay.chatWidth, 1024);
  assert.ok(lay.imageWidth > 390);
  assert.ok(lay.chatWidth > 0);
});

test("P2-M1: orientation comes from the window, never the stage", () => {
  // the stage (image box) is wider than tall in portrait; only the window decides
  assert.equal(resolveIsLandscape(390, 844), false);
  assert.equal(resolveIsLandscape(844, 390), true);
  assert.equal(resolveIsLandscape(375, 667), false);
});

for (const [W, H, kb] of [[390, 844, 336], [375, 667, 260]] as const) {
  test(`P2-M1: ${W}x${H} portrait stays portrait with the keyboard open (iOS overlay and resize-style keyboards)`, () => {
    const prev = { isLandscape: false, width: W };
    // iOS: window unchanged, keyboard overlays
    assert.equal(resolveIsLandscape(W, H, true, prev), false);
    // Android adjustResize / mobile web: visible height shrinks, even below the width
    assert.equal(resolveIsLandscape(W, H - kb, true, prev), false);
    assert.equal(resolveIsLandscape(W, Math.round(W * 0.7), true, prev), false, "a very short visible area must not flip to side-by-side");
    const lay = computeLiveStageLayout(W, H, NO_INSETS, { keyboardOpen: true, keyboardHeight: kb, isLandscape: false });
    assert.equal(lay.isLandscape, false);
    assert.equal(lay.direction, "column");
    assert.ok(lay.imageHeight >= 80, "image stays visible");
    assert.ok(H - kb - lay.imageHeight >= CHAT_MIN_WITH_KEYBOARD, `chat + composer + Send stay visible: ${H - kb - lay.imageHeight}`);
    // keyboard closed again -> normal portrait
    assert.equal(resolveIsLandscape(W, H, false, prev), false);
  });
}

test("P2-M1: a real rotation (width changes) is honoured even while the keyboard is open", () => {
  assert.equal(resolveIsLandscape(844, 390, true, { isLandscape: false, width: 390 }), true);
});

test("pinchCenterInBox maps page coordinates relative to the image container center", () => {
  // Portrait top box at (0, 90), size 390x280 -> center at (195, 230)
  assert.deepEqual(pinchCenterInBox(195, 230, 0, 90, 390, 280), { cx: 0, cy: 0 });
  assert.deepEqual(pinchCenterInBox(245, 190, 0, 90, 390, 280), { cx: 50, cy: -40 });
  // Landscape left box at (44, 42), size 500x340 -> center at (294, 212)
  assert.deepEqual(pinchCenterInBox(294, 212, 44, 42, 500, 340), { cx: 0, cy: 0 });
});

test("formatLiveMeta produces the compact v5 title-pill status (members live in the chat header, not here)", () => {
  assert.equal(formatLiveMeta({ status: "live", accepted: 15, totalExposureSec: 3600, memberCount: 1 }), "LIVE · 15 subs · 1.0 h total");
  assert.equal(formatLiveMeta({ status: "live", accepted: 1, totalExposureSec: 240, memberCount: 3 }), "LIVE · 1 sub · 4 min total");
  assert.equal(formatLiveMeta({ status: "ended", accepted: 97, totalExposureSec: 388 * 60 }), "97 subs · 6.5 h total");
  assert.deepEqual(liveMetaParts({ accepted: 0 }), ["0 subs"]);
  assert.equal(membersLabel(1), "1 member");
  assert.equal(membersLabel(4), "4 members");
});

test("app.json locks landscape-only and party/[id] renders zoomable stream + chat simultaneously", () => {
  const appJson = JSON.parse(fs.readFileSync(path.join(ROOT, "app.json"), "utf8"));
  assert.equal(appJson.expo.orientation, "default", "app.json must allow portrait Connect and landscape stacking");
  assert.deepEqual(appJson.expo.ios.infoPlist.UISupportedInterfaceOrientations, [
    "UIInterfaceOrientationPortrait",
    "UIInterfaceOrientationLandscapeLeft",
    "UIInterfaceOrientationLandscapeRight",
  ]);
  assert.equal(appJson.expo.android.screenOrientation, "default");

  const room = fs.readFileSync(path.join(ROOT, "app/party/[id].tsx"), "utf8");
  assert.match(room, /<ZoomableLiveImage\b/);
  assert.match(room, /<PartyChat\b[\s\S]*variant="stream"/);
  assert.match(room, /computeLiveStageLayout\(/);
  assert.doesNotMatch(room, /testID="tab-chat"/, "chat must sit alongside/below live image, not hidden behind a separate tab");
});

test("v5 polish: Tools sheet date is short (Tue 24 Nov) and the docked reconnect pill copy is short", async () => {
  const { shortNightLabel } = await import("../src/liveLayout");
  assert.equal(shortNightLabel("Tuesday 24 November"), "Tue 24 Nov");
  assert.equal(shortNightLabel("Saturday 21 November"), "Sat 21 Nov");
  assert.equal(shortNightLabel("Wednesday 3 May"), "Wed 3 May");
  assert.equal(shortNightLabel(null), "");
  const room = fs.readFileSync(path.join(ROOT, "app/party/[id].tsx"), "utf8");
  assert.match(room, /numberOfLines=\{1\}>\{RECONNECTING_SHORT\}</);
  assert.match(room, /shortNightLabel\(party\.night_label\)/);
  const banner = fs.readFileSync(path.join(ROOT, "src/ReconnectBanner.tsx"), "utf8");
  assert.match(banner, /RECONNECTING_SHORT = "Reconnecting…"/);
});

test("a phone guest gets a taller picture and a plain live line", () => {
  const hero = computeLiveStageLayout(390, 844, NO_INSETS, { watch: true });
  assert.equal(hero.imageHeight, Math.round(844 * 0.78));
  assert.equal(guestWatchLine(1, 10), "Live · 1 sub · updated 10 s ago");
  assert.equal(guestWatchLine(3, 155), "Live · 3 subs · updated 3 min ago");
  assert.equal(guestWatchLine(3, 3700), "Live · 3 subs · updated 1 h ago");
  assert.equal(guestWatchLine(7, null), "Live · 7 subs");
  assert.equal(guestWatchLine(0, 56), "Live · waiting for the first sub");
  const room = fs.readFileSync(path.join(ROOT, "app/party/[id].tsx"), "utf8");
  assert.match(room, /phoneGuest \? null/);
  assert.match(room, /statusLine=\{watchLine\}/);
  assert.match(room, /api\("\/api\/me"\)/);
  assert.match(room, /inviteTurnedOff\(meDetail\)/);
  assert.match(room, /hideSignIn=\{inviteOff\}/);
  assert.doesNotMatch(room, /blockedMessage=\{inviteOff/);
  assert.doesNotMatch(room, /Watching live · the stack updates/);
  const stage = fs.readFileSync(path.join(ROOT, "src/ZoomableLiveImage.tsx"), "utf8");
  assert.match(stage, /fit \? fitSize/);
  assert.match(stage, /width: "100%"/);
  assert.match(stage, /contain/);
  const fitted = frameStageHeight(390, 900 / 640);
  assert.equal(fitted, 277);
  assert.ok(fitted < Math.round(844 * 0.78));
  assert.match(room, /frameStageHeight\(/);
  assert.match(room, /topInset=\{topInset\}/);
  assert.match(stage, /top: inset \+ \(stageH - cover\.h\) \/ 2/);
  const chat = fs.readFileSync(path.join(ROOT, "src/PartyChat.tsx"), "utf8");
  assert.match(chat, /if \(!isMember \|\| hideSignIn\) return/);
});
