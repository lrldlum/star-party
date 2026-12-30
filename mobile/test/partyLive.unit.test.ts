// Unit tests: party names (prefill, trim, 60 max, invites/party numbers), library grouping, fullscreen zoom maths.
import { test } from "node:test";
import assert from "node:assert/strict";
import { cleanName, defaultPartyName, displayName, inviteText, nameError, NAME_MAX, partyNumber } from "../src/partyName";
import { dayLabel, duration, groupByDay } from "../src/libraryUtils";
import { clampPan, clampScale, doubleTap, fitSize, fullIsCurrent, pinch, sensorRatio, shouldClose, wantsFullRes, zoomLabel } from "../src/zoom";
import { ingestPrompt, partyAfterLifecycle, partyTitle, showLivePill } from "../src/partyUtils";

test("party name: prefilled target · date, trimmed, max 60, cleared -> asks for a name", () => {
  assert.equal(defaultPartyName("M45", new Date(2026, 10, 21)), "M45 · 21 Nov");
  assert.equal(cleanName("  Driveway   Ha  night "), "Driveway Ha night");
  assert.equal(cleanName("x".repeat(90)).length, NAME_MAX);
  assert.equal(nameError("   "), "Give your party a name");
  assert.equal(nameError("Ha night"), null);
  assert.ok(defaultPartyName("A".repeat(80)).length <= NAME_MAX);
});

test("the Live pill follows party status after an idle reopen, even with no frames", () => {
  const closed = { status: "closed", state: "ended", close_reason: "inactivity", stack: null };
  assert.equal(showLivePill(closed), false);
  const reopened = partyAfterLifecycle(closed, { status: "live", state: "active", close_reason: null, closed_at: null, stack: null });
  assert.equal(reopened?.status, "live");
  assert.equal(showLivePill(reopened), true);
  assert.equal(showLivePill({ status: "open", state: "active" }), true);
  assert.equal(showLivePill({ status: "voting", state: "active" }), false);
  const hostWindow = partyAfterLifecycle(
    { status: "closed", state: "ended", target_id: null },
    { status: "live", state: "active", target_id: null, close_reason: null },
  );
  assert.equal(hostWindow?.status, "live");
  assert.equal(showLivePill(hostWindow), true);
});

test("the live page asks which open party receives subs", () => {
  const prompt = "Choose which open party receives subs. Nothing is sent until you pick.";
  assert.equal(ingestPrompt({ is_host: true, needs_ingest_choice: true, ingest_choices: [{ id: 2 }] }), prompt);
  assert.equal(ingestPrompt({ is_host: false, needs_ingest_choice: true, ingest_choices: [{ id: 2 }] }), null);
  assert.equal(ingestPrompt({ is_host: true, needs_ingest_choice: false, ingest_choices: [{ id: 1 }] }), null);
  assert.equal(
    ingestPrompt({ is_host: true, needs_ingest_choice: false, ingest_choices: [{ id: 1 }, { id: 2 }] }),
    "Subs from the ASIAIR go to the party you pick.",
  );
});

test("party name shows everywhere, older servers fall back to the target", () => {
  assert.equal(displayName({ id: 3, name: "Penobscot Bay", target: { name: "M45" } }), "Penobscot Bay");
  assert.equal(displayName({ id: 3, name: null, target: { name: "M45" } }), "M45");
  assert.equal(displayName({ id: 3, status: "voting" }), "Voting on a target");
  assert.equal(partyTitle({ id: 9, status: "live", target: null, name: "Ha night" } as any), "Ha night");
});

test("invite text carries the name and the party number; Join reads it back", () => {
  const msg = inviteText({ id: 42, name: "Driveway 2024 · 21 Nov", target: { name: "NGC 7000" } }, "https://x.example");
  assert.match(msg, /Driveway 2024 · 21 Nov/);
  assert.equal(partyNumber(msg), "42");
  assert.equal(partyNumber("42"), "42");
  assert.equal(partyNumber("#7"), "7");
  assert.equal(partyNumber("hello"), null);
});

test("library groups rows by session date, newest first as given", () => {
  const now = new Date(2026, 10, 21, 23);
  const rows = [{ date: new Date(2026, 10, 21, 22).toISOString() }, { date: new Date(2026, 10, 21, 20).toISOString() }, { date: new Date(2026, 10, 14, 22).toISOString() }, { date: null }];
  const g = groupByDay(rows, now);
  assert.deepEqual(g.map((x) => [x.day, x.rows.length]), [["SAT 21 NOV · TONIGHT", 2], ["SAT 14 NOV", 1], ["EARLIER", 1]]);
  assert.equal(dayLabel("nonsense"), "EARLIER");
  assert.equal(duration(2 * 3600 + 48 * 60), "2h 48m");
  assert.equal(duration(240), "4m");
});

test("zoom: pinch 1x-8x about the fingers, clamped pan, double-tap fit <-> 2x", () => {
  assert.equal(clampScale(0.3), 1);
  assert.equal(clampScale(20), 8);
  const z = pinch({ scale: 1, x: 0, y: 0 }, 100, 240, 50, 0);
  assert.equal(z.scale, 2.4);
  assert.equal(zoomLabel(z.scale), "2.4×");
  assert.ok(Math.abs(z.x - (50 - 50 * 2.4)) < 1e-9); // the point under the fingers stays put
  const c = clampPan({ scale: 2, x: 9999, y: -9999 }, 390, 844, 390, 260);
  assert.deepEqual(c, { scale: 2, x: 195, y: 0 }); // image is 780x520 on an 390x844 screen: x room 195, y none
  assert.deepEqual(doubleTap({ scale: 1, x: 0, y: 0 }, 40, -20), { scale: 2.5, x: -60, y: 30 });
  assert.deepEqual(doubleTap({ scale: 3.1, x: 10, y: 5 }, 0, 0), { scale: 1, x: 0, y: 0 });
});

test("zoom reaches at least 1:1 sensor pixels and asks for full res past the preview", () => {
  const fit = fitSize(390, 844, 6248 / 4176);
  assert.ok(Math.abs(fit.w - 390) < 1e-9);
  assert.ok(sensorRatio(8, fit.w, 6248, 3) >= 1); // iPhone (3x): 8x = 9360 px across a 6248 px sensor
  assert.ok(sensorRatio(8, fit.w, 6248, 2) >= 0.99); // 2x screens: 6240 px, ~1:1
  assert.equal(wantsFullRes(1, fit.w, 1200, 3), false);
  assert.equal(wantsFullRes(1.4, fit.w, 1200, 3), false); // QA e8cd59c P2-D: 18 MB was fetched from ~1.4x
  assert.equal(wantsFullRes(3.2, fit.w, 1200, 3), true); // ~3x magnification on the real (DPR) pixels
  assert.equal(wantsFullRes(4.5, fit.w, 1200, 2), false); // 2x screen: later
  assert.equal(wantsFullRes(4.7, fit.w, 1200, 2), true);
});

test("swipe down closes only at fit and only when it is a real downward swipe", () => {
  assert.equal(shouldClose({ scale: 1, x: 0, y: 0 }, 5, 150, 0.2), true);
  assert.equal(shouldClose({ scale: 1, x: 0, y: 0 }, 5, 40, 1.5), true);
  assert.equal(shouldClose({ scale: 1, x: 0, y: 0 }, 200, 150, 0.2), false);
  assert.equal(shouldClose({ scale: 2, x: 0, y: 0 }, 0, 300, 2), false);
  assert.equal(shouldClose({ scale: 1, x: 0, y: 0 }, 0, -300, 2), false);
});

test("full-res layer only when its master is not behind the Live view (else the preview shows)", () => {
  assert.equal(fullIsCurrent(12, 12), true);
  assert.equal(fullIsCurrent(12, 16), false); // v16 preview arrived, master still from 12 subs: stale
  assert.equal(fullIsCurrent(null, 3), false);
  assert.equal(fullIsCurrent(5, null), true);
});
