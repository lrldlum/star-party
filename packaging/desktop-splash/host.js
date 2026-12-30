"use strict";

// Electron wiring for the desktop splash. Policy lives in controller.js so
// unit tests can cover first launch, idle replay, and Sign Out without a window.

const fs = require("fs");
const path = require("path");
const { pathToFileURL } = require("url");
const policy = require("./policy");
const storeApi = require("./store");
const { createSplashController } = require("./controller");
const { overlayScript, homeFadeScript } = require("./overlay");

function splashDir() {
  return __dirname;
}

function videoPath() {
  return path.join(splashDir(), policy.SPLASH_ASSET_NAME);
}

function htmlPath() {
  return path.join(splashDir(), "splash.html");
}

function videoUrl() {
  return policy.SPLASH_PROTOCOL + "://intro/" + policy.SPLASH_ASSET_NAME;
}

function registerScheme(protocol) {
  if (!protocol || typeof protocol.registerSchemesAsPrivileged !== "function") return;
  protocol.registerSchemesAsPrivileged([{
    scheme: policy.SPLASH_PROTOCOL,
    privileges: {
      standard: true,
      secure: true,
      supportFetchAPI: true,
      stream: true,
      corsEnabled: true,
    },
  }]);
}

function handleProtocol(protocol, net) {
  if (!protocol || typeof protocol.handle !== "function") return;
  protocol.handle(policy.SPLASH_PROTOCOL, (request) => {
    try {
      const parsed = new URL(request.url);
      const name = path.basename(parsed.pathname || "");
      const file = name === "splash.html" ? htmlPath() : name === policy.SPLASH_ASSET_NAME ? videoPath() : "";
      if (!file || !fs.existsSync(file)) return new Response("missing", { status: 404 });
      if (net && typeof net.fetch === "function") return net.fetch(pathToFileURL(file).toString());
      const body = fs.readFileSync(file);
      const type = name.endsWith(".mp4") ? "video/mp4" : "text/html; charset=utf-8";
      return new Response(body, { headers: { "content-type": type } });
    } catch {
      return new Response("error", { status: 500 });
    }
  });
}

function startSplash(options) {
  const {
    app,
    ipcMain,
    session,
    protocol,
    net,
    userDataDir,
    now = () => Date.now(),
  } = options || {};

  handleProtocol(protocol, net);

  const disk = {
    read() { return storeApi.readState(userDataDir); },
    write(next) { return storeApi.writeState(userDataDir, next); },
  };
  const controller = createSplashController({ store: disk, now });
  let win = null;
  let bound = null;
  let heartbeat = null;
  let launchWait = null;
  let overlayPlaying = false;
  let homeFadePending = false;

  function windowAlive() {
    return win && !win.isDestroyed();
  }

  function isForeground() {
    if (!windowAlive()) return false;
    try {
      if (!win.isVisible() || win.isMinimized()) return false;
      return win.isFocused();
    } catch {
      return false;
    }
  }

  function persistBackground() {
    controller.onBackground();
  }

  function startHeartbeat() {
    stopHeartbeat();
    heartbeat = setInterval(() => {
      if (isForeground()) controller.heartbeat();
    }, 15000);
    if (heartbeat && typeof heartbeat.unref === "function") heartbeat.unref();
  }

  function stopHeartbeat() {
    if (heartbeat) clearInterval(heartbeat);
    heartbeat = null;
  }

  function resolveLaunch() {
    if (launchWait) {
      const done = launchWait;
      launchWait = null;
      done();
    }
  }

  async function playLaunchPage() {
    if (!windowAlive()) return;
    try { win.setBackgroundColor("#000000"); } catch { /* keep going */ }
    await win.loadFile(htmlPath());
  }

  async function playOverlay() {
    if (!windowAlive()) return;
    overlayPlaying = true;
    try { win.setBackgroundColor("#000000"); } catch { /* keep going */ }
    try {
      await win.webContents.executeJavaScript(overlayScript(videoUrl()), true);
    } catch {
      controller.dismiss("error");
      controller.finish();
      overlayPlaying = false;
      resolveLaunch();
    }
  }

  async function fadeHome() {
    if (!windowAlive()) return;
    homeFadePending = false;
    try {
      await win.webContents.executeJavaScript(homeFadeScript(), true);
    } catch { /* Home still shows */ }
    try { win.setBackgroundColor("#04080E"); } catch { /* keep going */ }
  }

  function finishPlayback(reason) {
    if (!controller.playing && !overlayPlaying && !launchWait) return;
    controller.dismiss(reason || "complete");
    controller.finish();
    overlayPlaying = false;
    homeFadePending = true;
    resolveLaunch();
  }

  function bindWindow(target) {
    win = target;
    if (!windowAlive() || bound === target) return;
    bound = target;
    const onBackground = () => persistBackground();
    const onForeground = () => {
      const decision = controller.onForeground();
      if (decision.play) {
        playOverlay().catch(() => finishPlayback("error"));
      }
    };
    win.on("blur", onBackground);
    win.on("hide", onBackground);
    win.on("minimize", onBackground);
    win.on("focus", onForeground);
    win.on("show", onForeground);
    win.on("restore", onForeground);
    win.on("close", () => persistBackground());
    win.webContents.on("did-finish-load", () => {
      if (homeFadePending) fadeHome().catch(() => {});
    });
    startHeartbeat();
  }

  function watchAuth() {
    if (!session || !session.defaultSession || !session.defaultSession.webRequest) return;
    const filter = { urls: ["http://127.0.0.1/*", "http://localhost/*"] };
    session.defaultSession.webRequest.onCompleted(filter, (details) => {
      const method = String(details.method || "GET").toUpperCase();
      if (method !== "POST") return;
      if (policy.isLogoutUrl(details.url) && details.statusCode >= 200 && details.statusCode < 400) {
        controller.onSignedOut();
        return;
      }
      if (policy.isSignInUrl(details.url) && details.statusCode >= 200 && details.statusCode < 400) {
        const decision = controller.onSignedIn();
        if (decision.play) playOverlay().catch(() => finishPlayback("error"));
      }
    });
  }

  if (ipcMain) {
    ipcMain.removeAllListeners("starparty-splash-dismiss");
    ipcMain.on("starparty-splash-dismiss", (_event, reason) => {
      finishPlayback(String(reason || "skip"));
    });
  }

  if (app && typeof app.on === "function") {
    app.on("before-quit", () => {
      persistBackground();
      stopHeartbeat();
    });
  }

  watchAuth();

  return {
    controller,
    htmlPath,
    videoPath,
    attachWindow: bindWindow,
    async playLaunchIfNeeded(target) {
      if (target) bindWindow(target);
      const decision = controller.launchDecision();
      if (!decision.play) return decision;
      const waited = new Promise((resolve) => { launchWait = resolve; });
      const timeout = setTimeout(() => finishPlayback("timeout"), policy.SPLASH_TIMEOUT_MS + 1500);
      try {
        await playLaunchPage();
      } catch {
        finishPlayback("error");
      }
      await waited;
      clearTimeout(timeout);
      return decision;
    },
    noteHomeLoaded() {
      if (homeFadePending) return fadeHome();
      return Promise.resolve();
    },
    shouldAllowFileNavigation(url) {
      try {
        const parsed = new URL(url);
        return parsed.protocol === "file:" || parsed.protocol === policy.SPLASH_PROTOCOL + ":";
      } catch {
        return false;
      }
    },
  };
}

module.exports = {
  registerScheme,
  startSplash,
  splashDir,
  videoPath,
  htmlPath,
  videoUrl,
};
