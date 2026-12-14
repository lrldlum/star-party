"use strict";

const crypto = require("node:crypto");
const fs = require("node:fs");
const nodePath = require("node:path");

// Plain Node so the launch rules can be tested without Electron.
// Paths stay Windows-shaped: the app runs on the TUF, the tests run on Linux.

const DEFAULT_RUNTIME = "C:\\StarParty\\StarPartyHost-60bb9dd3cb5b";

// The installer walks the staged overlay. This fallback is only for tests that
// do not pass a file list. A saved copy of app.py is what rolled the host back.
const OVERLAY_FILES = [
  "app/host/core/app.py",
  "app/backend/app/webapp.py",
  "app/backend/app/party_logic.py",
  "app/host/asiair/smb_io.py",
];

const PRESERVE_NAMES = new Set(["config.json", "secrets.json"]);
const PRESERVE_DIRS = new Set(["data", "spool", "logs", "stacks"]);

function preservedRel(rel) {
  const parts = String(rel || "").replace(/\\/g, "/").split("/");
  const name = (parts[parts.length - 1] || "").toLowerCase();
  if (PRESERVE_NAMES.has(name)) return true;
  return parts.some((part) => PRESERVE_DIRS.has(part.toLowerCase()));
}

function winLongPath(filePath, platform) {
  const plat = platform || process.platform;
  const text = String(filePath || "");
  if (plat !== "win32" || text.startsWith("\\\\?\\")) return text;
  if (text.length < 240) return text;
  const full = text.replace(/\//g, "\\");
  return "\\\\?\\" + (full.startsWith("\\\\") ? "UNC\\" + full.slice(2) : full);
}

function missingRuntime(candidates) {
  return "Star Party could not find the host on this PC.\n\n" +
    "Folders checked\n" + candidates.join("\n") + "\n\n" +
    "The host folder needs launch_host.py and python\\pythonw.exe or python\\python.exe. " +
    "This installer does not include the Python runtime or CUDA. Unzip the host package there, then open Star Party again.";
}

function hostPath(file) {
  return String(file || "").replace(/[\\/]+/g, nodePath.sep);
}

function skipRuntimeDir(relParts) {
  const name = String(relParts[relParts.length - 1] || "").toLowerCase();
  if (!PRESERVE_DIRS.has(name)) return false;
  const lower = relParts.map((part) => String(part).toLowerCase());
  // Package data under python\\Lib\\site-packages must be copied. The skip list is only the
  // runtime's own frame folders, at the top and under app/ or home/.
  if (lower.includes("python") || lower.includes("site-packages")) return false;
  if (relParts.length === 1) return true;
  const head = lower[0];
  return head === "app" || head === "home";
}

function copyRuntimeTree(from, to, relParts) {
  const srcRoot = hostPath(from);
  const destRoot = hostPath(to);
  fs.mkdirSync(destRoot, { recursive: true });
  const prefix = relParts || [];
  for (const name of fs.readdirSync(srcRoot)) {
    const rel = prefix.concat(name);
    if (skipRuntimeDir(rel)) continue;
    const abs = nodePath.join(srcRoot, name);
    const dest = nodePath.join(destRoot, name);
    if (fs.statSync(abs).isDirectory()) copyRuntimeTree(abs, dest, rel);
    else fs.copyFileSync(abs, dest);
  }
}

function seedRuntime(destination, donors, exists, copy) {
  if (findRuntime([destination], exists)) return String(destination).replace(/[\\/]+$/, "").replace(/\//g, "\\");
  const donor = findRuntime(donors || [], exists);
  if (!donor || donor.replace(/\//g, "\\").toLowerCase() === String(destination).replace(/\//g, "\\").toLowerCase()) return null;
  (copy || copyRuntimeTree)(donor, destination);
  return findRuntime([destination], exists);
}

function lookupRuntime(env, runtimeFile, exists, options) {
  const plan = isolationPlan(env);
  const folders = runtimeCandidates({
    envRuntime: plan.env.STARPARTY_RUNTIME,
    runtimeFile,
    isolated: plan.isolated,
  });
  let dir = findRuntime(folders, exists);
  const copy = options && options.copy;
  if (!dir && copy && folders[0]) {
    const donors = [];
    if (options.bundled) donors.push(options.bundled);
    if (plan.isolated) donors.push(...runtimeCandidates({ runtimeFile, isolated: false }));
    dir = seedRuntime(folders[0], donors, exists, copy);
  }
  return { dir, message: dir ? "" : missingRuntime(folders) };
}

const MISSING_RUNTIME = missingRuntime([DEFAULT_RUNTIME]);

const OLD_HOST =
  "Star Party Host is already running from the older launcher, so this window cannot show the iPhone app yet. " +
  "Close that host window (the console, or the host page), then open Star Party again. Your frames stay on this PC.\n\n" +
  "After that, closing this window leaves the host running. Right-click the Star Party tray icon and choose Quit to stop it.";

function joinWin(dir, ...parts) {
  const root = String(dir || "").replace(/[\\/]+$/, "").replace(/\//g, "\\");
  return [root, ...parts].join("\\");
}

function runtimeCandidates({ envRuntime, runtimeFile, isolated } = {}) {
  const list = [];
  if (envRuntime && String(envRuntime).trim()) list.push(String(envRuntime).trim());
  if (!isolated && runtimeFile && String(runtimeFile).trim()) list.push(String(runtimeFile).trim());
  // A test copy must not fall through to the installed package and copy files over it.
  if (!isolated) list.push(DEFAULT_RUNTIME);
  return list;
}

function joinData(dir, name) {
  const root = String(dir || "").replace(/[\\/]+$/, "");
  return root + "\\" + name;
}

function installation(testBuild, env, local, appId) {
  if (!testBuild) return { name: "Star Party", id: appId, env };
  // Only the QA data root may redirect the Test build's writable paths.
  const root = String(env.STARPARTY_USER_DATA || "").trim();
  const settings = {
    ...env,
    STARPARTY_USER_DATA: root || nodePath.win32.join(local, "StarPartyTestData"),
    STARPARTY_HOME: "",
    STARPARTY_RUNTIME: "",
    STARPARTY_PORT: root ? env.STARPARTY_PORT : "0",
  };
  return { name: "Star Party Test", id: appId + ".test", env: isolationPlan(settings).env };
}

function isolationPlan(env) {
  const source = env || {};
  const userData = String(source.STARPARTY_USER_DATA || "").trim();
  if (!userData) return { isolated: false, ok: true, env: { ...source } };
  const home = String(source.STARPARTY_HOME || "").trim() || joinData(userData, "home");
  const runtimeDir = String(source.STARPARTY_RUNTIME || "").trim() || joinData(userData, "runtime");
  if (!home || !runtimeDir) {
    return {
      isolated: true,
      ok: false,
      message: "This test copy set STARPARTY_USER_DATA but has no home or runtime folder. "
        + "Leave STARPARTY_HOME and STARPARTY_RUNTIME unset so they are created under that folder, or set both.",
    };
  }
  const next = {
    ...source,
    STARPARTY_USER_DATA: userData,
    STARPARTY_HOME: home,
    STARPARTY_RUNTIME: runtimeDir,
  };
  // Port 0 is an ephemeral port. A test copy must not attach to the real host on 8741.
  if (!String(source.STARPARTY_PORT || "").trim()) next.STARPARTY_PORT = "0";
  return { isolated: true, ok: true, userData, home, runtime: runtimeDir, env: next };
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

function overlayPlan(runtimeDir, overlayDir, files) {
  const list = (files && files.length ? files : OVERLAY_FILES).filter((rel) => !preservedRel(rel));
  return list.map((rel) => {
    const parts = String(rel).replace(/\\/g, "/").split("/");
    const to = joinWin(runtimeDir, ...parts);
    return { rel: parts.join("/"), from: joinWin(overlayDir, ...parts), to, backup: to + ".sp-previous" };
  });
}

function chooseDesktopPort(text, alive) {
  const port = readReadyPort(text);
  if (!port) return null;
  if (typeof alive === "function" && !alive(port)) return null;
  return port;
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

const MANIFEST = "host-overlay-manifest.json";

function _readJson(file) {
  try { return JSON.parse(fs.readFileSync(file, "utf8")); } catch { return null; }
}

function _clearReadonly(file) {
  try {
    const mode = fs.statSync(file).mode;
    if ((mode & 0o200) === 0) fs.chmodSync(file, mode | 0o200);
  } catch { /* the new file has nothing to unlock */ }
}

function _hash(file) {
  return crypto.createHash("sha256").update(fs.readFileSync(file)).digest("hex");
}

function listOverlayFiles(overlayDir) {
  const out = [];
  function walk(dir, prefix) {
    let names = [];
    try { names = fs.readdirSync(dir); } catch { return; }
    for (const name of names) {
      const abs = nodePath.join(dir, name);
      const rel = (prefix ? prefix + "/" : "") + name;
      let stat;
      try { stat = fs.statSync(abs); } catch { continue; }
      if (stat.isDirectory()) walk(abs, rel);
      else if (!preservedRel(rel)) out.push(rel.replace(/\\/g, "/"));
    }
  }
  walk(overlayDir, "");
  return out.sort();
}

function _rollback(runtimeDir, journal) {
  for (let i = journal.length - 1; i >= 0; i--) {
    const step = journal[i];
    const dest = winLongPath(nodePath.join(runtimeDir, ...step.rel.split("/")));
    try {
      if (step.added) {
        fs.rmSync(dest, { force: true });
      } else if (step.backup && fs.existsSync(step.backup)) {
        _clearReadonly(dest);
        fs.copyFileSync(step.backup, dest);
        if (String(step.backup).endsWith(".sp-run")) fs.rmSync(step.backup, { force: true });
      }
      if (step.freshKeep) fs.rmSync(step.freshKeep, { force: true });
    } catch { /* the caller still reports the file that failed */ }
  }
}

function _journalFile(runtimeDir) {
  return nodePath.join(runtimeDir, ".sp-journal.json");
}

function _saveJournal(runtimeDir, steps, current) {
  fs.writeFileSync(_journalFile(runtimeDir), JSON.stringify({ steps, current: current || "" }, null, 2));
}

function recoverJournal(runtimeDir) {
  const saved = _readJson(_journalFile(runtimeDir));
  if (!saved || !Array.isArray(saved.steps) || saved.steps.length === 0) {
    if (saved) fs.rmSync(_journalFile(runtimeDir), { force: true });
    return false;
  }
  _rollback(runtimeDir, saved.steps);
  fs.rmSync(_journalFile(runtimeDir), { force: true });
  return true;
}

function applyHostUpdate(runtimeDir, overlayDir, options) {
  recoverJournal(runtimeDir);
  const version = (options && options.version) || ((_readJson(nodePath.join(overlayDir, "VERSION.txt")) || {}).version) || "";
  const versionFile = nodePath.join(overlayDir, "VERSION.txt");
  let payloadVersion = version;
  if (!payloadVersion) {
    try { payloadVersion = fs.readFileSync(versionFile, "utf8").trim(); } catch { payloadVersion = ""; }
  }
  const skipFile = nodePath.join(runtimeDir, ".sp-skip");
  if (!(options && options.force) && payloadVersion && fs.existsSync(skipFile) && fs.readFileSync(skipFile, "utf8").trim() === payloadVersion) {
    return { ok: true, skipped: true, version: payloadVersion };
  }
  const manifestPath = nodePath.join(runtimeDir, MANIFEST);
  const previous = _readJson(manifestPath);
  if (previous && previous.version === payloadVersion && previous.skip !== true && !((options && options.force))) {
    return { ok: true, skipped: true, version: payloadVersion };
  }
  if (previous && previous.skip === true && previous.version === payloadVersion && !((options && options.force))) {
    return { ok: true, skipped: true, version: payloadVersion };
  }
  const files = listOverlayFiles(overlayDir).filter((rel) => rel !== "VERSION.txt");
  const stage = nodePath.join(runtimeDir, ".sp-stage");
  fs.rmSync(stage, { recursive: true, force: true });
  const journal = [];
  const added = [];
  const replaced = [];
  try {
    for (const rel of files) {
      const from = nodePath.join(overlayDir, ...rel.split("/"));
      const staged = nodePath.join(stage, ...rel.split("/"));
      fs.mkdirSync(nodePath.dirname(staged), { recursive: true });
      fs.copyFileSync(from, staged);
      if (_hash(from) !== _hash(staged)) throw new Error("couldn't update " + rel);
    }
    fs.writeFileSync(nodePath.join(stage, ".sp-journal.json"), JSON.stringify({ version: payloadVersion, files }), "utf8");
    for (const rel of files) {
      const dest = winLongPath(nodePath.join(runtimeDir, ...rel.split("/")));
      const staged = nodePath.join(stage, ...rel.split("/"));
      fs.mkdirSync(nodePath.dirname(dest), { recursive: true });
      const existed = fs.existsSync(dest);
      const keep = dest + ".sp-previous";
      const runCopy = dest + ".sp-run";
      try {
        if (existed) _clearReadonly(dest);
        if (existed) fs.copyFileSync(dest, runCopy);
        const freshKeep = existed && !fs.existsSync(keep);
        if (freshKeep) fs.copyFileSync(dest, keep);
        const step = { rel, added: !existed, backup: existed ? runCopy : "", freshKeep: freshKeep ? keep : "", phase: "copying" };
        journal.push(step);
        _saveJournal(runtimeDir, journal, rel);
        fs.copyFileSync(staged, dest);
        step.phase = "done";
        _saveJournal(runtimeDir, journal, rel);
      } catch (err) {
        const named = err && err.message && String(err.message).startsWith("couldn't update");
        throw named ? err : new Error("couldn't update " + rel);
      }
      if (existed) replaced.push(rel);
      else added.push(rel);
    }
    const carried = new Set((previous && previous.added) || []);
    for (const rel of added) carried.add(rel);
    for (const step of journal) {
      if (step.backup) fs.rmSync(step.backup, { force: true });
    }
    const manifest = { version: payloadVersion, added: [...carried], replaced, skip: false };
    fs.rmSync(skipFile, { force: true });
    fs.writeFileSync(manifestPath, JSON.stringify(manifest, null, 2) + "\n", "utf8");
    fs.rmSync(_journalFile(runtimeDir), { force: true });
    fs.rmSync(stage, { recursive: true, force: true });
    return { ok: true, skipped: false, version: payloadVersion, added, replaced };
  } catch (err) {
    _rollback(runtimeDir, journal);
    fs.rmSync(_journalFile(runtimeDir), { force: true });
    fs.rmSync(stage, { recursive: true, force: true });
    const message = err && err.message && String(err.message).startsWith("couldn't update")
      ? err.message
      : "couldn't update the host";
    return { ok: false, message };
  }
}

function _pruneEmpty(dir, stop) {
  let current = dir;
  while (current && current !== stop && current.startsWith(stop)) {
    let names = [];
    try { names = fs.readdirSync(current); } catch { return; }
    if (names.length) return;
    try { fs.rmdirSync(current); } catch (err) {
      return err && err.message ? err.message : "couldn't remove an empty folder";
    }
    current = nodePath.dirname(current);
  }
}

function restoreHost(runtimeDir) {
  const manifestPath = nodePath.join(runtimeDir, MANIFEST);
  const manifest = _readJson(manifestPath);
  if (!manifest) return { ok: false, message: "no host update to restore" };
  const version = manifest.version || "";
  for (const rel of manifest.replaced || []) {
    const dest = winLongPath(nodePath.join(runtimeDir, ...rel.split("/")));
    const backup = dest + ".sp-previous";
    if (fs.existsSync(backup)) {
      _clearReadonly(dest);
      fs.copyFileSync(backup, dest);
      fs.rmSync(backup, { force: true });
    }
  }
  const warnings = [];
  for (const rel of manifest.added || []) {
    const dest = winLongPath(nodePath.join(runtimeDir, ...rel.split("/")));
    fs.rmSync(dest, { force: true });
    const problem = _pruneEmpty(nodePath.dirname(dest), runtimeDir);
    if (problem) warnings.push(problem);
  }
  fs.rmSync(manifestPath, { force: true });
  fs.rmSync(_journalFile(runtimeDir), { force: true });
  if (version) fs.writeFileSync(nodePath.join(runtimeDir, ".sp-skip"), version + "\n", "utf8");
  return { ok: true, restored: true, warnings };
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
  lookupRuntime,
  seedRuntime,
  copyRuntimeTree,
  OLD_HOST,
  joinWin,
  installation,
  isolationPlan,
  runtimeCandidates,
  findRuntime,
  hostLaunchSpec,
  desktopAuthRequest,
  healthUrl,
  configuredPort,
  readReadyPort,
  overlayPlan,
  preservedRel,
  chooseDesktopPort,
  healthMacOk,
  winLongPath,
  applyHostUpdate,
  restoreHost,
  listOverlayFiles,
  trayTooltip,
};
