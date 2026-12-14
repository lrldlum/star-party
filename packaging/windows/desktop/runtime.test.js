"use strict";

const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");
const runtime = require("./runtime");

const ROOT = "C:\\StarParty\\StarPartyHost-60bb9dd3cb5b";

function existsFactory(files) {
  const have = new Set(files);
  return (p) => have.has(p);
}

test("finds the TUF package and prefers pythonw with no browser and no host key", () => {
  const files = [
    runtime.joinWin(ROOT, "launch_host.py"),
    runtime.joinWin(ROOT, "python", "pythonw.exe"),
    runtime.joinWin(ROOT, "python", "python.exe"),
  ];
  const found = runtime.findRuntime(runtime.runtimeCandidates({}), existsFactory(files));
  assert.equal(found, ROOT);
  const spec = runtime.hostLaunchSpec(found, existsFactory(files));
  assert.equal(spec.command, runtime.joinWin(ROOT, "python", "pythonw.exe"));
  assert.deepEqual(spec.args, [runtime.joinWin(ROOT, "launch_host.py"), "--no-browser"]);
  assert.equal(spec.windowsHide, true);
  assert.equal(spec.stdio, "ignore");
  const packed = JSON.stringify(spec);
  assert.equal(packed.includes("host_key"), false);
  assert.equal(packed.includes("--no-browser"), true);
});

test("a test copy derives its own home and runtime and never uses the installed package", () => {
  const plan = runtime.isolationPlan({ STARPARTY_USER_DATA: "D:\\StarPartyTest" });
  assert.equal(plan.ok, true);
  assert.equal(plan.isolated, true);
  assert.equal(plan.home, "D:\\StarPartyTest\\home");
  assert.equal(plan.runtime, "D:\\StarPartyTest\\runtime");
  assert.equal(plan.env.STARPARTY_HOME, plan.home);
  assert.equal(plan.env.STARPARTY_RUNTIME, plan.runtime);
  assert.equal(plan.env.STARPARTY_PORT, "0");
  const explicit = runtime.isolationPlan({
    STARPARTY_USER_DATA: "D:\\StarPartyTest",
    STARPARTY_HOME: "D:\\StarPartyTest\\mine",
    STARPARTY_RUNTIME: "D:\\kits\\host",
    STARPARTY_PORT: "19080",
  });
  assert.equal(explicit.home, "D:\\StarPartyTest\\mine");
  assert.equal(explicit.runtime, "D:\\kits\\host");
  assert.equal(explicit.env.STARPARTY_PORT, "19080");
  const candidates = runtime.runtimeCandidates({
    envRuntime: explicit.runtime,
    isolated: true,
  });
  assert.deepEqual(candidates, ["D:\\kits\\host"]);
  assert.equal(candidates.includes(runtime.DEFAULT_RUNTIME), false);
  assert.equal(runtime.isolationPlan({}).isolated, false);
  const refused = runtime.isolationPlan({ STARPARTY_USER_DATA: "D:\\StarPartyTest", STARPARTY_HOME: "", STARPARTY_RUNTIME: "" });
  assert.equal(refused.ok, true);
});

test("a missing runtime names the folder and does not mention a browser", () => {
  assert.equal(runtime.findRuntime(runtime.runtimeCandidates({}), () => false), null);
  assert.match(runtime.MISSING_RUNTIME, /StarPartyHost-60bb9dd3cb5b/);
  assert.equal(/edge|browser/i.test(runtime.MISSING_RUNTIME), false);
});

test("desktop sign-in posts the key and never puts it in the URL", () => {
  const key = "super-secret-host-key";
  const req = runtime.desktopAuthRequest("http://127.0.0.1:8741", key);
  assert.equal(req.method, "POST");
  assert.equal(req.url, "http://127.0.0.1:8741/api/auth/desktop");
  assert.equal(req.url.includes(key), false);
  assert.equal(req.url.includes("?"), false);
  assert.equal(req.headers["X-StarParty-Desktop"], "1");
  assert.deepEqual(JSON.parse(req.body), { key });
});

test("overlay lands on the runtime paths and keeps one backup", () => {
  const plan = runtime.overlayPlan(ROOT, "C:\\StarParty\\app\\resources\\overlay");
  const appPy = plan.find((row) => row.rel.endsWith("host/core/app.py"));
  assert.ok(appPy);
  assert.equal(appPy.to, ROOT + "\\app\\host\\core\\app.py");
  assert.equal(appPy.backup, appPy.to + ".sp-previous");
  assert.equal(plan.some((row) => row.rel.endsWith("webapp.py")), true);
  assert.equal(plan.some((row) => row.rel.endsWith("party_logic.py")), true);
  assert.equal(plan.some((row) => row.rel.includes("__STARPARTY_DESKTOP__")), false);
});

test("Windows occlusion is off so the window is not painted black", () => {
  const src = fs.readFileSync(path.join(__dirname, "main.js"), "utf8");
  const at = src.indexOf('const runtime = require("./runtime");');
  assert.ok(at >= 0);
  const next = src.slice(at, src.indexOf("\n", at) + 120);
  assert.match(next, /app\.commandLine\.appendSwitch\("disable-features", "CalculateNativeWinOcclusion"\)/);
});

test("a stale desktop port is ignored until it answers", () => {
  assert.equal(runtime.chooseDesktopPort("43111", () => false), null);
  assert.equal(runtime.chooseDesktopPort("not-a-port", () => true), null);
  assert.equal(runtime.chooseDesktopPort("43111", () => true), 43111);
});

test("preserve is case-insensitive and long Windows paths get the prefix", () => {
  assert.equal(runtime.preservedRel("App/DATA/Spool/KEEP.BIN"), true);
  assert.equal(runtime.preservedRel("python/Lib/site-packages/CONFIG.JSON"), true);
  const long = "C:\\" + "a".repeat(250) + "\\app.py";
  assert.equal(runtime.winLongPath(long, "win32").startsWith("\\\\?\\"), true);
  assert.equal(runtime.winLongPath("C:\\short\\app.py", "win32"), "C:\\short\\app.py");
});

test("the health mac binds a fresh challenge to the nonce", () => {
  const secret = "install-secret";
  const nonce = "nonce-1";
  const challenge = "challenge-a";
  const mac = crypto.createHmac("sha256", secret).update(challenge + nonce + "43111").digest("hex");
  const body = { app: "starparty-host", desktop_nonce: nonce, desktop_port: 43111, desktop_mac: mac };
  assert.equal(runtime.healthMacOk(body, secret, challenge, 43111), true);
  assert.equal(runtime.healthMacOk(body, secret, "challenge-b", 43111), false);
  assert.equal(runtime.healthMacOk(body, secret, challenge, 1), false);
  assert.equal(runtime.healthMacOk({ app: "other", desktop_nonce: nonce, desktop_mac: mac }, secret, challenge), false);
  assert.equal(runtime.healthMacOk({ ok: true }, secret, challenge), false);
});

test("applyHostUpdate swaps once, skips the same version, and restores", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "sp-apply-"));
  const overlay = path.join(root, "overlay");
  const host = path.join(root, "host");
  fs.mkdirSync(path.join(overlay, "app"), { recursive: true });
  fs.mkdirSync(path.join(host, "app"), { recursive: true });
  fs.writeFileSync(path.join(overlay, "VERSION.txt"), "v1\n");
  fs.writeFileSync(path.join(overlay, "app", "new.py"), "new\n");
  fs.writeFileSync(path.join(host, "app", "old.py"), "old\n");
  fs.writeFileSync(path.join(overlay, "app", "old.py"), "replaced\n");
  fs.writeFileSync(path.join(host, "config.json"), "{\"keep\":1}\n");
  const first = runtime.applyHostUpdate(host, overlay, { version: "v1" });
  assert.equal(first.ok, true);
  assert.equal(fs.readFileSync(path.join(host, "app", "old.py"), "utf8"), "replaced\n");
  assert.equal(fs.readFileSync(path.join(host, "app", "old.py.sp-previous"), "utf8"), "old\n");
  assert.equal(fs.readFileSync(path.join(host, "config.json"), "utf8"), "{\"keep\":1}\n");
  fs.chmodSync(path.join(host, "app", "old.py"), 0o444);
  const second = runtime.applyHostUpdate(host, overlay, { version: "v1" });
  assert.equal(second.skipped, true);
  assert.equal(fs.readFileSync(path.join(host, "app", "old.py.sp-previous"), "utf8"), "old\n");
  const restored = runtime.restoreHost(host);
  assert.equal(restored.ok, true);
  assert.equal(fs.readFileSync(path.join(host, "app", "old.py"), "utf8"), "old\n");
  assert.equal(fs.existsSync(path.join(host, "app", "new.py")), false);
  const again = runtime.applyHostUpdate(host, overlay, { version: "v1" });
  assert.equal(again.skipped, true);
});

test("a failed second update rolls back to the first, not the original package", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "sp-rollback-"));
  const host = path.join(root, "host");
  const v1 = path.join(root, "v1");
  const v2 = path.join(root, "v2");
  fs.mkdirSync(path.join(host, "app"), { recursive: true });
  fs.mkdirSync(path.join(v1, "app"), { recursive: true });
  fs.mkdirSync(path.join(v2, "app"), { recursive: true });
  fs.writeFileSync(path.join(host, "app", "a.py"), "base\n");
  fs.writeFileSync(path.join(v1, "app", "a.py"), "v1\n");
  fs.writeFileSync(path.join(v1, "app", "b.py"), "v1b\n");
  fs.writeFileSync(path.join(v2, "app", "a.py"), "v2\n");
  fs.writeFileSync(path.join(v2, "app", "b.py"), "v2b\n");
  assert.equal(runtime.applyHostUpdate(host, v1, { version: "v1" }).ok, true);
  fs.rmSync(path.join(host, "app", "b.py"));
  fs.mkdirSync(path.join(host, "app", "b.py"));
  const failed = runtime.applyHostUpdate(host, v2, { version: "v2" });
  assert.equal(failed.ok, false);
  assert.match(failed.message, /couldn't update/);
  assert.equal(fs.readFileSync(path.join(host, "app", "a.py"), "utf8"), "v1\n");
  assert.equal(fs.readFileSync(path.join(host, "app", "a.py.sp-previous"), "utf8"), "base\n");
  assert.equal(fs.existsSync(path.join(host, ".sp-journal.json")), false);
  assert.match(failed.message, /app\/b\.py/);
});

test("a failed update does not leave a new .sp-previous behind", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "sp-stray-"));
  const host = path.join(root, "host");
  const overlay = path.join(root, "overlay");
  fs.mkdirSync(path.join(host, "app"), { recursive: true });
  fs.mkdirSync(path.join(overlay, "app"), { recursive: true });
  fs.writeFileSync(path.join(host, "app", "a.py"), "current\n");
  fs.writeFileSync(path.join(overlay, "app", "a.py"), "next\n");
  fs.writeFileSync(path.join(overlay, "app", "b.py"), "next\n");
  fs.mkdirSync(path.join(host, "app", "b.py"));
  const failed = runtime.applyHostUpdate(host, overlay, { version: "v2" });
  assert.equal(failed.ok, false);
  assert.match(failed.message, /app\/b\.py/);
  assert.equal(fs.readFileSync(path.join(host, "app", "a.py"), "utf8"), "current\n");
  assert.equal(fs.existsSync(path.join(host, "app", "a.py.sp-previous")), false);
});

test("a journal left by a crash is replayed before the next update", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "sp-journal-"));
  const host = path.join(root, "host");
  const overlay = path.join(root, "overlay");
  fs.mkdirSync(path.join(host, "app"), { recursive: true });
  fs.mkdirSync(path.join(overlay, "app"), { recursive: true });
  fs.writeFileSync(path.join(host, "app", "a.py"), "good\n");
  fs.writeFileSync(path.join(host, "app", "a.py.sp-run"), "good\n");
  fs.writeFileSync(path.join(host, "app", "a.py"), "partial\n");
  fs.writeFileSync(path.join(host, ".sp-journal.json"), JSON.stringify({
    current: "app/a.py",
    steps: [{ rel: "app/a.py", added: false, backup: path.join(host, "app", "a.py.sp-run"), phase: "copying" }],
  }));
  fs.writeFileSync(path.join(overlay, "app", "a.py"), "next\n");
  const result = runtime.applyHostUpdate(host, overlay, { version: "v9" });
  assert.equal(result.ok, true);
  assert.equal(fs.readFileSync(path.join(host, "app", "a.py"), "utf8"), "next\n");
  assert.equal(fs.existsSync(path.join(host, ".sp-journal.json")), false);
});

test("tray text says Quit stops a host this app started", () => {
  assert.match(runtime.trayTooltip(true), /Quit to stop it/);
  assert.match(runtime.trayTooltip(false), /already running/);
  assert.match(runtime.OLD_HOST, /Close that host window/);
});

test("test shortcut isolates host and Electron before acquiring the instance lock", () => {
  const id = require("./client").APP_ID;
  const env = { STARPARTY_RUNTIME: "production", STARPARTY_HOME: "production", STARPARTY_PORT: "8741" };
  const real = runtime.installation(false, env, "local", id);
  assert.deepEqual(real, { name: "Star Party", id, env });
  const copy = runtime.installation(true, env, "local", id);
  assert.equal(copy.name, "Star Party Test");
  assert.equal(copy.id, "com.polaroytech.starparty.test");
  const root = path.win32.join("local", "StarPartyTestData");
  assert.equal(copy.env.STARPARTY_USER_DATA, root);
  assert.equal(copy.env.STARPARTY_HOME, path.win32.join(root, "home"));
  assert.equal(copy.env.STARPARTY_RUNTIME, path.win32.join(root, "runtime"));
  assert.equal(copy.env.STARPARTY_PORT, "0");
  assert.deepEqual(runtime.runtimeCandidates({
    envRuntime: copy.env.STARPARTY_RUNTIME, runtimeFile: env.STARPARTY_RUNTIME, isolated: true,
  }), [copy.env.STARPARTY_RUNTIME]);
  const installer = fs.readFileSync(path.join(__dirname, "installer.nsi"), "utf8");
  assert.match(installer, /STARPARTY_TEST\} == 1\s+FileOpen .*starparty\.test/);
});

test("site-packages data is copied and only top-level frame folders are skipped", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "sp-pkg-data-"));
  const donor = path.join(root, "donor");
  const dest = path.join(root, "runtime");
  const nested = path.join(donor, "python", "Lib", "site-packages", "pkg", "data");
  fs.mkdirSync(nested, { recursive: true });
  fs.writeFileSync(path.join(nested, "resource.txt"), "needed\n");
  fs.writeFileSync(path.join(donor, "launch_host.py"), "ok\n");
  fs.writeFileSync(path.join(donor, "python", "python.exe"), "py");
  for (const name of ["data", "spool", "logs", "stacks"]) {
    fs.mkdirSync(path.join(donor, name), { recursive: true });
    fs.writeFileSync(path.join(donor, name, "keep.txt"), "frames\n");
  }
  fs.mkdirSync(path.join(donor, "home", "data"), { recursive: true });
  fs.writeFileSync(path.join(donor, "home", "data", "keep.txt"), "home\n");
  fs.mkdirSync(path.join(donor, "app", "stacks"), { recursive: true });
  fs.writeFileSync(path.join(donor, "app", "stacks", "keep.txt"), "app\n");
  runtime.copyRuntimeTree(donor, dest);
  assert.equal(fs.readFileSync(path.join(dest, "python", "Lib", "site-packages", "pkg", "data", "resource.txt"), "utf8"), "needed\n");
  assert.equal(fs.readFileSync(path.join(dest, "launch_host.py"), "utf8"), "ok\n");
  for (const name of ["data", "spool", "logs", "stacks"]) {
    assert.equal(fs.existsSync(path.join(dest, name)), false);
  }
  assert.equal(fs.existsSync(path.join(dest, "home", "data")), false);
  assert.equal(fs.existsSync(path.join(dest, "app", "stacks")), false);
  assert.equal(fs.readFileSync(path.join(donor, "data", "keep.txt"), "utf8"), "frames\n");
  fs.rmSync(root, { recursive: true, force: true });
});

test("first launch copies a donor runtime into an empty folder and leaves the donor unchanged", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "sp-seed-"));
  const donor = path.join(root, "real");
  const dest = path.join(root, "StarPartyTestData", "runtime");
  fs.mkdirSync(path.join(donor, "python"), { recursive: true });
  fs.mkdirSync(path.join(donor, "data", "stacks"), { recursive: true });
  fs.writeFileSync(path.join(donor, "launch_host.py"), "print(1)\n");
  fs.writeFileSync(path.join(donor, "python", "python.exe"), "py");
  fs.writeFileSync(path.join(donor, "data", "stacks", "keep.txt"), "frames\n");
  const exists = (file) => fs.existsSync(String(file).replace(/\\/g, path.sep));
  const found = runtime.seedRuntime(dest, [donor], exists, runtime.copyRuntimeTree);
  assert.equal(fs.readFileSync(path.join(dest, "launch_host.py"), "utf8"), "print(1)\n");
  assert.equal(fs.readFileSync(path.join(dest, "python", "python.exe"), "utf8"), "py");
  assert.equal(fs.existsSync(path.join(dest, "data")), false);
  assert.equal(fs.readFileSync(path.join(donor, "data", "stacks", "keep.txt"), "utf8"), "frames\n");
  assert.ok(found);
  assert.equal(exists(path.join(found.replace(/\\/g, path.sep), "launch_host.py")), true);
  fs.rmSync(root, { recursive: true, force: true });
});

test("an empty test runtime is seeded from the real host and the real host is not the launch path", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "sp-seed-lookup-"));
  const donor = path.join(root, "host");
  const data = path.join(root, "StarPartyTestData");
  fs.mkdirSync(path.join(donor, "python"), { recursive: true });
  fs.writeFileSync(path.join(donor, "launch_host.py"), "ok\n");
  fs.writeFileSync(path.join(donor, "python", "python.exe"), "py");
  const exists = (file) => fs.existsSync(String(file).replace(/\\/g, path.sep));
  const { dir } = runtime.lookupRuntime(
    { STARPARTY_USER_DATA: data },
    donor,
    exists,
    { copy: runtime.copyRuntimeTree },
  );
  const expected = path.win32.join(data, "runtime");
  assert.equal(dir.replace(/\//g, "\\").toLowerCase(), expected.toLowerCase());
  assert.equal(fs.readFileSync(path.join(donor, "launch_host.py"), "utf8"), "ok\n");
  assert.equal(fs.readFileSync(path.join(data, "runtime", "launch_host.py"), "utf8"), "ok\n");
  fs.rmSync(root, { recursive: true, force: true });
});

test("missing test runtime names only the folders actually probed", () => {
  const checked = [];
  const { dir, message } = runtime.lookupRuntime(
    { STARPARTY_USER_DATA: "C:\\QA Copy" }, runtime.DEFAULT_RUNTIME,
    file => { checked.push(file); return false; },
  );
  assert.equal(dir, null);
  assert.deepEqual(checked, ["C:\\QA Copy\\runtime\\launch_host.py"]);
  assert.ok(message.includes("C:\\QA Copy\\runtime"));
  assert.ok(!message.includes(runtime.DEFAULT_RUNTIME));
});

test("Test build ignores inherited writable paths with an explicit QA root", () => {
  const root = "D:\\QA";
  for (const inherited of [
    { STARPARTY_HOME: ROOT },
    { STARPARTY_RUNTIME: ROOT },
    { STARPARTY_HOME: ROOT, STARPARTY_RUNTIME: ROOT },
  ]) {
    const env = { STARPARTY_USER_DATA: root, ...inherited };
    const copy = runtime.installation(true, env, "local", "app");
    assert.equal(copy.env.STARPARTY_HOME, path.win32.join(root, "home"));
    assert.equal(copy.env.STARPARTY_RUNTIME, path.win32.join(root, "runtime"));
    assert.equal(runtime.installation(false, env, "local", "app").env, env);
  }
});
