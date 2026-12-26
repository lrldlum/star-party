"use strict";

// Launch rules for the one Windows app. No Electron here, so the tests can
// start a fake host, crash it, and quit it.

const crypto = require("node:crypto");
const path = require("node:path");
const fs = require("node:fs");
const runtime = require("./runtime");

const COLOR_DEFAULT = "full";

const SIDEBAR = [
  { id: "tonight", label: "Tonight", href: "/tonight" },
  { id: "sky", label: "Sky", href: "/sky" },
  { id: "dashboard", label: "Dashboard", href: "/host/dashboard" },
  { id: "live", label: "Live View", href: "/party", live: true },
  { id: "party", label: "Party", href: "/party" },
  { id: "asiair", label: "ASIAIR", href: "/asiair" },
  { id: "uploads", label: "Uploads/Members", href: "/capture" },
  { id: "stacks", label: "Stacks", href: "/library" },
  { id: "settings", label: "Settings", href: "/profile" },
  { id: "bortle", label: "Bortle", href: "/static/host/bortle.html?embed=1" },
];

function ensureInstallSecret(dir, io) {
  const file = path.join(dir, "install-secret.json");
  try {
    const cur = JSON.parse(io.readFileSync(file, "utf8"));
    if (cur && typeof cur.secret === "string" && cur.secret.length >= 32) return cur.secret;
  } catch { /* first launch */ }
  const bytes = io.randomBytes ? io.randomBytes(32) : crypto.randomBytes(32);
  const secret = Buffer.from(bytes).toString("base64url");
  if (io.mkdirSync) io.mkdirSync(dir, { recursive: true });
  const payload = JSON.stringify({ secret }) + "\n";
  if (payload.includes("host_key")) throw new Error("install secret must not be the host key");
  io.writeFileSync(file, payload, { mode: 0o600 });
  return secret;
}

function hostChildSpec({ runtimeDir, exists, secret, readyFile, desktopPortFile, env }) {
  const spec = runtime.hostLaunchSpec(runtimeDir, exists);
  return {
    command: spec.command,
    args: spec.args.slice(),
    options: {
      cwd: String(runtimeDir),
      windowsHide: true,
      stdio: "ignore",
      env: {
        ...(env || {}),
        STARPARTY_APP: String(runtimeDir),
        PYTHONNOUSERSITE: "1",
        STARPARTY_READY_FILE: readyFile || "",
        STARPARTY_DESKTOP_PORT_FILE: desktopPortFile || "",
        STARPARTY_DESKTOP: "1",
        STARPARTY_DESKTOP_VARIANT: fs.existsSync(path.join(path.dirname(process.execPath), "starparty.test")) ? "test" : "prod",
        STARPARTY_DESKTOP_SECRET: secret,
      },
    },
  };
}

function createSupervisor({ spawn, spec, kill, schedule }) {
  const later = schedule || ((fn) => fn());
  let child = null;
  let quitting = false;
  let starts = 0;

  function start() {
    if (quitting) return null;
    starts += 1;
    const current = spawn(spec.command, spec.args, spec.options);
    child = current;
    if (current && current.on) {
      current.on("exit", () => {
        if (child === current) child = null;
        if (!quitting) later(() => { if (!quitting) start(); });
      });
    }
    return current;
  }

  function stop() {
    quitting = true;
    const current = child;
    child = null;
    if (current && kill) kill(current);
  }

  return {
    start,
    stop,
    get starts() { return starts; },
    get quitting() { return quitting; },
    get child() { return child; },
  };
}

function stopCommand(pid, platform) {
  if (platform === "win32") {
    return { file: "taskkill", args: ["/PID", String(pid), "/T", "/F"], windowsHide: true };
  }
  return { pid: Number(pid), signal: "SIGTERM" };
}

function loopbackRequest(origin, pathname, secret) {
  const url = new URL(pathname, origin);
  if (url.search || url.username || url.password || url.hash) {
    throw new Error("loopback URL must not carry a query or credentials");
  }
  const href = url.toString();
  if (secret && href.includes(String(secret))) {
    throw new Error("loopback URL must not carry the install secret");
  }
  return {
    url: href,
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-StarParty-Desktop": "1",
      "X-StarParty-Desktop-Secret": secret,
    },
    body: "{}",
  };
}

function loopbackAuthRequest(origin, secret) {
  return loopbackRequest(origin, "/api/auth/desktop", secret);
}

function asiairConnectRequest(origin, secret) {
  return loopbackRequest(origin, "/host/api/asiair/connect", secret);
}

function shouldConnect(state, healthOk) {
  if (!healthOk || state.connected) return false;
  state.connected = true;
  return true;
}

function noteCrash(state) {
  state.connected = false;
}

function windowChrome(platform) {
  const win32 = platform === "win32";
  return {
    frame: false,
    titleBarStyle: "hidden",
    titleBarOverlay: win32 ? titleBarOverlayColors(false) : false,
    autoHideMenuBar: true,
  };
}

function titleBarOverlayColors(night) {
  return night
    ? { color: "#000000", symbolColor: "#FF0000", height: 32 }
    : { color: "#070C13", symbolColor: "#EEF3F8", height: 32 };
}

function desktopChromeHtml() {
  const links = SIDEBAR.map((item) => {
    const live = item.live ? ' data-live="current"' : "";
    return `<a data-nav="${item.id}" href="${item.href}"${live}>${item.label}</a>`;
  }).join("");
  return `<nav id="starparty-sidebar" data-testid="desktop-sidebar" data-color-default="${COLOR_DEFAULT}" aria-label="Star Party">${links}</nav>`;
}

module.exports = {
  COLOR_DEFAULT,
  SIDEBAR,
  ensureInstallSecret,
  hostChildSpec,
  createSupervisor,
  stopCommand,
  loopbackAuthRequest,
  asiairConnectRequest,
  shouldConnect,
  noteCrash,
  desktopChromeHtml,
  windowChrome,
  titleBarOverlayColors,
};
