"use strict";

// Desktop splash replay rules. First launch plays. Later plays happen after
// 30 minutes in the background, or on the next launch / sign-in after Sign Out.

const SPLASH_SEEN_KEY = "sp-splash-intro-seen-v3";
const SPLASH_STATE_FILE = "splash-intro-v3.json";
const SPLASH_IDLE_MS = 30 * 60 * 1000;
const SPLASH_TIMEOUT_MS = 9500;
const SPLASH_FADE_MS = 380;
const SPLASH_ASSET_NAME = "splash-intro.mp4";
const SPLASH_PROTOCOL = "starparty-splash";

function emptyState() {
  return {
    seen: false,
    lastActiveAt: 0,
    signedOutPending: false,
  };
}

function normalizeState(raw) {
  const state = emptyState();
  if (!raw || typeof raw !== "object") return state;
  state.seen = raw.seen === true || raw[SPLASH_SEEN_KEY] === "1";
  const last = Number(raw.lastActiveAt);
  state.lastActiveAt = Number.isFinite(last) && last > 0 ? last : 0;
  state.signedOutPending = raw.signedOutPending === true;
  return state;
}

function idleForMs(state, now) {
  const last = Number(state && state.lastActiveAt);
  if (!Number.isFinite(last) || last <= 0) return Number.POSITIVE_INFINITY;
  return Math.max(0, Number(now) - last);
}

function shouldPlaySplash(state, now, idleMs = SPLASH_IDLE_MS) {
  const current = normalizeState(state);
  if (!current.seen) return { play: true, reason: "first-launch" };
  if (current.signedOutPending) return { play: true, reason: "sign-out" };
  if (idleForMs(current, now) >= idleMs) return { play: true, reason: "idle" };
  return { play: false, reason: "recent" };
}

function markSeen(state, now) {
  const current = normalizeState(state);
  current.seen = true;
  current.signedOutPending = false;
  current.lastActiveAt = Number(now) || Date.now();
  current[SPLASH_SEEN_KEY] = "1";
  return current;
}

function markActive(state, now) {
  const current = normalizeState(state);
  current.lastActiveAt = Number(now) || Date.now();
  return current;
}

function markSignedOut(state, now) {
  const current = normalizeState(state);
  current.signedOutPending = true;
  current.lastActiveAt = Number(now) || Date.now();
  return current;
}

function beginSplashFade(session, reason) {
  if (!session || !session.visible || session.fading) return session;
  return { ...session, fading: true, reason: reason || "skip" };
}

function finishSplash(session) {
  if (!session) return { visible: false, fading: false, reason: null };
  return { visible: false, fading: false, reason: session.reason || null };
}

function startSplashSession(play) {
  if (!play) return { visible: false, fading: false, reason: null };
  return { visible: true, fading: false, reason: null };
}

function isLogoutUrl(url) {
  try {
    const parsed = new URL(String(url || ""), "http://127.0.0.1");
    return parsed.pathname === "/api/auth/logout" || parsed.pathname === "/host/api/logout";
  } catch {
    return false;
  }
}

function isSignInUrl(url) {
  try {
    const parsed = new URL(String(url || ""), "http://127.0.0.1");
    return parsed.pathname === "/api/auth/login" || parsed.pathname === "/api/auth/signup";
  } catch {
    return false;
  }
}

module.exports = {
  SPLASH_SEEN_KEY,
  SPLASH_STATE_FILE,
  SPLASH_IDLE_MS,
  SPLASH_TIMEOUT_MS,
  SPLASH_FADE_MS,
  SPLASH_ASSET_NAME,
  SPLASH_PROTOCOL,
  emptyState,
  normalizeState,
  idleForMs,
  shouldPlaySplash,
  markSeen,
  markActive,
  markSignedOut,
  beginSplashFade,
  finishSplash,
  startSplashSession,
  isLogoutUrl,
  isSignInUrl,
};
