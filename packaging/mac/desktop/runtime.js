"use strict";

// Launch rules for the bundled Mac host. No Electron here.

const crypto = require("node:crypto");
const path = require("node:path");

function bundledRuntime(resourcesPath) {
  return path.join(String(resourcesPath || ""), "runtime");
}

function pythonBinary(runtimeDir) {
  return path.join(String(runtimeDir || ""), "python", "bin", "python3");
}

function launchScript(runtimeDir) {
  return path.join(String(runtimeDir || ""), "launch_host.py");
}

function findRuntime(candidates, exists) {
  for (const dir of candidates || []) {
    if (!dir) continue;
    const root = String(dir).replace(/\/+$/, "");
    if (exists(launchScript(root)) && exists(pythonBinary(root))) return root;
  }
  return null;
}

function runtimeCandidates({ envRuntime, bundled }) {
  const list = [];
  if (envRuntime && String(envRuntime).trim()) list.push(String(envRuntime).trim());
  // STARPARTY_USER_DATA only moves writable folders. The bundled runtime stays
  // inside Contents/Resources/runtime unless STARPARTY_RUNTIME names another tree.
  if (bundled) list.push(bundled);
  return list;
}

function missingRuntime(candidates) {
  return "Star Party could not find its built-in host.\n\n" +
    "Folders checked\n" + (candidates || []).join("\n") + "\n\n" +
    "Reinstall Star Party from the disk image. The app carries its own Python runtime.";
}

function hostLaunchSpec(runtimeDir) {
  return {
    command: pythonBinary(runtimeDir),
    args: [launchScript(runtimeDir), "--no-browser"],
    stdio: "ignore",
    detached: true,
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

function healthMacOk(body, secret, challenge, port) {
  if (!body || body.app !== "starparty-host") return false;
  if (!secret || !challenge || !body.desktop_nonce || !body.desktop_mac) return false;
  const listener = port == null ? body.desktop_port : port;
  if (listener == null || listener === "") return false;
  const mac = crypto.createHmac("sha256", String(secret))
    .update(String(challenge) + String(body.desktop_nonce) + String(listener))
    .digest("hex");
  const got = Buffer.from(String(body.desktop_mac));
  const expect = Buffer.from(mac);
  if (got.length !== expect.length) return false;
  return crypto.timingSafeEqual(got, expect);
}

function stopPlan(pid) {
  return { pid: Number(pid), signal: "SIGTERM", group: true };
}

function stackBackendForArch(arch) {
  return arch === "x64" ? "cpu" : "auto";
}

module.exports = {
  bundledRuntime,
  pythonBinary,
  launchScript,
  findRuntime,
  runtimeCandidates,
  missingRuntime,
  hostLaunchSpec,
  healthUrl,
  configuredPort,
  readReadyPort,
  healthMacOk,
  stopPlan,
  stackBackendForArch,
};
