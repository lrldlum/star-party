// Theater Mode: enter/exit, HUD auto-fade, activity reset, shortcuts, pin.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {
  CONFIRM_DIALOG_Z,
  createTheaterController,
  HUD_FADE_MS,
  isTypingTarget,
  MORE_PANEL_Z,
  THEATER_CSS,
  THEATER_DAY_TOKENS,
  THEATER_NIGHT_TOKENS,
  THEATER_Z,
  theaterShortcut,
  tokensForTheater,
} from "../src/theaterMode";
import { nightTokensAreTrueRed } from "../src/nightTheme";

const HERE = path.dirname(new URL(import.meta.url).pathname);
const ROOT = path.join(HERE, "..", "..");

function fakeClock() {
  let nextId = 1;
  const jobs = new Map<number, { fn: () => void; ms: number }>();
  return {
    schedule(fn: () => void, ms: number) {
      const id = nextId++;
      jobs.set(id, { fn, ms });
      return id;
    },
    cancel(id: unknown) { jobs.delete(id as number); },
    pending() { return [...jobs.values()]; },
    flush() {
      const queued = [...jobs.entries()];
      jobs.clear();
      for (const [, job] of queued) job.fn();
    },
  };
}

test("Theater Mode enters and exits cleanly", () => {
  const clock = fakeClock();
  const ctl = createTheaterController({ schedule: clock.schedule, cancel: clock.cancel });
  assert.deepEqual(ctl.snapshot(), { active: false, hudVisible: true, hudPinned: false });
  ctl.enter();
  assert.equal(ctl.snapshot().active, true);
  assert.equal(ctl.snapshot().hudVisible, true);
  ctl.exit();
  assert.deepEqual(ctl.snapshot(), { active: false, hudVisible: true, hudPinned: false });
  ctl.toggle();
  assert.equal(ctl.snapshot().active, true);
  ctl.toggle();
  assert.equal(ctl.snapshot().active, false);
});

test("HUD fades after idle and pointer, touch, or key activity resets the timer", () => {
  const clock = fakeClock();
  const ctl = createTheaterController({ fadeMs: HUD_FADE_MS, schedule: clock.schedule, cancel: clock.cancel });
  ctl.enter();
  assert.equal(clock.pending().length, 1);
  assert.equal(clock.pending()[0].ms, 3000);
  clock.flush();
  assert.equal(ctl.snapshot().hudVisible, false);

  ctl.activity();
  assert.equal(ctl.snapshot().hudVisible, true);
  assert.equal(clock.pending().length, 1);
  clock.flush();
  assert.equal(ctl.snapshot().hudVisible, false);

  ctl.handleKey({ key: "a" });
  assert.equal(ctl.snapshot().hudVisible, true);
  assert.equal(clock.pending().length, 1);

  ctl.activity();
  assert.equal(clock.pending().length, 1);
  clock.flush();
  assert.equal(ctl.snapshot().hudVisible, false);
});

test("keyboard shortcuts ignore typing targets and honor T F Escape Space", () => {
  assert.equal(isTypingTarget({ tagName: "INPUT" }), true);
  assert.equal(isTypingTarget({ tagName: "TEXTAREA" }), true);
  assert.equal(isTypingTarget({ tagName: "SELECT" }), true);
  assert.equal(isTypingTarget({ tagName: "DIV", isContentEditable: true }), true);
  assert.equal(isTypingTarget({ tagName: "DIV" }), false);

  assert.equal(theaterShortcut({ key: "t", target: { tagName: "INPUT" } }, false), null);
  assert.equal(theaterShortcut({ key: "F", target: { tagName: "TEXTAREA" } }, true), null);
  assert.equal(theaterShortcut({ key: "t" }, false), "toggle");
  assert.equal(theaterShortcut({ key: "F" }, false), "toggle");
  assert.equal(theaterShortcut({ key: "Escape" }, false), null);
  assert.equal(theaterShortcut({ key: "Escape" }, true), "exit");
  assert.equal(theaterShortcut({ key: " " }, true), "hud");
  assert.equal(theaterShortcut({ key: "t", metaKey: true }, false), null);

  const clock = fakeClock();
  const ctl = createTheaterController({ schedule: clock.schedule, cancel: clock.cancel });
  ctl.handleKey({ key: "t", target: { tagName: "INPUT" } });
  assert.equal(ctl.snapshot().active, false);
  ctl.handleKey({ key: "t" });
  assert.equal(ctl.snapshot().active, true);
  ctl.handleKey({ key: "f" });
  assert.equal(ctl.snapshot().active, false);
  ctl.handleKey({ key: "F" });
  assert.equal(ctl.snapshot().active, true);
  ctl.handleKey({ key: "Escape" });
  assert.equal(ctl.snapshot().active, false);
});

test("Space toggles HUD pin so the fade timer stays cancelled while pinned", () => {
  const clock = fakeClock();
  const ctl = createTheaterController({ schedule: clock.schedule, cancel: clock.cancel });
  ctl.enter();
  ctl.handleKey({ key: " " });
  assert.equal(ctl.snapshot().hudPinned, true);
  assert.equal(ctl.snapshot().hudVisible, true);
  assert.equal(clock.pending().length, 0);
  clock.flush();
  assert.equal(ctl.snapshot().hudVisible, true);

  ctl.toggleHudPin();
  assert.equal(ctl.snapshot().hudPinned, false);
  assert.equal(clock.pending().length, 1);
  clock.flush();
  assert.equal(ctl.snapshot().hudVisible, false);

  ctl.handleKey({ key: " " });
  assert.equal(ctl.snapshot().hudVisible, true);
  assert.equal(ctl.snapshot().hudPinned, false);
});

test("theater tokens, z-index, and live-view wiring stay modular", () => {
  assert.equal(HUD_FADE_MS, 3000);
  assert.equal(THEATER_Z, 35);
  assert.ok(THEATER_Z > MORE_PANEL_Z);
  assert.ok(THEATER_Z < CONFIRM_DIALOG_Z);
  assert.equal(tokensForTheater(false), THEATER_DAY_TOKENS);
  assert.equal(tokensForTheater(true), THEATER_NIGHT_TOKENS);
  const nightColors = Object.fromEntries(Object.entries(THEATER_NIGHT_TOKENS).filter(([, value]) => /^#|rgba?\(/.test(value)));
  assert.equal(nightTokensAreTrueRed(nightColors), true);
  assert.match(THEATER_CSS, /--sp-theater-bg/);
  assert.match(THEATER_CSS, /html\.night/);

  const css = fs.readFileSync(path.join(ROOT, "backend/app/static/starboard/starboard.css"), "utf8");
  assert.match(css, /--sp-theater-bg:/);
  assert.match(css, /#03060a/);
  assert.match(css, /\.sb-concept\.og-live/);
  assert.match(css, /\.hud \{/);
  assert.match(css, /\.micro \{/);
  assert.match(css, /\.insp \{/);
  assert.match(css, /--sp-theater-z:\s*35/);
  assert.match(css, /html\.night \{[\s\S]*--sp-theater-bg:\s*#000000/);

  const live = fs.readFileSync(path.join(HERE, "../src/StarboardLive.tsx"), "utf8");
  const dash = fs.readFileSync(path.join(HERE, "../src/starboard/LiveDashboard.tsx"), "utf8");
  const phone = fs.readFileSync(path.join(HERE, "../app/party/[id].tsx"), "utf8");
  const view = fs.readFileSync(path.join(HERE, "../src/TheaterLiveView.tsx"), "utf8");
  const hook = fs.readFileSync(path.join(HERE, "../src/useTheaterMode.ts"), "utf8");
  assert.match(live, /TheaterLiveView/);
  assert.match(live, /useTheaterMode/);
  assert.match(dash, /live-open-theater/);
  assert.match(phone, /TheaterSession/);
  assert.match(view, /theater-live/);
  assert.match(view, /theater-exit/);
  assert.match(hook, /useTheaterMode/);
  assert.match(live, /LiveMorePanel/);
  assert.match(css, /\.sb-live-more-panel \{[\s\S]*z-index: 30/);
  assert.match(css, /\.sb-close-layer \{[\s\S]*z-index: 40/);
});
