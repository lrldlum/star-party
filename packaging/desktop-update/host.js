"use strict";

// Electron main-process binder. Desktop shells call startUpdater() after the window exists.

const fs = require("node:fs");
const path = require("node:path");
const { spawn } = require("node:child_process");
const engine = require("./engine");
const settings = require("./settings");
const session = require("./session");
const apply = require("./apply");
const { rendererScript } = require("./inject");
const { PUBLISHER } = require("./publisher");

function loadUpdater() {
  return engine;
}

function currentVersion(app, fallback) {
  try {
    const v = app && app.getVersion && app.getVersion();
    if (v && v !== "0.0.0" && v !== "1.0.0") return v;
  } catch { /* unpackaged electron */ }
  return fallback || "1.0.3.4";
}

function macAppPath() {
  // .../Star Party.app/Contents/MacOS/Star Party -> .../Star Party.app
  const exe = process.execPath;
  const macos = path.dirname(exe);
  const contents = path.dirname(macos);
  const appBundle = path.dirname(contents);
  return appBundle.endsWith(".app") ? appBundle : exe;
}

async function readSessionSnapshot(httpGet, origin, headers) {
  const snap = { party: null, jobs: [], ingestBusy: false, heavyBusy: false };
  if (!origin || !httpGet) return snap;
  try {
    const partyHit = await httpGet(origin + "/api/parties/current", headers, 2500);
    if (partyHit && partyHit.status === 200) {
      snap.party = JSON.parse(partyHit.body);
      const party = snap.party && snap.party.party;
      const stackId = party && (party.stack_id || (party.stack && party.stack.id));
      if (stackId) {
        const jobsHit = await httpGet(origin + "/api/stacks/" + stackId + "/jobs", headers, 2500);
        if (jobsHit && jobsHit.status === 200) snap.jobs = JSON.parse(jobsHit.body);
      }
    }
  } catch { /* offline host still allows an update check */ }
  try {
    const heavy = await httpGet(origin + "/api/diag/heavy", headers, 1500);
    if (heavy && heavy.status === 200) {
      const body = JSON.parse(heavy.body);
      snap.heavyBusy = !!(body && body.busy && (body.busy.kind || body.busy.stack_id || body.busy.holder));
    }
  } catch { /* diag is optional */ }
  return snap;
}

function writeApplyHelper(plan, userDataDir) {
  const dir = engine.stagingDir(userDataDir);
  fs.mkdirSync(dir, { recursive: true });
  if (plan.platform === "win32") {
    const file = path.join(dir, "apply-update.ps1");
    fs.writeFileSync(file, apply.windowsApplyScript(plan));
    return { file, command: "powershell.exe", args: ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", file] };
  }
  const file = path.join(dir, "apply-update.sh");
  fs.writeFileSync(file, apply.macApplyScript(plan), { mode: 0o755 });
  return { file, command: "/bin/bash", args: [file] };
}

function startUpdater(opts) {
  const {
    app,
    ipcMain,
    BrowserWindow,
    dialog,
    userDataDir,
    httpGet,
    getOrigin,
    getHeaders,
    fallbackVersion,
    onQuitForUpdate,
  } = opts;

  let lastState = {
    status: "idle",
    available: false,
    currentVersion: currentVersion(app, fallbackVersion),
    autoDownloadInstall: settings.loadSettings(userDataDir).autoDownloadInstall,
    publisher: PUBLISHER,
  };

  if (app && typeof app.setAboutPanelOptions === "function") {
    try {
      app.setAboutPanelOptions({
        applicationName: "Star Party",
        applicationVersion: currentVersion(app, fallbackVersion),
        copyright: PUBLISHER.copyright,
        credits: PUBLISHER.company + "\n" + PUBLISHER.website + "\n" + PUBLISHER.email,
        website: PUBLISHER.website,
      });
    } catch { /* About panel is optional on this platform */ }
  }
  let applying = false;

  function broadcast() {
    for (const win of BrowserWindow.getAllWindows()) {
      if (!win.isDestroyed()) win.webContents.send("starparty-update-state", lastState);
    }
  }

  function setState(patch) {
    lastState = { ...lastState, ...patch };
    broadcast();
    return lastState;
  }

  async function sessionNow() {
    const origin = typeof getOrigin === "function" ? getOrigin() : "";
    const headers = typeof getHeaders === "function" ? getHeaders() : {};
    return readSessionSnapshot(httpGet, origin, headers);
  }

  async function check(force, { skipAutoApply } = {}) {
    setState({ status: "checking", error: "" });
    const snap = await sessionNow();
    const result = await engine.runUpdateCycle({
      currentVersion: lastState.currentVersion,
      userDataDir,
      platform: process.platform,
      arch: process.arch,
      force: !!force,
      session: snap,
      exePath: process.execPath,
      appPath: process.platform === "darwin" ? macAppPath() : process.execPath,
      pid: process.pid,
      onProgress(progress) {
        setState({ status: "downloading", progress });
      },
    });
    const auto = settings.loadSettings(userDataDir).autoDownloadInstall;
    if (!result.ok) {
      return setState({
        status: result.offline ? "offline" : "error",
        error: result.error || "Could not check for updates.",
        available: false,
        autoDownloadInstall: auto,
        sessionActive: session.stackingSessionActive(snap),
      });
    }
    if (result.skipped) {
      return setState({ status: "idle", skipped: true, autoDownloadInstall: auto });
    }
    if (!result.available) {
      return setState({
        status: "current",
        available: false,
        latestVersion: result.latestVersion,
        autoDownloadInstall: auto,
        sessionActive: session.stackingSessionActive(snap),
      });
    }
    const deferred = !!(result.install && result.install.defer);
    const next = setState({
      status: deferred ? "ready-deferred" : "ready",
      available: true,
      latestVersion: result.latestVersion,
      releaseNotes: result.releaseNotes,
      packagePath: result.downloaded && result.downloaded.path,
      asset: result.asset,
      install: result.install,
      autoDownloadInstall: auto,
      sessionActive: session.stackingSessionActive(snap),
      banner: deferred || session.stackingSessionActive(snap)
        ? ("Update v" + result.latestVersion + " ready — Restart to apply")
        : (result.downloaded ? ("Update v" + result.latestVersion + " ready — Restart to apply") : ""),
    });
    if (!skipAutoApply && result.install && result.install.ready && auto && result.downloaded && !session.stackingSessionActive(snap)) {
      await applyNow(false);
    }
    return next;
  }

  async function applyNow(userRequested) {
    if (applying) return lastState;
    const snap = await sessionNow();
    if (session.stackingSessionActive(snap) && !userRequested) {
      return setState({
        status: "ready-deferred",
        sessionActive: true,
        banner: "Update v" + (lastState.latestVersion || "") + " ready — Restart to apply",
      });
    }
    if (session.stackingSessionActive(snap) && userRequested) {
      const choice = dialog ? await dialog.showMessageBox({
        type: "question",
        buttons: ["Keep stacking", "Restart and update"],
        defaultId: 0,
        cancelId: 0,
        message: "A Star Party stacking session is running.",
        detail: "Restarting now applies the update and stops this session.",
      }) : { response: 0 };
      if (!choice || choice.response !== 1) {
        return setState({
          status: "ready-deferred",
          sessionActive: true,
          banner: "Update v" + (lastState.latestVersion || "") + " ready — Restart to apply",
        });
      }
    }
    if (!lastState.packagePath || !fs.existsSync(lastState.packagePath)) {
      await check(true, { skipAutoApply: true });
    }
    if (!lastState.packagePath) return lastState;
    applying = true;
    setState({ status: "installing" });
    const plan = apply.applyPlan({
      platform: process.platform,
      installerPath: lastState.packagePath,
      zipPath: lastState.packagePath,
      exePath: process.execPath,
      appPath: process.platform === "darwin" ? macAppPath() : process.execPath,
      stagingDir: path.join(engine.stagingDir(userDataDir), "stage"),
      pid: process.pid,
      asset: lastState.asset,
    });
    const helper = writeApplyHelper(plan, userDataDir);
    spawn(helper.command, helper.args, {
      detached: true,
      stdio: "ignore",
      windowsHide: true,
    }).unref();
    if (typeof onQuitForUpdate === "function") onQuitForUpdate();
    else app.quit();
    return lastState;
  }

  ipcMain.removeHandler("starparty-update-check");
  ipcMain.removeHandler("starparty-update-apply");
  ipcMain.removeHandler("starparty-update-state");
  ipcMain.removeHandler("starparty-update-settings");
  ipcMain.handle("starparty-update-check", async () => check(true));
  ipcMain.handle("starparty-update-apply", async () => applyNow(true));
  ipcMain.handle("starparty-update-state", async () => lastState);
  ipcMain.handle("starparty-update-settings", async (_event, patch) => {
    const cur = settings.loadSettings(userDataDir);
    if (patch && typeof patch.autoDownloadInstall === "boolean") {
      cur.autoDownloadInstall = patch.autoDownloadInstall;
      settings.saveSettings(userDataDir, cur);
    }
    return setState({ autoDownloadInstall: cur.autoDownloadInstall });
  });

  function attachWindow(win) {
    if (!win || win.isDestroyed()) return;
    const inject = () => {
      if (win.isDestroyed()) return;
      win.webContents.executeJavaScript(rendererScript()).catch(() => {});
    };
    win.webContents.on("did-finish-load", inject);
    win.webContents.on("did-navigate-in-page", inject);
  }

  setTimeout(() => { check(false).catch(() => {}); }, 4000);

  return {
    check,
    applyNow,
    attachWindow,
    getState: () => lastState,
    setState,
  };
}

module.exports = {
  loadUpdater,
  startUpdater,
  currentVersion,
  readSessionSnapshot,
  macAppPath,
  writeApplyHelper,
  rendererScript,
};
