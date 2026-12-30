"use strict";

// Native macOS window. The Python host is a hidden child. No Terminal, no host key.

const { app, BrowserWindow, Menu, dialog, ipcMain, session, protocol, net } = require("electron");
const crypto = require("node:crypto");
const fs = require("fs");
const http = require("http");
const os = require("os");
const path = require("path");
const { spawn } = require("child_process");
const paths = require("./paths");
const runtime = require("./runtime");
const shell = require("./shell");
const updaterHost = require("./updater-load").loadHost();
const splashHost = require("./splash-load").loadHost();
splashHost.registerScheme(protocol);

const HOME = paths.homeDir(process.env, os.homedir());
const plan = paths.isolationPlan(process.env, HOME);
if (plan.env !== process.env) Object.assign(process.env, plan.env);

app.setName("Star Party");
app.setPath("userData", paths.userDataDir(process.env, HOME));

let win = null;
let quitting = false;
let supervisor = null;
let startedByUs = false;
let secret = "";
let desktopOrigin = "";
let updater = null;
let splash = null;
const connectState = { connected: false };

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
  const planStop = runtime.stopPlan(child.pid);
  try { process.kill(-planStop.pid, planStop.signal); } catch {
    try { process.kill(planStop.pid, planStop.signal); } catch { /* already gone */ }
  }
  setTimeout(() => {
    try { process.kill(-planStop.pid, "SIGKILL"); } catch {
      try { process.kill(planStop.pid, "SIGKILL"); } catch { /* gone */ }
    }
  }, 2500);
}

function resourcesPath() {
  if (process.resourcesPath) return process.resourcesPath;
  return path.join(__dirname, "resources");
}

function lookupRuntime() {
  const folders = runtime.runtimeCandidates({
    envRuntime: process.env.STARPARTY_RUNTIME,
    bundled: runtime.bundledRuntime(resourcesPath()),
  });
  const dir = runtime.findRuntime(folders, (file) => {
    try { return fs.existsSync(file); } catch { return false; }
  });
  return { dir, message: dir ? "" : runtime.missingRuntime(folders) };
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
    } catch { /* not written yet */ }
    if (await healthOk(port)) return port;
    await sleep(400);
  }
  throw new Error("host-timeout");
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

function attachDesktopHeader(mainPort, desktopPort, installSecret) {
  const mainFilter = { urls: ["http://127.0.0.1:" + mainPort + "/*", "http://localhost:" + mainPort + "/*"] };
  session.defaultSession.webRequest.onBeforeSendHeaders(mainFilter, (details, callback) => {
    const headers = details.requestHeaders;
    headers["X-StarParty-Desktop"] = "1";
    delete headers["X-StarParty-Desktop-Secret"];
    callback({ requestHeaders: headers });
  });
  const deskFilter = { urls: [
    "http://127.0.0.1:" + desktopPort + "/*", "http://localhost:" + desktopPort + "/*",
    "ws://127.0.0.1:" + desktopPort + "/*", "ws://localhost:" + desktopPort + "/*",
  ] };
  session.defaultSession.webRequest.onBeforeSendHeaders(deskFilter, (details, callback) => {
    const headers = details.requestHeaders;
    headers["X-StarParty-Desktop"] = "1";
    headers["X-StarParty-Desktop-Secret"] = installSecret;
    callback({ requestHeaders: headers });
  });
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

async function signInAndConnect(port, desktopPort) {
  const origin = "http://127.0.0.1:" + port;
  desktopOrigin = "http://127.0.0.1:" + desktopPort;
  const authSpec = shell.loopbackAuthRequest(desktopOrigin, secret);
  const auth = await postJson(authSpec.url, authSpec.headers, authSpec.body);
  if (!auth || auth.status !== 200) throw new Error("auth");
  let token = "";
  try { token = JSON.parse(auth.body).token; } catch { token = ""; }
  if (!token) throw new Error("auth");
  await injectSession(origin, token);
  await injectSession(desktopOrigin, token);
  attachDesktopHeader(port, desktopPort, secret);
  if (shell.shouldConnect(connectState, true)) {
    const spec = shell.asiairConnectRequest(desktopOrigin, secret);
    await postJson(spec.url, spec.headers, spec.body);
  }
  if (win && !quitting) {
    require("./calibration-picker").bindCalibrationPicker(ipcMain, dialog, win, desktopOrigin);
    await win.loadURL(desktopOrigin + "/");
    win.setTitle("Star Party");
    if (splash) await splash.noteHomeLoaded();
  }
}

function fail(message) {
  if (quitting) return;
  quitting = true;
  if (startedByUs && supervisor) supervisor.stop();
  dialog.showErrorBox("Star Party", message);
  app.quit();
}

function createWindow() {
  win = new BrowserWindow({
    width: 1280,
    height: 800,
    minWidth: 960,
    minHeight: 640,
    title: "Star Party",
    backgroundColor: "#000000",
    ...shell.windowChrome(),
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      preload: path.join(__dirname, "preload.js"),
      devTools: false,
    },
  });
  win.on("page-title-updated", (event) => {
    event.preventDefault();
    if (win) win.setTitle("Star Party");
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
    }
  });
  win.on("closed", () => { win = null; });
  if (splash) splash.attachWindow(win);
  if (updater) updater.attachWindow(win);
}

function showWindow() {
  if (!win) createWindow();
  else {
    win.show();
    win.focus();
  }
}

async function boot() {
  if (!plan.ok) {
    fail(plan.message || "Star Party could not prepare its folders.");
    return;
  }
  fs.mkdirSync(paths.userDataDir(process.env, HOME), { recursive: true });
  fs.mkdirSync(paths.hostHome(process.env, HOME), { recursive: true });
  fs.mkdirSync(paths.hostLogs(process.env, HOME), { recursive: true });
  createWindow();
  try {
    if (splash) await splash.playLaunchIfNeeded(win);
  } catch { /* never trap the window on the splash */ }
  if (win) win.loadFile(path.join(__dirname, "starting.html"));
  try {
    secret = shell.ensureInstallSecret(app.getPath("userData"), fs);
  } catch {
    fail("Star Party could not save its sign-in on this Mac.");
    return;
  }
  const home = paths.hostHome(process.env, HOME);
  const portGuess = runtime.configuredPort(readJson(path.join(home, "config.json")));
  const readyFile = path.join(app.getPath("userData"), "ready-port.txt");
  const desktopPortFile = path.join(app.getPath("userData"), "desktop-port.txt");
  try {
    if (!plan.isolated && await healthOk(portGuess)) {
      startedByUs = false;
      const desktopPort = await waitForPortFile(desktopPortFile, 3000);
      await signInAndConnect(portGuess, desktopPort);
      return;
    }
    const { dir: runtimeDir, message } = lookupRuntime();
    if (!runtimeDir) {
      fail(message);
      return;
    }
    try { fs.rmSync(readyFile, { force: true }); } catch { /* none */ }
    try { fs.rmSync(desktopPortFile, { force: true }); } catch { /* none */ }
    const spec = shell.hostChildSpec({
      runtimeDir,
      secret,
      readyFile,
      desktopPortFile,
      env: process.env,
      logsDir: paths.hostLogs(process.env, HOME),
      home,
    });
    supervisor = shell.createSupervisor({
      spec,
      spawn(command, args, options) {
        const child = spawn(command, args, options);
        child.on("exit", () => {
          try { fs.rmSync(desktopPortFile, { force: true }); } catch { /* already gone */ }
          if (quitting) return;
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
  } catch (err) {
    if (quitting) return;
    const logs = paths.hostLogs(process.env, HOME);
    fail("The local host did not answer on this Mac. See " + logs + "/host.log.");
  }
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => showWindow());
  app.whenReady().then(() => {
    splash = splashHost.startSplash({
      app,
      ipcMain,
      session,
      protocol,
      net,
      userDataDir: app.getPath("userData"),
    });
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
    Menu.setApplicationMenu(Menu.buildFromTemplate(shell.menuTemplate("Star Party", {
      checkForUpdates() { if (updater) updater.check(true); },
    })));
    return boot().then(() => { if (win && updater) updater.attachWindow(win); });
  });
  app.on("activate", () => showWindow());
  app.on("before-quit", () => {
    quitting = true;
    if (startedByUs && supervisor) supervisor.stop();
  });
  app.on("window-all-closed", () => {
    // Standard macOS: closing the window leaves the app in the Dock until Cmd+Q.
  });
}
