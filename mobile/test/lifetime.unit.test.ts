import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { asLifetime, formatAvgStars, formatMinutes, formatPoints, lifetimeHeadline, scoreForMember, sessionScoreLine } from "../src/lifetime";
import { dashboardState } from "../src/dashboardModel";

const HERE = path.dirname(new URL(import.meta.url).pathname);

test("lifetime helpers format points, stars, minutes, and empty averages", () => {
  assert.equal(formatPoints(392), "392");
  assert.equal(formatPoints(1234), "1,234");
  assert.equal(formatAvgStars(4.1), "★ 4.1");
  assert.equal(formatAvgStars(null), "—");
  assert.equal(formatMinutes(0), "0 min");
  assert.equal(formatMinutes(45), "45 min");
  assert.equal(formatMinutes(96), "1.6 hr");
  const empty = asLifetime(null);
  assert.equal(empty.points, 0);
  assert.equal(empty.avg_stars, null);
  assert.equal(lifetimeHeadline({ points: 692, avg_stars: 4.4, minutes: 156, accepted_frames: 30, parties_joined: 2, parties_hosted: 1 }), "692 pts · ★ 4.4");
});

test("session score line and member lookup stay compact", () => {
  assert.equal(sessionScoreLine({ points: 392, avg_stars: 4.1 }), "392 pts · ★ 4.1");
  assert.equal(sessionScoreLine(null), "No rated frames yet");
  const rows = [
    { member: "4", name: "Justin", points: 392, avg_stars: 4.1, is_you: true },
    { member: "7", name: "Marco", points: 200, avg_stars: 2.9 },
  ];
  assert.equal(scoreForMember(rows, 4)?.points, 392);
  assert.equal(scoreForMember(rows, "9"), null);
});

test("dashboard rigs keep memberId so contributor scores can attach", () => {
  const view = dashboardState({
    live: true,
    party: { name: "Orion", target: "M42", live: true },
    array: [{ member_id: "4", name: "Justin", host: true, status: "imaging", hours_accepted: 1.2 }],
    members: [{ member_id: "4", frames_accepted: 8, hours_accepted: 1.2 }],
    totals: { online: 1, array_size: 1, integration_hours: 1.2, frames_accepted: 8, frames_rejected: 0 },
  }, "host");
  assert.equal(view.rigs[0].memberId, "4");
});

test("Profile and Windows live dashboard surface lifetime and session scores", () => {
  const profile = fs.readFileSync(path.join(HERE, "../app/profile/index.tsx"), "utf8");
  const card = fs.readFileSync(path.join(HERE, "../src/LifetimeCard.tsx"), "utf8");
  const live = fs.readFileSync(path.join(HERE, "../src/StarboardLive.tsx"), "utf8");
  const dash = fs.readFileSync(path.join(HERE, "../src/starboard/LiveDashboard.tsx"), "utf8");
  assert.match(profile, /LifetimeCard/);
  assert.match(profile, /\/api\/me\/lifetime/);
  assert.match(card, /LIFETIME POINTS & STAR QUALITY/);
  assert.match(card, /profile-lifetime-card/);
  assert.match(live, /\/leaderboard/);
  assert.match(live, /scores=\{scores\}/);
  assert.match(dash, /data-testid="session-score"/);
  assert.match(dash, /sessionScoreLine/);
  assert.match(dash, /Tonight · no rated frames yet/);
  const css = fs.readFileSync(path.join(HERE, "../../backend/app/static/starboard/starboard.css"), "utf8");
  assert.match(css, /\.sb-session-score/);
  assert.equal(dash.includes("<th>Points</th>"), false);
});
