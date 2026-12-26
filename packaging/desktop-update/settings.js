"use strict";

const fs = require("node:fs");
const path = require("node:path");

const DEFAULTS = {
  autoDownloadInstall: true,
  lastCheckAt: 0,
  skippedVersion: "",
};

const CHECK_INTERVAL_MS = 6 * 60 * 60 * 1000;

function settingsPath(userDataDir) {
  return path.join(userDataDir, "update-settings.json");
}

function loadSettings(userDataDir, io) {
  const read = (io && io.readFileSync) || fs.readFileSync;
  try {
    const raw = JSON.parse(read(settingsPath(userDataDir), "utf8"));
    return {
      autoDownloadInstall: raw.autoDownloadInstall !== false,
      lastCheckAt: Number(raw.lastCheckAt) || 0,
      skippedVersion: String(raw.skippedVersion || ""),
    };
  } catch {
    return { ...DEFAULTS };
  }
}

function saveSettings(userDataDir, next, io) {
  const write = (io && io.writeFileSync) || fs.writeFileSync;
  const mkdir = (io && io.mkdirSync) || fs.mkdirSync;
  mkdir(userDataDir, { recursive: true });
  const payload = {
    autoDownloadInstall: next.autoDownloadInstall !== false,
    lastCheckAt: Number(next.lastCheckAt) || 0,
    skippedVersion: String(next.skippedVersion || ""),
  };
  write(settingsPath(userDataDir), JSON.stringify(payload, null, 2) + "\n");
  return payload;
}

function shouldCheckNow({ lastCheckAt, now, force, intervalMs }) {
  if (force) return true;
  const interval = intervalMs == null ? CHECK_INTERVAL_MS : intervalMs;
  if (!lastCheckAt) return true;
  return (now || Date.now()) - Number(lastCheckAt) >= interval;
}

module.exports = {
  DEFAULTS,
  CHECK_INTERVAL_MS,
  settingsPath,
  loadSettings,
  saveSettings,
  shouldCheckNow,
};
