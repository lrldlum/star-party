"use strict";

// The Windows app is one Electron instance. It starts the CUDA host as a hidden
// child, signs in on loopback with a per-install secret, and does not ask for
// the host key. These fail while the shell still loads main.js (a second lock)
// and while sign-in posts the host key.

const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("os");
const path = require("node:path");
const { EventEmitter } = require("node:events");
const test = require("node:test");
const runtime = require("./runtime");

const HERE = __dirname;
const ROOT = "C:\\StarParty\\StarPartyHost-60bb9dd3cb5b";

function shell() {
  return require("./shell");
}

function filesWith(names) {
  const have = new Set(names);
  return (p) => have.has(p);
}

test("the host child is pythonw, hidden, and does not carry the host key", () => {
  const pyw = runtime.joinWin(ROOT, "python", "pythonw.exe");
  const spec = shell().hostChildSpec({
    runtimeDir: ROOT,
    exists: filesWith([runtime.joinWin(ROOT, "launch_host.py"), pyw, runtime.joinWin(ROOT, "python", "python.exe")]),
    secret: "install-secret-0123456789abcdef",
    readyFile: "C:\\Users\\x\\AppData\\Roaming\\Star Party\\ready-port.txt",
    env: { PATH: "C:\\Windows" },
  });
  assert.equal(spec.command, pyw);
  assert.deepEqual(spec.args, [runtime.joinWin(ROOT, "launch_host.py"), "--no-browser"]);
  assert.equal(spec.options.windowsHide, true);
  assert.equal(spec.options.stdio, "ignore");
  assert.equal(spec.options.shell, undefined);
  assert.equal(spec.options.env.STARPARTY_DESKTOP, "1");
  assert.equal(spec.options.env.STARPARTY_DESKTOP_SECRET, "install-secret-0123456789abcdef");
  const packed = JSON.stringify({ command: spec.command, args: spec.args });
  assert.equal(packed.includes("install-secret-0123456789abcdef"), false);
  assert.equal(packed.includes("host_key"), false);
});

test("python.exe is still hidden when pythonw is absent", () => {
  const spec = shell().hostChildSpec({
    runtimeDir: ROOT,
    exists: filesWith([runtime.joinWin(ROOT, "launch_host.py"), runtime.joinWin(ROOT, "python", "python.exe")]),
    secret: "install-secret-0123456789abcdef",
    readyFile: "C:\\ready.txt",
    env: {},
  });
  assert.equal(spec.command, runtime.joinWin(ROOT, "python", "python.exe"));
  assert.equal(spec.options.windowsHide, true);
  assert.equal(spec.options.stdio, "ignore");
});

test("a crash restarts the host and quit does not", () => {
  const spawned = [];
  let n = 0;
  const sup = shell().createSupervisor({
    spec: { command: "pythonw.exe", args: ["launch_host.py"], options: { windowsHide: true, stdio: "ignore" } },
    spawn() {
      const child = new EventEmitter();
      child.pid = ++n;
      spawned.push(child);
      return child;
    },
    kill(child) {
      child.killed = true;
      child.emit("exit", 0);
    },
    schedule(fn) { fn(); },
  });
  sup.start();
  assert.equal(sup.starts, 1);
  spawned[0].emit("exit", 1);
  assert.equal(sup.starts, 2, "a crash starts the host again");
  sup.stop();
  assert.equal(spawned[1].killed, true);
  const afterQuit = sup.starts;
  spawned[1].emit("exit", 1);
  assert.equal(sup.starts, afterQuit, "quit does not restart the host");
});

test("loopback sign-in sends the install secret and never the host key or a URL", () => {
  const secret = "install-secret-0123456789abcdef";
  const req = shell().loopbackAuthRequest("http://127.0.0.1:8741", secret);
  assert.equal(req.method, "POST");
  assert.equal(req.url, "http://127.0.0.1:8741/api/auth/desktop");
  assert.equal(req.url.includes(secret), false);
  assert.equal(req.url.includes("?"), false);
  assert.equal(req.headers["X-StarParty-Desktop"], "1");
  assert.equal(req.headers["X-StarParty-Desktop-Secret"], secret);
  assert.equal(req.body.includes(secret), false);
  assert.equal(req.body.includes("host_key"), false);
  assert.equal(JSON.parse(req.body).key, undefined);
  const connect = shell().asiairConnectRequest("http://127.0.0.1:8741", secret);
  assert.equal(connect.url, "http://127.0.0.1:8741/host/api/asiair/connect");
  assert.equal(connect.url.includes(secret), false);
  assert.equal(connect.headers["X-StarParty-Desktop-Secret"], secret);
  const state = { connected: false };
  assert.equal(shell().shouldConnect(state, false), false);
  assert.equal(shell().shouldConnect(state, true), true);
  assert.equal(shell().shouldConnect(state, true), false);
  shell().noteCrash(state);
  assert.equal(shell().shouldConnect(state, true), true);
});

test("the install secret is created once and is not a host key", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "sp-secret-"));
  const mem = {};
  const io = {
    readFileSync(file) {
      if (!Object.prototype.hasOwnProperty.call(mem, file)) {
        const err = new Error("missing");
        err.code = "ENOENT";
        throw err;
      }
      return mem[file];
    },
    writeFileSync(file, data) { mem[file] = String(data); },
    mkdirSync() {},
    randomBytes() { return Buffer.from("abcdefghijklmnopqrstuvwxyz012345"); },
  };
  const first = shell().ensureInstallSecret(dir, io);
  const second = shell().ensureInstallSecret(dir, io);
  assert.equal(first, second);
  assert.ok(first.length >= 32);
  const saved = Object.values(mem).join("\n");
  assert.equal(saved.includes("host_key"), false);
  assert.equal(saved.includes(first), true);
});

test("one Electron lock, and the host is not a second copy of the app", () => {
  const src = fs.readFileSync(path.join(HERE, "client-main.js"), "utf8");
  assert.equal((src.match(/requestSingleInstanceLock/g) || []).length, 1);
  assert.equal(src.includes('require("./main.js")'), false);
  assert.match(src, /hostChildSpec/);
  assert.match(src, /createSupervisor/);
  assert.match(src, /loopbackAuthRequest/);
  assert.match(src, /asiairConnectRequest/);
  assert.match(src, /desktopPortFile/);
  const child = fs.readFileSync(path.join(HERE, "shell.js"), "utf8");
  assert.match(child, /STARPARTY_DESKTOP_PORT_FILE/);
  assert.equal(src.includes("host_key"), false);
  assert.equal(src.includes("secrets.json"), false);
});

test("the desktop chrome is a left sidebar in full color", () => {
  const api = shell();
  const html = api.desktopChromeHtml();
  assert.match(html, /data-testid="desktop-sidebar"/);
  assert.match(html, /data-color-default="full"/);
  assert.equal(html.includes("max-width:390px"), false);
  assert.equal(html.includes("getHours"), false);
  assert.equal(api.COLOR_DEFAULT, "full");
  const labels = ["Live View", "Party", "ASIAIR", "Uploads/Members", "Stacks", "Settings"];
  for (const label of labels) assert.match(html, new RegExp(label));
  const py = fs.readFileSync(path.resolve(HERE, "../../../backend/app/webapp.py"), "utf8");
  // The desktop marker loads the v5 Starboard frame and shared stylesheet.
  assert.ok(py.includes('/static/starboard/starboard.css'));
  const ui = fs.readFileSync(path.resolve(HERE, "../../../mobile/src/Starboard.tsx"), "utf8");
  for (const label of ["Home", "Star Parties", "My Equipment", "Library", "Profile", "Settings"]) {
    assert.ok(ui.includes(`label: "${label}"`), label);
  }
  assert.ok(py.includes('content="desktop"'));
  assert.equal(py.includes("max-width:390px"), false);
});

test("the window is frameless and the Windows caption overlay follows night vision", () => {
  const api = shell();
  const day = api.windowChrome("win32");
  assert.equal(day.frame, false);
  assert.equal(day.titleBarStyle, "hidden");
  assert.deepEqual(day.titleBarOverlay, { color: "#070C13", symbolColor: "#EEF3F8", height: 32 });
  assert.equal(api.windowChrome("linux").titleBarOverlay, false);
  assert.deepEqual(api.titleBarOverlayColors(true), { color: "#000000", symbolColor: "#FF0000", height: 32 });
  const main = fs.readFileSync(path.join(HERE, "client-main.js"), "utf8");
  assert.match(main, /windowChrome\(process\.platform\)/);
  assert.match(main, /setTitleBarOverlay\(shell\.titleBarOverlayColors/);
  assert.match(main, /preload\.js/);
  const page = fs.readFileSync(path.resolve(HERE, "../../../backend/app/dashboard_page.py"), "utf8");
  assert.match(page, /-webkit-app-region:drag/);
  assert.match(page, /data-testid="window-caption"/);
});

test("the installer is one Star Party shortcut and drops a Host (GPU) shortcut", () => {
  const nsi = fs.readFileSync(path.join(HERE, "installer.nsi"), "utf8");
  assert.match(nsi, /RequestExecutionLevel user/);
  assert.match(nsi, /InstallDirRegKey HKCU/);
  assert.match(nsi, /\$DESKTOP\\\$\{LINKNAME\}\.lnk/);
  assert.match(nsi, /!define LINKNAME "Star Party"/);
  assert.match(nsi, /!define REGKEY "Software\\Star Party"/);
  assert.match(nsi, /!define APPID "com\.polaroytech\.starparty"/);
  assert.match(nsi, /VIAddVersionKey "CompanyName" "Polaroy Technologies LLC"/);
  assert.match(nsi, /VIAddVersionKey "LegalCopyright" "Copyright © 2026 Polaroy Technologies LLC\. All rights reserved\."/);
  assert.match(nsi, /"Publisher" "Polaroy Technologies LLC"/);
  assert.match(nsi, /"URLInfoAbout" "https:\/\/polaroytech\.com"/);
  assert.equal(/CreateShortCut[^\n]*Host \(GPU\)/.test(nsi), false);
  assert.match(nsi, /Delete "\$DESKTOP\\Host \(GPU\)\.lnk"/);
  assert.match(nsi, /Delete "\$SMPROGRAMS\\Star Party\\Host \(GPU\)\.lnk"/);
});

test("a test install cannot re-point or delete the real shortcuts", () => {
  const nsi = fs.readFileSync(path.join(HERE, "installer.nsi"), "utf8");
  assert.match(nsi, /!define LINKNAME "Star Party Test"/);
  assert.match(nsi, /!define REGKEY "Software\\Star Party Test"/);
  assert.match(nsi, /!define UNKEY "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Star Party Test"/);
  assert.match(nsi, /!define APPID "com\.polaroytech\.starparty\.test"/);
  assert.match(nsi, /StarPartyTest/);
  assert.match(nsi, /DeleteRegKey HKCU "\$\{UNKEY\}"/);
  assert.match(nsi, /DeleteRegKey HKCU "\$\{REGKEY\}"/);
  assert.equal(/Delete "\$DESKTOP\\Star Party\.lnk"/.test(nsi), false);
  assert.equal(/DeleteRegKey HKCU "Software\\Star Party"/.test(nsi), false);
});

test("Test setup and removal require the exact directory suffix and clean only Test data", () => {
  const nsi = fs.readFileSync(path.join(HERE, "installer.nsi"), "utf8");
  for (const name of [".onInit", "un.onInit"]) {
    const init = nsi.split("Function " + name)[1].split("FunctionEnd")[0];
    assert.match(init, /!insertmacro GuardTestDirectory/);
  }
  const guard = nsi.split("!macro GuardTestDirectory")[1].split("!macroend")[0];
  const suffix = "\\StarPartyTest";
  assert.ok(guard.includes('!if ${STARPARTY_TEST} == 1'));
  assert.ok(guard.includes('StrCpy $1 $0 "" -' + suffix.length));
  assert.ok(guard.includes('StrCmp $1 "' + suffix + '" +2\n    Abort'));
  const removal = nsi.split('Section "Uninstall"')[1];
  assert.match(nsi, /WriteRegStr HKCU "\$\{UNKEY\}" "DisplayVersion" "\$\{APPVERSION\}"/);
  assert.match(removal, /MessageBox MB_YESNO\|MB_DEFBUTTON2/);
  assert.match(removal, /IfSilent test_data_keep/);
  assert.match(removal, /StrCmp \$2 "\/DELETEDATA" test_data_delete/);
  assert.match(removal, /RMDir \/r "\$LOCALAPPDATA\\StarPartyTestData"/);
  assert.match(removal, /RMDir \/r "\$APPDATA\\Star Party Test"/);
  const withoutTestProfile = removal.replaceAll("$APPDATA\\Star Party Test", "");
  assert.equal(/RMDir \/r "\$APPDATA\\Star Party"/.test(withoutTestProfile), false);
  const deleted = removal.split("test_data_delete:")[1].split("test_data_keep:")[0];
  assert.match(deleted, /RMDir \/r "\$LOCALAPPDATA\\StarPartyTestData"/);
  assert.match(deleted, /RMDir \/r "\$APPDATA\\Star Party Test"/);
  assert.equal(removal.split("test_data_keep:")[1].includes("Star Party Test"), false);
  assert.match(removal, /IfSilent test_data_keep/);
  assert.match(removal, /RMDir \/r "\$INSTDIR"/);
  assert.match(removal, /del \/f \/q "\$EXEPATH"/);
  assert.match(removal, /if \/I "\$EXEDIR"=="\$TEMP" goto done/);
  assert.match(removal, /find \/I "~nsu"/);
  assert.match(removal, /ExecShell "" "\$SYSDIR\\cmd.exe"/);
  assert.match(removal, /SW_HIDE/);
  assert.match(removal, /FileWrite \$R8 "exit\$\\r\$\\n"/);
  assert.equal(/\/min/.test(nsi), false);
  assert.equal(/\bstart\s+""/.test(nsi), false);
  assert.equal(/rmdir "\$EXEDIR"/.test(removal), false);
  assert.equal(/Delete \/REBOOTOK "\$EXEPATH"/.test(removal), false);
});
