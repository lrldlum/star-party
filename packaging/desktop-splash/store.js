"use strict";

const fs = require("fs");
const path = require("path");
const policy = require("./policy");

function statePath(userDataDir) {
  return path.join(String(userDataDir || ""), policy.SPLASH_STATE_FILE);
}

function readState(userDataDir, io = fs) {
  try {
    const raw = JSON.parse(io.readFileSync(statePath(userDataDir), "utf8"));
    return policy.normalizeState(raw);
  } catch {
    return policy.emptyState();
  }
}

function writeState(userDataDir, state, io = fs) {
  const dir = String(userDataDir || "");
  if (!dir) return policy.normalizeState(state);
  try {
    io.mkdirSync(dir, { recursive: true });
    const next = policy.normalizeState(state);
    const payload = {
      seen: next.seen,
      lastActiveAt: next.lastActiveAt,
      signedOutPending: next.signedOutPending,
      [policy.SPLASH_SEEN_KEY]: next.seen ? "1" : "0",
    };
    io.writeFileSync(statePath(userDataDir), JSON.stringify(payload) + "\n");
    return next;
  } catch {
    return policy.normalizeState(state);
  }
}

function memoryStore(seed) {
  let state = policy.normalizeState(seed);
  return {
    read() { return policy.normalizeState(state); },
    write(next) {
      state = policy.normalizeState(next);
      return state;
    },
    get data() { return policy.normalizeState(state); },
  };
}

module.exports = {
  statePath,
  readState,
  writeState,
  memoryStore,
};
