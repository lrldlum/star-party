"use strict";

// In-memory splash session used by the Electron host and by unit tests.

const policy = require("./policy");

function createSplashController({ store, now = () => Date.now(), idleMs = policy.SPLASH_IDLE_MS } = {}) {
  if (!store || typeof store.read !== "function" || typeof store.write !== "function") {
    throw new Error("splash store is required");
  }

  let session = policy.startSplashSession(false);
  let foreground = true;
  let playing = false;

  function persist(next) {
    return store.write(next);
  }

  function current() {
    return store.read();
  }

  function decide(at = now()) {
    return policy.shouldPlaySplash(current(), at, idleMs);
  }

  function beginPlay(reason) {
    playing = true;
    session = policy.startSplashSession(true);
    session.reason = reason || session.reason;
    return session;
  }

  function launchDecision() {
    const decision = decide();
    if (decision.play) beginPlay(decision.reason);
    else persist(policy.markActive(current(), now()));
    return decision;
  }

  function onBackground() {
    foreground = false;
    persist(policy.markActive(current(), now()));
    return current();
  }

  function onForeground() {
    const wasBackground = !foreground;
    foreground = true;
    if (playing) {
      persist(policy.markActive(current(), now()));
      return { play: false, reason: "already-playing" };
    }
    if (!wasBackground) {
      persist(policy.markActive(current(), now()));
      return { play: false, reason: "already-foreground" };
    }
    const decision = decide();
    if (decision.play) beginPlay(decision.reason);
    else persist(policy.markActive(current(), now()));
    return decision;
  }

  function heartbeat() {
    if (!foreground || playing) return current();
    return persist(policy.markActive(current(), now()));
  }

  function onSignedOut() {
    persist(policy.markSignedOut(current(), now()));
    return current();
  }

  function onSignedIn() {
    if (playing) return { play: false, reason: "already-playing" };
    const state = current();
    if (!state.signedOutPending) return { play: false, reason: "signed-in" };
    const decision = { play: true, reason: "sign-out" };
    beginPlay(decision.reason);
    return decision;
  }

  function dismiss(reason) {
    session = policy.beginSplashFade(session, reason);
    persist(policy.markSeen(current(), now()));
    return session;
  }

  function finish() {
    session = policy.finishSplash(session);
    playing = false;
    persist(policy.markSeen(current(), now()));
    return session;
  }

  return {
    decide,
    launchDecision,
    onBackground,
    onForeground,
    heartbeat,
    onSignedOut,
    onSignedIn,
    dismiss,
    finish,
    get playing() { return playing; },
    get foreground() { return foreground; },
    get session() { return session; },
    get state() { return current(); },
  };
}

module.exports = { createSplashController };
