"use strict";

const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");

const { compareSemver, isNewer, parseSemver } = require("./semver");
const {
  attachIntegrity,
  parseManifest,
  verifyHmac,
  verifyManifestSignature,
  canonicalBytes,
  ManifestError,
} = require("./manifest");
const { verifyPackage, sha256File } = require("./verify");
const { fetchFollow } = require("./download");
const http = require("node:http");
const { stackingSessionActive, shouldDeferInstall } = require("./session");
const { loadSettings, saveSettings, shouldCheckNow, CHECK_INTERVAL_MS } = require("./settings");
const { windowsSilentArgs, windowsApplyPlan, macApplyScript } = require("./apply");
const { checkForUpdates, downloadUpdate, planInstall, fetchManifest } = require("./engine");
const { bannerText } = require("./ui");
const { PUBLISHER } = require("./publisher");
const { rendererScript } = require("./inject");

function tmp() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "sp-update-"));
}

const TEST_KEYS = crypto.generateKeyPairSync("ed25519");
process.env.STARPARTY_UPDATE_PUBKEY = TEST_KEYS.publicKey.export({ type: "spki", format: "pem" });

function signManifest(manifest) {
  const signed = { ...manifest, signature_alg: "ed25519" };
  signed.signature = crypto.sign(null, canonicalBytes(signed), TEST_KEYS.privateKey).toString("base64");
  return signed;
}

function sampleManifest(overrides) {
  return signManifest(attachIntegrity({
    schema: 1,
    version: "1.0.4",
    release_notes: "Faster live stack.",
    published_at: "2026-12-26T00:00:00Z",
    platforms: {
      "windows-x64": {
        url: "https://app.polaroystarparty.com/releases/StarPartySetup.exe",
        sha256: "a".repeat(64),
        size_bytes: 1200,
        installer: "nsis",
        silent: true,
      },
      "macos-arm64": {
        url: "https://app.polaroystarparty.com/releases/StarParty-mac-arm64.zip",
        sha256: "b".repeat(64),
        size_bytes: 3400,
        installer: "zip",
        archive: "zip",
      },
    },
    ...overrides,
  }));
}

test("semver comparison covers desktop four-part versions", () => {
  assert.deepEqual(parseSemver("v1.2.3").major, 1);
  assert.equal(compareSemver("1.0.4", "1.0.3.4"), 1);
  assert.equal(compareSemver("1.0.3.4", "1.0.3.3"), 1);
  assert.equal(compareSemver("1.0.3", "1.0.3.0"), 0);
  assert.equal(compareSemver("1.0.3-alpha", "1.0.3"), -1);
  assert.equal(isNewer("1.0.4", "1.0.3.4"), true);
  assert.equal(isNewer("1.0.3.4", "1.0.4"), false);
  assert.throws(() => parseSemver("nightly"));
});

test("manifest parsing accepts the signed schema and rejects junk", () => {
  const parsed = parseManifest(sampleManifest());
  assert.equal(parsed.version, "1.0.4");
  assert.equal(parsed.platforms["windows-x64"].installer, "nsis");
  assert.equal(parsed.platforms["macos-arm64"].sha256, "b".repeat(64));
  assert.throws(() => parseManifest("{"), ManifestError);
  assert.throws(() => parseManifest({ version: "1.0.4" }), ManifestError);
  const bad = sampleManifest();
  bad.platforms["windows-x64"].sha256 = "nope";
  assert.throws(() => parseManifest(attachIntegrity(bad)), ManifestError);
});

test("manifest hash rejects a tampered body", () => {
  const parsed = parseManifest(sampleManifest());
  parsed.release_notes = "tampered";
  assert.throws(() => parseManifest(parsed), /manifest_sha256/);
});

test("SHA-256 verification accepts a matching package and rejects a tamper", () => {
  const dir = tmp();
  const file = path.join(dir, "StarPartySetup.exe");
  fs.writeFileSync(file, "windows-setup");
  const digest = sha256File(file);
  const size = fs.statSync(file).size;
  assert.equal(verifyPackage(file, digest, size).ok, true);
  fs.writeFileSync(file, "windows-setup-tampered");
  assert.throws(() => verifyPackage(file, digest, size), /SHA-256|size/);
});

test("HMAC signature verifies and a forged signature fails", () => {
  const manifest = sampleManifest();
  const key = "unit-test-hmac-key";
  manifest.signature_alg = "hmac-sha256";
  manifest.signature = crypto.createHmac("sha256", key).update(canonicalBytes(manifest)).digest("hex");
  assert.equal(verifyHmac(manifest, key), true);
  manifest.signature = "0".repeat(64);
  assert.equal(verifyHmac(manifest, key), false);
  assert.throws(
    () => verifyManifestSignature(manifest, { STARPARTY_UPDATE_HMAC_KEY: key, STARPARTY_UPDATE_REQUIRE_SIGNATURE: "1" }),
    /HMAC/,
  );
});

test("active stacking session defers a silent install", () => {
  assert.equal(stackingSessionActive({ party: { status: "live" } }), true);
  assert.equal(stackingSessionActive({ party: { party: { status: "open" } } }), true);
  assert.equal(stackingSessionActive({ jobs: [{ kind: "ingest", in_flight: 1 }] }), true);
  assert.equal(stackingSessionActive({ heavyBusy: true }), true);
  assert.equal(stackingSessionActive({ party: { status: "closed" } }), false);
  assert.equal(shouldDeferInstall({ autoInstall: true, sessionActive: true, userRequested: false }), true);
  assert.equal(shouldDeferInstall({ autoInstall: true, sessionActive: false, userRequested: false }), false);
  const plan = planInstall({
    session: { party: { status: "live" } },
    autoInstall: true,
    userRequested: false,
    platform: "win32",
    packagePath: "C:\\\\Temp\\\\StarPartySetup.exe",
    exePath: "C:\\\\StarParty\\\\StarParty.exe",
    userDataDir: tmp(),
    pid: 42,
    asset: { installer: "nsis" },
    version: "1.0.4",
  });
  assert.equal(plan.defer, true);
  assert.match(plan.banner, /Update v1\.0\.4 ready/);
  assert.match(bannerText({ available: true, latestVersion: "1.0.4" }), /Restart to apply/);
});

test("offline and network errors stay non-fatal", async () => {
  const dir = tmp();
  const offline = await fetchManifest({
    urls: ["https://app.polaroystarparty.com/api/updates/latest.json"],
    fetchJsonImpl: async () => {
      const err = new Error("getaddrinfo ENOTFOUND");
      err.code = "ENOTFOUND";
      throw err;
    },
  });
  assert.equal(offline.ok, false);
  assert.equal(offline.offline, true);

  const checked = await checkForUpdates({
    currentVersion: "1.0.3.4",
    userDataDir: dir,
    platform: "win32",
    arch: "x64",
    force: true,
    fetchJsonImpl: async () => {
      const err = new Error("network timeout");
      err.code = "ETIMEDOUT";
      throw err;
    },
  });
  assert.equal(checked.ok, false);
  assert.equal(checked.offline, true);
});

test("checkForUpdates rate-limits startup and reports a newer build", async () => {
  const dir = tmp();
  const manifest = sampleManifest();
  const fetchJsonImpl = async () => JSON.stringify(manifest);
  const first = await checkForUpdates({
    currentVersion: "1.0.3.4",
    userDataDir: dir,
    platform: "darwin",
    arch: "arm64",
    force: true,
    fetchJsonImpl,
    now: 1_000,
  });
  assert.equal(first.ok, true);
  assert.equal(first.available, true);
  assert.equal(first.latestVersion, "1.0.4");
  const second = await checkForUpdates({
    currentVersion: "1.0.3.4",
    userDataDir: dir,
    platform: "darwin",
    arch: "arm64",
    force: false,
    fetchJsonImpl,
    now: 1_000 + 1000,
  });
  assert.equal(second.skipped, true);
  assert.equal(shouldCheckNow({ lastCheckAt: 1, now: 1 + CHECK_INTERVAL_MS, force: false }), true);
});

test("download verifies SHA-256 and deletes a tampered staging file", async () => {
  const dir = tmp();
  const payload = Buffer.from("star-party-update-bytes");
  const sha = crypto.createHash("sha256").update(payload).digest("hex");
  const asset = {
    url: "https://app.polaroystarparty.com/releases/StarPartySetup.exe",
    sha256: sha,
    size_bytes: payload.length,
  };
  const ok = await downloadUpdate({
    asset,
    userDataDir: dir,
    downloadImpl: async (_url, dest) => {
      fs.mkdirSync(path.dirname(dest), { recursive: true });
      fs.writeFileSync(dest, payload);
      return { path: dest, sha256: sha, size_bytes: payload.length };
    },
  });
  assert.equal(fs.existsSync(ok.path), true);

  await assert.rejects(() => downloadUpdate({
    asset,
    userDataDir: dir,
    downloadImpl: async (_url, dest) => {
      fs.writeFileSync(dest, "tampered-bytes");
      return { path: dest };
    },
  }), /SHA-256|size/);
  const staged = path.join(dir, "updates", "StarPartySetup.exe");
  assert.equal(fs.existsSync(staged), false);
});

test("auto-download toggle defaults on and persists", () => {
  const dir = tmp();
  assert.equal(loadSettings(dir).autoDownloadInstall, true);
  saveSettings(dir, { autoDownloadInstall: false, lastCheckAt: 9, skippedVersion: "" });
  assert.equal(loadSettings(dir).autoDownloadInstall, false);
});

test("About and update UI name Polaroy Technologies LLC", () => {
  assert.equal(PUBLISHER.company, "Polaroy Technologies LLC");
  assert.equal(PUBLISHER.copyright, "© 2026 Polaroy Technologies LLC");
  assert.equal(PUBLISHER.website, "https://polaroytech.com");
  assert.equal(PUBLISHER.email, "info@polaroytech.com");
  const script = rendererScript();
  assert.match(script, /Polaroy Technologies LLC/);
  assert.match(script, /© 2026 Polaroy Technologies LLC/);
  assert.match(script, /https:\/\/polaroytech\.com/);
  assert.match(script, /info@polaroytech\.com/);
});

test("unsigned manifests and HTTP update URLs are rejected", async () => {
  const unsigned = attachIntegrity({
    schema: 1,
    version: "1.0.4",
    release_notes: "Faster live stack.",
    published_at: "2026-12-26T00:00:00Z",
    platforms: {
      "windows-x64": {
        url: "https://app.polaroystarparty.com/releases/StarPartySetup.exe",
        sha256: "a".repeat(64),
        size_bytes: 1200,
      },
    },
  });
  assert.throws(() => verifyManifestSignature(unsigned, {}), /not signed/);
  const { defaultManifestUrls } = require("./manifest");
  assert.throws(() => defaultManifestUrls({ STARPARTY_UPDATE_URL: "http://evil.example/latest.json" }), /https/);
  assert.deepEqual(
    defaultManifestUrls({ STARPARTY_UPDATE_URL: "http://127.0.0.1:9/latest.json" })[0],
    "http://127.0.0.1:9/latest.json",
  );

  const server = http.createServer((req, res) => {
    if (req.url === "/from") {
      res.writeHead(302, { Location: "http://example.com/plain" });
      res.end();
      return;
    }
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end("{}");
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address();
  await assert.rejects(() => fetchFollow(`http://127.0.0.1:${port}/from`), /HTTPS/);
  server.close();
});

test("Windows silent apply uses NSIS /S and Inno flags when asked", () => {
  assert.deepEqual(windowsSilentArgs({ installer: "nsis" }), ["/S"]);
  assert.deepEqual(windowsSilentArgs({ installer: "inno" }), ["/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS", "/NORESTART"]);
  const plan = windowsApplyPlan({
    installerPath: "C:\\\\Temp\\\\StarPartySetup.exe",
    exePath: "C:\\\\Users\\\\x\\\\AppData\\\\Local\\\\StarParty\\\\StarParty.exe",
    pid: 9,
    asset: { installer: "nsis" },
  });
  assert.deepEqual(plan.args, ["/S"]);
  const mac = macApplyScript({
    waitForPid: 3,
    zipPath: "/tmp/StarParty-mac-arm64.zip",
    stagingDir: "/tmp/stage",
    appPath: "/Applications/Star Party.app",
    backupPath: "/Applications/Star Party.app.sp-previous",
  });
  assert.match(mac, /ditto -x -k/);
  assert.match(mac, /sp-previous/);
});
