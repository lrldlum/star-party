"use strict";

// Local-host mode. The default Windows app entry is client-main.js.
// STARPARTY_MODE=host loads this file. The client installer does not ship it.

const { app, BrowserWindow, Tray, Menu, dialog, ipcMain, session, net, protocol } = require("electron");
const fs = require("fs");
const http = require("http");
const path = require("path");
const { spawn } = require("child_process");
const runtime = require("./runtime");
const shell = require("./shell");
app.commandLine.appendSwitch("disable-features", "CalculateNativeWinOcclusion");
const updaterHost = require("./updater-load").loadHost();
const splashHost = require("./splash-load").loadHost();
splashHost.registerScheme(protocol);

const ICON = path.join(__dirname, process.platform === "win32" ? "starparty_app.ico" : "starparty_app_icon.png");

let win = null;
let tray = null;
let hostChild = null;
let startedByUs = false;
let quitting = false;
let desktopOrigin = "";
let updater = null;
let splash = null;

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
  try {
    return JSON.parse(fs.readFileSync(file, "utf8"));
  } catch {
    return null;
  }
}

function httpGet(url, headers, ms = 2500) {
  return new Promise((resolve) => {
    const req = http.get(url, { timeout: ms, headers: headers || {} }, (res) => {
      const chunks = [];
      res.on("data", (c) => chunks.push(c));
      res.on("end", () => {
        resolve({ status: res.statusCode || 0, headers: res.headers, body: Buffer.concat(chunks).toString("utf8") });
      });
    });
    req.on("error", () => resolve(null));
    req.on("timeout", () => { req.destroy(); resolve(null); });
  });
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function stopPid(pid) {
  if (!pid) return;
  if (process.platform === "win32") {
    spawn("taskkill", ["/PID", String(pid), "/T", "/F"], { windowsHide: true, stdio: "ignore" });
  } else {
    try { process.kill(pid); } catch { /* already gone */ }
  }
}

function stopHost() {
  const child = hostChild;
  hostChild = null;
  if (child && child.pid) stopPid(child.pid);
  const pidFile = path.join(app.getPath("userData"), "host.pid");
  let remembered = null;
  try { remembered = Number(fs.readFileSync(pidFile, "utf8").trim()); } catch { /* none */ }
  if (remembered && (!child || remembered !== child.pid)) stopPid(remembered);
  try { fs.rmSync(pidFile, { force: true }); } catch { /* none */ }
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

function applyOverlay(runtimeDir) {
  const overlayDir = path.join(__dirname, "overlay");
  if (!fs.existsSync(overlayDir)) return;
  for (const row of runtime.overlayPlan(runtimeDir, overlayDir)) {
    if (!fs.existsSync(row.from)) continue;
    fs.mkdirSync(path.dirname(row.to), { recursive: true });
    if (fs.existsSync(row.to) && !fs.existsSync(row.backup)) {
      fs.copyFileSync(row.to, row.backup);
    }
    fs.copyFileSync(row.from, row.to);
  }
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

async function phoneUiReady(port) {
  const hit = await httpGet("http://127.0.0.1:" + port + "/", { "X-StarParty-Desktop": "1" });
  return !!(hit && hit.status === 200 && hit.body.includes("starparty-desktop"));
}

async function ensureHost() {
  const plan = applyIsolation();
  if (!plan.ok) {
    dialog.showErrorBox("Star Party", plan.message);
    throw new Error("isolated-home");
  }
  const home = hostHome();
  const portGuess = runtime.configuredPort(readJson(path.join(home, "config.json")));
  if (!plan.isolated && await healthOk(portGuess)) {
    if (await phoneUiReady(portGuess)) {
      startedByUs = false;
      return portGuess;
    }
    dialog.showErrorBox("Star Party", runtime.OLD_HOST);
    throw new Error("old-host");
  }
  const { dir: runtimeDir, message } = lookupRuntime();
  if (!runtimeDir) {
    dialog.showErrorBox("Star Party", message);
    throw new Error("runtime-missing");
  }
  applyOverlay(runtimeDir);
  const spec = runtime.hostLaunchSpec(runtimeDir, (file) => {
    try { return fs.existsSync(file); } catch { return false; }
  });
  const readyFile = path.join(app.getPath("userData"), "ready-port.txt");
  try { fs.rmSync(readyFile, { force: true }); } catch { /* none */ }
  hostChild = spawn(spec.command, spec.args, {
    cwd: runtimeDir,
    windowsHide: true,
    stdio: "ignore",
    env: {
      ...process.env,
      STARPARTY_APP: runtimeDir,
      PYTHONNOUSERSITE: "1",
      STARPARTY_READY_FILE: readyFile,
      STARPARTY_DESKTOP: "1",
    },
  });
  startedByUs = true;
  try {
    fs.writeFileSync(path.join(app.getPath("userData"), "host.pid"), String(hostChild.pid));
  } catch { /* tray Quit still stops the child we hold */ }
  const deadline = Date.now() + 180000;
  let port = portGuess;
  while (Date.now() < deadline) {
    if (hostChild.exitCode !== null) {
      dialog.showErrorBox(
        "Star Party",
        "The local host stopped before it was ready (exit " + hostChild.exitCode + "). " +
        "See %LOCALAPPDATA%\\StarPartyHost\\logs\\host.log.",
      );
      throw new Error("host-exited");
    }
    try {
      const ready = runtime.readReadyPort(fs.readFileSync(readyFile, "utf8"));
      if (ready) port = ready;
    } catch { /* not written yet */ }
    if (await healthOk(port)) return port;
    await sleep(400);
  }
  dialog.showErrorBox(
    "Star Party",
    "The local host did not answer on 127.0.0.1. See %LOCALAPPDATA%\\StarPartyHost\\logs\\host.log.",
  );
  throw new Error("host-timeout");
}

function postDesktopAuth(origin, key) {
  const reqSpec = runtime.desktopAuthRequest(origin, key);
  return new Promise((resolve, reject) => {
    const req = net.request({ method: reqSpec.method, url: reqSpec.url, session: session.defaultSession });
    for (const [name, value] of Object.entries(reqSpec.headers)) req.setHeader(name, value);
    const chunks = [];
    req.on("response", (res) => {
      res.on("data", (chunk) => chunks.push(chunk));
      res.on("end", () => {
        if (res.statusCode !== 200) {
          reject(new Error("desktop auth failed"));
          return;
        }
        try { resolve(JSON.parse(Buffer.concat(chunks).toString("utf8"))); }
        catch (err) { reject(err); }
      });
    });
    req.on("error", reject);
    req.end(reqSpec.body);
  });
}

async function signIn(origin) {
  const secrets = readJson(path.join(hostHome(), "secrets.json"));
  const key = secrets && secrets.host_key;
  if (!key) {
    dialog.showErrorBox(
      "Star Party",
      "The host is running, but secrets.json has no host key. It lives under %LOCALAPPDATA%\\StarPartyHost.",
    );
    throw new Error("no-key");
  }
  const body = await postDesktopAuth(origin, key);
  if (!body || typeof body.token !== "string" || !body.token) throw new Error("no-token");
  return body.token;
}

async function injectSession(origin, token) {
  await session.defaultSession.cookies.set({
    url: origin + "/",
    name: "st_boot",
    value: token,
    path: "/",
    sameSite: "lax",
  });
}

function attachDesktopHeader(port) {
  const filter = { urls: ["http://127.0.0.1:" + port + "/*", "http://localhost:" + port + "/*"] };
  session.defaultSession.webRequest.onBeforeSendHeaders(filter, (details, callback) => {
    const headers = details.requestHeaders;
    headers["X-StarParty-Desktop"] = "1";
    callback({ requestHeaders: headers });
  });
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
    minWidth: 900,
    minHeight: 640,
    title: "Star Party",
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
  bindWindowChrome(win);
  win.setMenuBarVisibility(false);
  win.removeMenu();
  win.on("page-title-updated", (event) => {
    event.preventDefault();
    win.setTitle("Star Party");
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
  win.on("close", (event) => {
    if (!quitting) {
      event.preventDefault();
      win.hide();
      if (tray) tray.setToolTip(runtime.trayTooltip(startedByUs));
    }
  });
  if (splash) splash.attachWindow(win);
  if (updater) updater.attachWindow(win);
}

function createTray() {
  tray = new Tray(ICON);
  tray.setToolTip(runtime.trayTooltip(startedByUs));
  const quitLabel = startedByUs ? "Quit and stop the host" : "Quit";
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: "Open Star Party", click: () => { if (win) { win.show(); win.focus(); } } },
    { label: "Check for Updates", click: () => { if (updater) updater.check(true); } },
    { type: "separator" },
    {
      label: quitLabel,
      click: () => {
        quitting = true;
        if (startedByUs) stopHost();
        app.quit();
      },
    },
  ]));
  tray.on("double-click", () => { if (win) { win.show(); win.focus(); } });
}

async function boot() {
  createWindow();
  try {
    if (splash) await splash.playLaunchIfNeeded(win);
  } catch { /* never trap the window on the splash */ }
  if (win) win.loadFile(path.join(__dirname, "starting.html"));
  try {
    const port = await ensureHost();
    const origin = "http://127.0.0.1:" + port;
    desktopOrigin = origin;
    attachDesktopHeader(port);
    createTray();
    require("./calibration-picker").bindCalibrationPicker(ipcMain, dialog, win, origin);
    await win.loadURL(origin + "/login");
    win.setTitle("Star Party");
    if (splash) await splash.noteHomeLoaded();
  } catch {
    if (!quitting) {
      quitting = true;
      if (startedByUs) stopHost();
      app.quit();
    }
  }
}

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
    try {
      updater = updaterHost.startUpdater({
        app,
        ipcMain,
        BrowserWindow,
        dialog,
        userDataDir: app.getPath("userData"),
        httpGet,
        getOrigin: () => desktopOrigin,
        getHeaders: () => ({}),
        fallbackVersion: "1.0.3.4",
        onQuitForUpdate() {
          quitting = true;
          if (startedByUs) stopHost();
          app.quit();
        },
      });
    } catch { /* the window still works without the updater */ }
    return boot().then(() => { if (win && updater) updater.attachWindow(win); });
  });
  app.on("before-quit", () => {
    quitting = true;
    if (startedByUs) stopHost();
  });
}
