import { test } from "node:test";
import assert from "node:assert/strict";
import {
  ARRIVAL_CROSSFADE_MS,
  ARRIVAL_TOAST_MS,
  ARRIVAL_TOAST_Z,
  ARRIVAL_DIALOG_Z,
  ARRIVAL_MORE_Z,
  crossfadeDurationMs,
  dismissArrival,
  emptyArrivalState,
  formatArrivalToast,
  observeArrival,
  readArrivalMuted,
  snapshotFromLive,
  writeArrivalMuted,
  ARRIVAL_CSS,
} from "../src/subArrival";

const isaac = {
  sub_number: 24,
  frame_count: 24,
  sub_id: "sub24",
  display_name: "Isaac's Rig",
  exposure_s: 180,
  revision: 24,
  received_at: "2026-12-26T02:00:00Z",
};

function snap(accepted: number, latest = isaac, identity = "engine:abc") {
  return snapshotFromLive({
    engine_stack_id: identity.replace("engine:", ""),
    accepted_count: accepted,
    preview_version: accepted,
    latest_accepted: { ...latest, sub_number: accepted, frame_count: accepted, sub_id: `sub${accepted}` },
  });
}

test("opening a party with 24 subs does not fire a stale toast", () => {
  const first = observeArrival(emptyArrivalState(), snap(24), 1_000);
  assert.equal(first.primed, true);
  assert.equal(first.toast, null);
  assert.equal(first.accepted, 24);
});

test("a newly landed accepted sub is detected and formatted", () => {
  let state = observeArrival(emptyArrivalState(), snap(23, { ...isaac, sub_number: 23, frame_count: 23 }), 1_000);
  state = observeArrival(state, snap(24), 2_000);
  assert.equal(state.toast?.text, "Sub #24 from Isaac's Rig · +180s");
  assert.equal(formatArrivalToast(isaac), "Sub #24 from Isaac's Rig · +180s");
});

test("rapid arrivals coalesce into one banner", () => {
  let state = observeArrival(emptyArrivalState(), snap(21), 1_000);
  state = observeArrival(state, snap(22), 1_100);
  assert.equal(state.toast?.count, 1);
  state = observeArrival(state, snap(24), 1_200);
  assert.equal(state.toast?.count, 3);
  assert.match(state.toast?.text || "", /^3 new subs · latest Sub #24 from Isaac's Rig · \+180s$/);
});

test("the toast auto-dismisses after 3.5s", () => {
  let state = observeArrival(emptyArrivalState(), snap(23), 1_000);
  state = observeArrival(state, snap(24), 2_000);
  assert.ok(state.toast);
  const later = observeArrival(state, snap(24), 2_000 + ARRIVAL_TOAST_MS);
  assert.equal(later.toast, null);
  assert.equal(ARRIVAL_TOAST_MS, 3500);
  assert.equal(dismissArrival(state).toast, null);
});

test("reduced-motion crossfade is an instant swap", () => {
  assert.equal(crossfadeDurationMs(false), ARRIVAL_CROSSFADE_MS);
  assert.equal(crossfadeDurationMs(true), 0);
  assert.equal(ARRIVAL_CROSSFADE_MS, 350);
  assert.match(ARRIVAL_CSS, /--sp-arrival-crossfade-ms:\s*350ms/);
  assert.match(ARRIVAL_CSS, /prefers-reduced-motion:\s*reduce/);
  assert.match(ARRIVAL_CSS, /--sp-arrival-crossfade-ms:\s*0ms/);
});

test("mute preference stores zero toasts and tokens stay below dialogs", () => {
  const store = new Map<string, string>();
  const fake = { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => { store.set(k, v); } };
  writeArrivalMuted(true, fake);
  assert.equal(readArrivalMuted(fake), true);
  let state = observeArrival(emptyArrivalState(), snap(23), 1_000, true);
  state = observeArrival(state, snap(24), 2_000, true);
  assert.equal(state.toast, null);
  assert.ok(ARRIVAL_TOAST_Z < ARRIVAL_MORE_Z && ARRIVAL_MORE_Z < ARRIVAL_DIALOG_Z);
  assert.match(ARRIVAL_CSS, /pointer-events:\s*none/);
  assert.match(ARRIVAL_CSS, /--sp-arrival-toast-z:\s*20/);
  assert.match(ARRIVAL_CSS, /rgba\(16,\s*18,\s*24,\s*0\.62\)/);
  assert.match(ARRIVAL_CSS, /blur\(30px\) saturate\(170%\)/);
  assert.match(ARRIVAL_CSS, /#30D158/);
  assert.match(ARRIVAL_CSS, /#F2A65E/);
  assert.match(ARRIVAL_CSS, /tabular-nums/);
  assert.match(ARRIVAL_CSS, /height:\s*var\(--sp-arrival-toast-height\)/);
});
