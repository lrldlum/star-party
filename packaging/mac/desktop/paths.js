"use strict";

// macOS path rules. Tests run on Linux and pass a fake home.

const path = require("node:path");

const APP_SUPPORT_NAME = "StarParty";
const LOGS_NAME = "StarParty";
const BUNDLE_ID = "com.polaroytech.starparty.desktop";
const MIN_SYSTEM = "14.0";

function homeDir(env, homedir) {
  const override = String((env && env.HOME) || "").trim();
  if (override) return override;
  return homedir || "";
}

function applicationSupport(home) {
  return path.posix.join(String(home || ""), "Library", "Application Support", APP_SUPPORT_NAME);
}

function logsDir(home) {
  return path.posix.join(String(home || ""), "Library", "Logs", LOGS_NAME);
}

function userDataDir(env, home) {
  const isolated = String((env && env.STARPARTY_USER_DATA) || "").trim();
  if (isolated) return isolated;
  return applicationSupport(home);
}

function hostHome(env, home) {
  const override = String((env && env.STARPARTY_HOME) || "").trim();
  if (override) return override;
  return applicationSupport(home);
}

function hostLogs(env, home) {
  const override = String((env && env.STARPARTY_LOGS) || "").trim();
  if (override) return override;
  return logsDir(home);
}

function volumesRoot(env) {
  const override = String((env && env.STARPARTY_VOLUMES) || "").trim();
  return override || "/Volumes";
}

function isolationPlan(env, home) {
  const source = env || {};
  const userData = String(source.STARPARTY_USER_DATA || "").trim();
  if (!userData) {
    return {
      isolated: false,
      ok: true,
      env: {
        ...source,
        STARPARTY_HOME: hostHome(source, home),
        STARPARTY_LOGS: hostLogs(source, home),
      },
    };
  }
  const nextHome = String(source.STARPARTY_HOME || "").trim() || path.posix.join(userData, "home");
  const runtimeDir = String(source.STARPARTY_RUNTIME || "").trim() || path.posix.join(userData, "runtime");
  const logs = String(source.STARPARTY_LOGS || "").trim() || path.posix.join(userData, "logs");
  const next = {
    ...source,
    STARPARTY_USER_DATA: userData,
    STARPARTY_HOME: nextHome,
    STARPARTY_RUNTIME: runtimeDir,
    STARPARTY_LOGS: logs,
  };
  if (!String(source.STARPARTY_PORT || "").trim()) next.STARPARTY_PORT = "0";
  return { isolated: true, ok: true, userData, home: nextHome, runtime: runtimeDir, logs, env: next };
}

module.exports = {
  APP_SUPPORT_NAME,
  LOGS_NAME,
  BUNDLE_ID,
  MIN_SYSTEM,
  applicationSupport,
  logsDir,
  userDataDir,
  hostHome,
  hostLogs,
  volumesRoot,
  isolationPlan,
  homeDir,
};
