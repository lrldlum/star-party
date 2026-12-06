"use strict";

// Plain Node so the launch rules can be tested without Electron.
// Paths stay Windows-shaped: the app runs on the TUF, the tests run on Linux.

const DEFAULT_RUNTIME = "C:\\StarParty\\StarPartyHost-60bb9dd3cb5b";

// Keep this list equal to overlay.js OVERLAY_MAP destinations. The build copies
// those sources from the checkout; a saved copy of app.py is what rolled the
// host back on the laptop.
const OVERLAY_FILES = [
  "app/host/core/app.py",
  "app/backend/app/webapp.py",
  "app/backend/app/party_logic.py",
  "app/host/asiair/smb_io.py",
];

const MISSING_RUNTIME =
  "Star Party could not find the host on this PC.\n\n" +
  "It looks for:\n" +
  DEFAULT_RUNTIME + "\n\n" +
  "That folder needs python\\pythonw.exe and launch_host.py (the package already on this laptop). " +
  "This installer does not include the Python runtime or CUDA. Unzip that package there, then open Star Party again.";

const OLD_HOST =
  "Star Party Host is already running from the older launcher, so this window cannot show the iPhone app yet. " +
  "Close that host window (the console, or the host page), then open Star Party again. Your frames stay on this PC.\n\n" +
  "After that, closing this window leaves the host running. Right-click the Star Party tray icon and choose Quit to stop it.";

function joinWin(dir, ...parts) {
  const root = String(dir || "").replace(/[\\/]+$/, "").replace(/\//g, "\\");
  return [root, ...parts].join("\\");
}

function runtimeCandidates({ envRuntime, runtimeFile } = {}) {
  const list = [];
  if (envRuntime && String(envRuntime).trim()) list.push(String(envRuntime).trim());
  if (runtimeFile && String(runtimeFile).trim()) list.push(String(runtimeFile).trim());
  list.push(DEFAULT_RUNTIME);
  return list;
}

function findRuntime(candidates, exists) {
  for (const dir of candidates) {
    if (!dir) continue;
    const root = String(dir).replace(/[\\/]+$/, "");
    const launch = joinWin(root, "launch_host.py");
    const pyw = joinWin(root, "python", "pythonw.exe");
    const py = joinWin(root, "python", "python.exe");
    if (exists(launch) && (exists(pyw) || exists(py))) return root.replace(/\//g, "\\");
  }
  return null;
}

function hostLaunchSpec(runtimeDir, exists) {
  const root = String(runtimeDir).replace(/[\\/]+$/, "");
  const pyw = joinWin(root, "python", "pythonw.exe");
  const command = exists(pyw) ? pyw : joinWin(root, "python", "python.exe");
  return {
    command,
    args: [joinWin(root, "launch_host.py"), "--no-browser"],
    windowsHide: true,
    stdio: "ignore",
  };
}

function desktopAuthRequest(origin, key) {
  const url = new URL("/api/auth/desktop", origin);
  if (url.search || url.username || url.password || url.hash) {
    throw new Error("desktop auth URL must not carry a query or credentials");
  }
  const href = url.toString();
  if (key && href.includes(String(key))) {
    throw new Error("desktop auth URL must not carry the host key");
  }
  return {
    url: href,
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-StarParty-Desktop": "1",
    },
    body: JSON.stringify({ key }),
  };
}

function healthUrl(port) {
  return "http://127.0.0.1:" + Number(port) + "/health";
}

function configuredPort(config) {
  const port = config && config.port;
  if (Number.isInteger(port) && port > 0 && port < 65536) return port;
  return 8741;
}

function readReadyPort(text) {
  const n = Number(String(text || "").trim());
  if (Number.isInteger(n) && n > 0 && n < 65536) return n;
  return null;
}

function overlayPlan(runtimeDir, overlayDir) {
  return OVERLAY_FILES.map((rel) => {
    const parts = rel.split("/");
    const to = joinWin(runtimeDir, ...parts);
    return { rel, from: joinWin(overlayDir, ...parts), to, backup: to + ".sp-previous" };
  });
}

function trayTooltip(startedByUs) {
  if (startedByUs) {
    return "Star Party is still running. Closing the window leaves the host on. Right-click this icon and choose Quit to stop it.";
  }
  return "Star Party is open. The host was already running and stays running after Quit.";
}

module.exports = {
  DEFAULT_RUNTIME,
  OVERLAY_FILES,
  MISSING_RUNTIME,
  OLD_HOST,
  joinWin,
  runtimeCandidates,
  findRuntime,
  hostLaunchSpec,
  desktopAuthRequest,
  healthUrl,
  configuredPort,
  readReadyPort,
  overlayPlan,
  trayTooltip,
};
