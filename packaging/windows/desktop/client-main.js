"use strict";

// One Windows app. The Python host is a hidden child of this process.
// A second launch focuses this window. It does not start another Electron.

const { app, BrowserWindow, dialog, ipcMain, session, Tray, Menu, protocol, net } = require("electron");
const crypto = require("node:crypto");
const fs = require("fs");
const http = require("http");
const path = require("path");
const { spawn } = require("child_process");
const client = require("./client");
const runtime = require("./runtime");
const shell = require("./shell");
const updaterHost = require("./updater-load").loadHost();
const splashHost = require("./splash-load").loadHost();
splashHost.registerScheme(protocol);

app.commandLine.appendSwitch("disable-features", "CalculateNativeWinOcclusion");
const install = runtime.installation(
  fs.existsSync(path.join(path.dirname(process.execPath), "starparty.test")),
  process.env, process.env.LOCALAPPDATA || app.getPath("appData"), client.APP_ID,
);
app.setName(install.name);
app.setAppUserModelId(install.id);
if (install.env !== process.env) Object.assign(process.env, install.env);

const ICON = path.join(__dirname, process.platform === "win32" ? "starparty_app.ico" : "starparty_app_icon.png");

let win = null;
let tray = null;
let quitting = false;
let supervisor = null;
let startedByUs = false;
let attached = false;
let secret = "";
let desktopOrigin = "";
let updater = null;
let splash = null;
const connectState = { connected: false };

function hostHome() {
  if (process.env.STARPARTY_HOME) return process.env.STARPARTY_HOME;
  const local = process.env.LOCALAPPDATA
    || path.join(process.env.USERPROFILE || "", "AppData", "Local");
  return path.join(local, "StarPartyHost");
}

function applyIsolation() {
  const plan = runtime.isolationPlan(process.env);
  if (!plan.ok) return plan;
  if (plan.isolated) {
    for (const [key, value] of Object.entries(plan.env)) process.env[key] = value;
  }
  return plan;
}

function readJson(file) {
  try { return JSON.parse(fs.readFileSync(file, "utf8")); }
  catch { return null; }
}

function httpGet(url, headers, ms = 2500) {
  return new Promise((resolve) => {
    const req = http.get(url, { timeout: ms, headers: headers || {} }, (res) => {
      const chunks = [];
      res.on("data", (c) => chunks.push(c));
      res.on("end", () => {
        resolve({ status: res.statusCode || 0, body: Buffer.concat(chunks).toString("utf8") });
      });
    });
    req.on("error", () => resolve(null));
    req.on("timeout", () => { req.destroy(); resolve(null); });
  });
}

function postJson(url, headers, body) {
  const data = Buffer.from(body || "{}");
  const target = new URL(url);
  return new Promise((resolve) => {
    const req = http.request({
      hostname: target.hostname,
      port: target.port,
      path: target.pathname,
      method: "POST",
      headers: Object.assign({ "Content-Length": data.length }, headers || {}),
      timeout: 8000,
    }, (res) => {
      const chunks = [];
      res.on("data", (c) => chunks.push(c));
      res.on("end", () => {
        resolve({ status: res.statusCode || 0, body: Buffer.concat(chunks).toString("utf8") });
      });
    });
    req.on("error", () => resolve(null));
    req.on("timeout", () => { req.destroy(); resolve(null); });
    req.end(data);
  });
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function killChild(child) {
  if (!child || !child.pid) return;
  const plan = shell.stopCommand(child.pid, process.platform);
  if (plan.file) spawn(plan.file, plan.args, { windowsHide: true, stdio: "ignore" });
  else {
    try { process.kill(plan.pid, plan.signal); } catch { /* already gone */ }
  }
}

function lookupRuntime() {
  let fromFile = "";
  try {
    fromFile = fs.readFileSync(path.join(path.dirname(process.execPath), "runtime.path"), "utf8");
  } catch { /* the default folder is enough */ }
  return runtime.lookupRuntime(process.env, fromFile, fs.existsSync, {
    copy: runtime.copyRuntimeTree,
    bundled: path.join(path.dirname(process.execPath), "runtime"),
  });
}

function listOverlay(dir, prefix, out) {
  let names = [];
  try { names = fs.readdirSync(dir); } catch { return; }
  for (const name of names) {
    const abs = path.join(dir, name);
    const rel = (prefix ? prefix + "/" : "") + name;
    let stat;
    try { stat = fs.statSync(abs); } catch { continue; }
    if (stat.isDirectory()) listOverlay(abs, rel, out);
    else if (!runtime.preservedRel(rel)) out.push(rel);
  }
}

function applyOverlay(runtimeDir) {
  const overlayDir = path.join(__dirname, "overlay");
  if (!fs.existsSync(overlayDir)) return { ok: true, skipped: true };
  const result = runtime.applyHostUpdate(runtimeDir, overlayDir);
  if (!result.ok) fail(result.message || "couldn't update the host");
  return result;
}

async function healthOk(port) {
  const hit = await httpGet(runtime.healthUrl(port));
  if (!hit || hit.status !== 200) return false;
  try {
    const body = JSON.parse(hit.body);
    return body.ok === true && body.app === "starparty-host";
  } catch {
    return false;
  }
}

async function whenHealthy(portGuess, readyFile) {
  const deadline = Date.now() + 180000;
  let port = portGuess;
  while (Date.now() < deadline) {
    if (quitting) throw new Error("quitting");
    try {
      const ready = runtime.readReadyPort(fs.readFileSync(readyFile, "utf8"));
      if (ready) port = ready;
    } catch { /* the host has not written the port yet */ }
    if (await healthOk(port)) return port;
    await sleep(400);
  }
  throw new Error("host-timeout");
}

function attachDesktopHeader(mainPort, desktopPort, installSecret) {
  const mainFilter = { urls: ["http://127.0.0.1:" + mainPort + "/*", "http://localhost:" + mainPort + "/*"] };
  session.defaultSession.webRequest.onBeforeSendHeaders(mainFilter, (details, callback) => {
    const headers = details.requestHeaders;
    headers["X-StarParty-Desktop"] = "1";
    delete headers["X-StarParty-Desktop-Secret"];
    delete headers["x-starparty-desktop-secret"];
    callback({ requestHeaders: headers });
  });
  // ws:// too: the ASIAIR SMB bridge (/smb-bridge) is a WebSocket on the desktop listener and needs the secret.
  const deskFilter = { urls: ["http://127.0.0.1:" + desktopPort + "/*", "http://localhost:" + desktopPort + "/*",
    "ws://127.0.0.1:" + desktopPort + "/*", "ws://localhost:" + desktopPort + "/*"] };
  session.defaultSession.webRequest.onBeforeSendHeaders(deskFilter, (details, callback) => {
    const headers = details.requestHeaders;
    headers["X-StarParty-Desktop"] = "1";
    headers["X-StarParty-Desktop-Secret"] = installSecret;
    callback({ requestHeaders: headers });
  });
}

async function clearSignIn() {
  try {
    const cookies = await session.defaultSession.cookies.get({});
    for (const cookie of cookies) {
      if (cookie.name !== "st_session" && cookie.name !== "st_boot") continue;
      const host = String(cookie.domain || "127.0.0.1").replace(/^\./, "");
      const url = (cookie.secure ? "https://" : "http://") + host + (cookie.path || "/");
      await session.defaultSession.cookies.remove(url, cookie.name);
    }
  } catch { /* the dialog still asks them to sign in */ }
}

async function injectSession(origin, token) {
  await session.defaultSession.cookies.set({
    url: origin + "/",
    name: "st_boot",
    value: token,
    path: "/",
    sameSite: "lax",
    httpOnly: false,
  });
  await session.defaultSession.cookies.set({
    url: origin + "/",
    name: "st_session",
    value: token,
    path: "/",
    sameSite: "lax",
    httpOnly: true,
  });
}

async function desktopAlive(port) {
  const challenge = crypto.randomBytes(16).toString("hex");
  const hit = await httpGet(runtime.healthUrl(port) + "?challenge=" + encodeURIComponent(challenge));
  if (!hit || hit.status !== 200) return false;
  try {
    return runtime.healthMacOk(JSON.parse(hit.body), secret, challenge, port);
  } catch {
    return false;
  }
}

async function waitForPortFile(file, budgetMs = 180000) {
  const deadline = Date.now() + budgetMs;
  while (Date.now() < deadline) {
    if (quitting) throw new Error("quitting");
    let text = "";
    try { text = fs.readFileSync(file, "utf8"); } catch { text = ""; }
    const candidate = runtime.readReadyPort(text);
    if (candidate && await desktopAlive(candidate)) return candidate;
    await sleep(200);
  }
  throw new Error("desktop-port");
}

function loopbackAuth(desktopOrigin) {
  return shell.loopbackAuthRequest(desktopOrigin, secret);
}

async function sessionIsValid(origin) {
  try {
    const cookies = await session.defaultSession.cookies.get({ url: origin + "/" });
    const token = cookies.find((cookie) => cookie.name === "st_session" || cookie.name === "st_boot");
    if (!token || !token.value) return false;
    const hit = await httpGet(origin + "/api/me", {
      Cookie: "st_session=" + token.value,
      Authorization: "Bearer " + token.value,
    });
    return !!(hit && hit.status === 200);
  } catch {
    return false;
  }
}

async function signInAndConnect(port, desktopPort) {
  const origin = "http://127.0.0.1:" + port;
  desktopOrigin = "http://127.0.0.1:" + desktopPort;
  attachDesktopHeader(port, desktopPort, secret);
  if (shell.shouldConnect(connectState, true)) {
    const spec = shell.asiairConnectRequest(desktopOrigin, secret);
    await postJson(spec.url, spec.headers, spec.body);
  }
  if (win && !quitting) {
    require("./calibration-picker").bindCalibrationPicker(ipcMain, dialog, win, desktopOrigin);
    const signedIn = await sessionIsValid(desktopOrigin) || await sessionIsValid(origin);
    await win.loadURL(desktopOrigin + (signedIn ? "/" : "/login"));
    win.setTitle(install.name);
    if (splash) await splash.noteHomeLoaded();
  }
}

function fail(message) {
  if (quitting) return;
  quitting = true;
  if (startedByUs && supervisor) supervisor.stop();
  dialog.showErrorBox(install.name, message);
  app.quit();
}

function bindWindowChrome(target) {
  ipcMain.removeAllListeners("starparty-night");
  ipcMain.removeAllListeners("starparty-window");
  ipcMain.on("starparty-night", (_event, on) => {
    if (process.platform !== "win32" || !target || target.isDestroyed()) return;
    target.setTitleBarOverlay(shell.titleBarOverlayColors(!!on));
  });
  ipcMain.on("starparty-window", (_event, action) => {
    if (!target || target.isDestroyed()) return;
    if (action === "minimize") target.minimize();
    else if (action === "maximize") {
      if (target.isMaximized()) target.unmaximize();
      else target.maximize();
    } else if (action === "close") target.close();
  });
}

function createWindow() {
  win = new BrowserWindow({
    width: 1280,
    height: 800,
    minWidth: 960,
    minHeight: 640,
    title: install.name,
    icon: ICON,
    backgroundColor: "#000000",
    ...shell.windowChrome(process.platform),
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      preload: path.join(__dirname, "preload.js"),
      devTools: false,
    },
  });
  if (process.platform === "win32") {
    win.setAppDetails({
      appId: install.id,
      relaunchCommand: `"${process.execPath}"`,
      relaunchDisplayName: install.name,
      appIconPath: ICON,
    });
  }
  bindWindowChrome(win);
  win.setMenuBarVisibility(false);
  win.removeMenu();
  win.on("page-title-updated", (event) => {
    event.preventDefault();
    if (win) win.setTitle(install.name);
  });
  win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  win.webContents.on("will-navigate", (event, url) => {
    let allowed = false;
    try {
      const parsed = new URL(url);
      allowed = parsed.protocol === "file:" || parsed.hostname === "127.0.0.1" || parsed.hostname === "localhost";
    } catch { allowed = false; }
    if (!allowed) event.preventDefault();
  });
  win.on("closed", () => { win = null; });
  if (splash) splash.attachWindow(win);
  if (updater) updater.attachWindow(win);
}

async function boot() {
  const plan = applyIsolation();
  if (!plan.ok) {
    fail(plan.message);
    return;
  }
  createWindow();
  try {
    if (splash) await splash.playLaunchIfNeeded(win);
  } catch { /* never trap the window on the splash */ }
  if (win) win.loadFile(path.join(__dirname, "starting.html"));
  try {
    secret = shell.ensureInstallSecret(app.getPath("userData"), fs);
  } catch {
    fail("Star Party could not save its sign-in on this PC.");
    return;
  }
  const home = hostHome();
  const portGuess = runtime.configuredPort(readJson(path.join(home, "config.json")));
  const readyFile = path.join(app.getPath("userData"), "ready-port.txt");
  const desktopPortFile = path.join(app.getPath("userData"), "desktop-port.txt");
  try {
    // A test copy must not attach to the real host that is already on 8741.
    if (!plan.isolated && await healthOk(portGuess)) {
      startedByUs = false;
      const desktopPort = await waitForPortFile(desktopPortFile, 3000);
      await signInAndConnect(portGuess, desktopPort);
      attached = true;
      return;
    }
    const { dir: runtimeDir, message } = lookupRuntime();
    if (!runtimeDir) {
      fail(message);
      return;
    }
    if (!applyOverlay(runtimeDir).ok) return;
    try { fs.rmSync(readyFile, { force: true }); } catch { /* none */ }
    try { fs.rmSync(desktopPortFile, { force: true }); } catch { /* none */ }
    const spec = shell.hostChildSpec({
      runtimeDir,
      exists: (file) => { try { return fs.existsSync(file); } catch { return false; } },
      secret,
      readyFile,
      desktopPortFile,
      env: process.env,
    });
    supervisor = shell.createSupervisor({
      spec,
      spawn(command, args, options) {
        const child = spawn(command, args, options);
        child.on("exit", () => {
          try { fs.rmSync(desktopPortFile, { force: true }); } catch { /* already gone */ }
          if (quitting || !attached) return;
          shell.noteCrash(connectState);
          setTimeout(() => {
            if (quitting) return;
            whenHealthy(portGuess, readyFile).then(async (next) => {
              const desktopPort = await waitForPortFile(desktopPortFile);
              return signInAndConnect(next, desktopPort);
            }).catch(() => {});
          }, 500);
        });
        return child;
      },
      kill: killChild,
      schedule: (fn) => setTimeout(fn, 400),
    });
    supervisor.start();
    startedByUs = true;
    const port = await whenHealthy(portGuess, readyFile);
    const desktopPort = await waitForPortFile(desktopPortFile);
    await signInAndConnect(port, desktopPort);
    attached = true;
  } catch (err) {
    if (quitting) return;
    const message = err && err.message === "auth"
      ? runtime.OLD_HOST
      : "The local host did not answer on this PC. See %LOCALAPPDATA%\\StarPartyHost\\logs\\host.log.";
    fail(message);
  }
}

function openTray(runtimeDir) {
  if (!ICON || tray) return;
  try { tray = new Tray(ICON); } catch { return; }
  tray.setToolTip(runtime.trayTooltip(!!startedByUs));
  tray.setContextMenu(Menu.buildFromTemplate([
    {
      label: "Check for Updates",
      click() { if (updater) updater.check(true); },
    },
    {
      label: "Restore previous host",
      click() {
        const result = runtimeDir ? runtime.restoreHost(runtimeDir) : { ok: false };
        const lines = [];
        if (result.ok) {
          lines.push("Restored the previous host files. Sign in again.");
          clearSignIn();
        } else lines.push(result.message || "Restore failed.");
        if (result.warnings && result.warnings.length) lines.push(result.warnings[0]);
        dialog.showMessageBox({ message: lines.join("\n") });
      },
    },
    {
      label: "Quit",
      click() {
        quitting = true;
        if (startedByUs && supervisor) supervisor.stop();
        app.quit();
      },
    },
  ]));
}

// Side-by-side test copies (QA) set STARPARTY_USER_DATA to their own folder, so they get their own
// sign-in secret, port files and single-instance lock and never attach to the installed app's window.
if (process.env.STARPARTY_USER_DATA) app.setPath("userData", process.env.STARPARTY_USER_DATA);

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => { if (win) { win.show(); win.focus(); } });
  app.whenReady().then(() => {
    splash = splashHost.startSplash({
      app,
      ipcMain,
      session,
      protocol,
      net,
      userDataDir: app.getPath("userData"),
    });
    if (process.argv.includes("--restore-host")) {
      const { dir, message } = lookupRuntime();
      const result = dir ? runtime.restoreHost(dir) : { ok: false, message };
      if (result.ok) clearSignIn();
      const extra = result.warnings && result.warnings.length ? "\n" + result.warnings[0] : "";
      dialog.showMessageBox({
        message: (result.ok ? "Restored the previous host files. Sign in again." : (result.message || "Restore failed.")) + extra,
      }).finally(() => app.quit());
      return;
    }
    boot().then(() => {
      try { openTray(lookupRuntime().dir); } catch { /* the window still works without a tray */ }
      try {
        updater = updaterHost.startUpdater({
          app,
          ipcMain,
          BrowserWindow,
          dialog,
          userDataDir: app.getPath("userData"),
          httpGet,
          getOrigin: () => desktopOrigin,
          getHeaders: () => ({
            "X-StarParty-Desktop": "1",
            "X-StarParty-Desktop-Secret": secret,
          }),
          fallbackVersion: "1.0.3.4",
          onQuitForUpdate() {
            quitting = true;
            if (startedByUs && supervisor) supervisor.stop();
            app.quit();
          },
        });
        if (win) updater.attachWindow(win);
      } catch { /* the window still works without the updater */ }
    });
  });
  app.on("before-quit", () => {
    quitting = true;
    if (startedByUs && supervisor) supervisor.stop();
  });
}
