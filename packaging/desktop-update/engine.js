"use strict";

const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { isNewer } = require("./semver");
const {
  ManifestError,
  defaultManifestUrls,
  parseManifest,
  verifyManifestSignature,
  platformKey,
} = require("./manifest");
const { verifyPackage, rejectTampered } = require("./verify");
const { stackingSessionActive, shouldDeferInstall } = require("./session");
const { loadSettings, saveSettings, shouldCheckNow } = require("./settings");
const { applyPlan } = require("./apply");
const { fetchJson, downloadToFile, isOfflineError } = require("./download");

function stagingDir(userDataDir) {
  return path.join(userDataDir || os.tmpdir(), "updates");
}

async function fetchManifest({ urls, fetchJsonImpl, env } = {}) {
  const list = urls && urls.length ? urls : defaultManifestUrls(env);
  const getter = fetchJsonImpl || fetchJson;
  let lastError = null;
  let sawOffline = false;
  for (const url of list) {
    try {
      const body = await getter(url, { timeoutMs: 8000 });
      const manifest = parseManifest(body);
      verifyManifestSignature(manifest, env);
      return { ok: true, url, manifest };
    } catch (err) {
      lastError = err;
      if (isOfflineError(err)) sawOffline = true;
    }
  }
  return {
    ok: false,
    offline: sawOffline || isOfflineError(lastError),
    error: lastError ? String(lastError.message || lastError) : "no update manifest",
  };
}

async function checkForUpdates(opts) {
  const {
    currentVersion,
    userDataDir,
    platform,
    arch,
    force,
    env,
    now,
    fetchJsonImpl,
    urls,
  } = opts;
  const settings = loadSettings(userDataDir);
  if (!shouldCheckNow({ lastCheckAt: settings.lastCheckAt, now: now || Date.now(), force: !!force })) {
    return { ok: true, skipped: true, reason: "rate-limited", settings, currentVersion };
  }
  const fetched = await fetchManifest({ urls, fetchJsonImpl, env });
  settings.lastCheckAt = now || Date.now();
  saveSettings(userDataDir, settings);
  if (!fetched.ok) {
    return {
      ok: false,
      offline: !!fetched.offline,
      error: fetched.error,
      settings,
      currentVersion,
    };
  }
  const key = platformKey(platform, arch);
  const asset = key ? fetched.manifest.platforms[key] : null;
  const available = !!(asset && isNewer(fetched.manifest.version, currentVersion));
  return {
    ok: true,
    available,
    currentVersion,
    latestVersion: fetched.manifest.version,
    releaseNotes: fetched.manifest.release_notes,
    publishedAt: fetched.manifest.published_at,
    manifest: fetched.manifest,
    asset: asset || null,
    platform: key,
    settings,
    source: fetched.url,
  };
}

async function downloadUpdate(opts) {
  const { asset, userDataDir, downloadImpl, onProgress } = opts;
  if (!asset) throw new ManifestError("no package for this platform");
  const dir = stagingDir(userDataDir);
  fs.mkdirSync(dir, { recursive: true });
  const name = path.basename(new URL(asset.url).pathname) || "StarPartyUpdate.bin";
  const dest = path.join(dir, name);
  const getter = downloadImpl || downloadToFile;
  let downloaded;
  try {
    downloaded = await getter(asset.url, dest, {
      expectedSize: asset.size_bytes,
      onProgress,
    });
  } catch (err) {
    rejectTampered(dest);
    throw err;
  }
  try {
    verifyPackage(dest, asset.sha256, asset.size_bytes);
  } catch (err) {
    rejectTampered(dest);
    rejectTampered(dest + ".part");
    throw err;
  }
  if (downloaded && downloaded.sha256 && downloaded.sha256 !== asset.sha256) {
    rejectTampered(dest);
    throw new ManifestError("update package SHA-256 does not match the manifest");
  }
  return { path: dest, sha256: asset.sha256, size_bytes: asset.size_bytes };
}

function planInstall(opts) {
  const sessionActive = stackingSessionActive(opts.session);
  const defer = shouldDeferInstall({
    autoInstall: opts.autoInstall !== false,
    sessionActive,
    userRequested: !!opts.userRequested,
  });
  const plan = applyPlan({
    platform: opts.platform,
    installerPath: opts.packagePath,
    zipPath: opts.packagePath,
    exePath: opts.exePath,
    appPath: opts.appPath,
    stagingDir: path.join(stagingDir(opts.userDataDir), "stage"),
    pid: opts.pid,
    asset: opts.asset,
  });
  return {
    defer,
    sessionActive,
    ready: !defer,
    banner: sessionActive
      ? ("Update v" + opts.version + " ready — Restart to apply")
      : "",
    plan,
  };
}

async function runUpdateCycle(opts) {
  const check = await checkForUpdates(opts);
  if (!check.ok || !check.available) return { ...check, downloaded: null, install: null };
  const settings = check.settings || loadSettings(opts.userDataDir);
  if (!settings.autoDownloadInstall && !opts.forceDownload) {
    return { ...check, downloaded: null, install: null, waitingForUser: true };
  }
  let downloaded;
  try {
    downloaded = await downloadUpdate({
      asset: check.asset,
      userDataDir: opts.userDataDir,
      downloadImpl: opts.downloadImpl,
      onProgress: opts.onProgress,
    });
  } catch (err) {
    return {
      ...check,
      ok: false,
      error: String(err.message || err),
      downloaded: null,
      install: null,
      offline: isOfflineError(err),
    };
  }
  const install = planInstall({
    session: opts.session,
    autoInstall: settings.autoDownloadInstall,
    userRequested: !!opts.userRequestedInstall,
    platform: opts.platform,
    packagePath: downloaded.path,
    exePath: opts.exePath,
    appPath: opts.appPath,
    userDataDir: opts.userDataDir,
    pid: opts.pid,
    asset: check.asset,
    version: check.latestVersion,
  });
  return { ...check, downloaded, install };
}

module.exports = {
  stagingDir,
  fetchManifest,
  checkForUpdates,
  downloadUpdate,
  planInstall,
  runUpdateCycle,
};
