"use strict";

const crypto = require("node:crypto");
const path = require("node:path");
const runtime = require("./runtime");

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

function hostChildSpec({ runtimeDir, secret, readyFile, desktopPortFile, env, logsDir, home }) {
  const spec = runtime.hostLaunchSpec(runtimeDir);
  return {
    command: spec.command,
    args: spec.args.slice(),
    options: {
      cwd: String(runtimeDir),
      stdio: "ignore",
      detached: true,
      env: {
        ...(env || {}),
        STARPARTY_APP: String(runtimeDir),
        STARPARTY_HOME: home || (env && env.STARPARTY_HOME) || "",
        STARPARTY_LOGS: logsDir || (env && env.STARPARTY_LOGS) || "",
        PYTHONNOUSERSITE: "1",
        PYTHONDONTWRITEBYTECODE: "1",
        PYTHONPATH: [path.join(runtimeDir, "app"), path.join(runtimeDir, "app", "backend")].join(":"),
        STARPARTY_READY_FILE: readyFile || "",
        STARPARTY_DESKTOP_PORT_FILE: desktopPortFile || "",
        STARPARTY_DESKTOP: "1",
        STARPARTY_DESKTOP_SECRET: secret,
        STARPARTY_PLATFORM: "macos",
        STACK_BACKEND: (env && env.STACK_BACKEND) || "auto",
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

function windowChrome() {
  return {
    frame: true,
    titleBarStyle: "hiddenInset",
    trafficLightPosition: { x: 16, y: 18 },
    autoHideMenuBar: false,
  };
}

function menuTemplate(appName, extras) {
  const name = appName || "Star Party";
  const check = extras && extras.checkForUpdates;
  return [
    {
      label: name,
      submenu: [
        { role: "about" },
        {
          label: "Check for Updates…",
          click() { if (typeof check === "function") check(); },
        },
        { type: "separator" },
        { role: "hide" },
        { role: "hideOthers" },
        { role: "unhide" },
        { type: "separator" },
        { role: "quit" },
      ],
    },
    {
      label: "File",
      submenu: [
        { role: "close", accelerator: "Cmd+W" },
      ],
    },
    {
      label: "Edit",
      submenu: [
        { role: "undo" },
        { role: "redo" },
        { type: "separator" },
        { role: "cut" },
        { role: "copy" },
        { role: "paste" },
        { role: "selectAll" },
      ],
    },
    {
      label: "Window",
      submenu: [
        { role: "minimize" },
        { role: "zoom" },
        { type: "separator" },
        { role: "front" },
      ],
    },
  ];
}

module.exports = {
  ensureInstallSecret,
  hostChildSpec,
  createSupervisor,
  loopbackAuthRequest,
  asiairConnectRequest,
  shouldConnect,
  noteCrash,
  windowChrome,
  menuTemplate,
};
