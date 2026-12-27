"use strict";

const path = require("node:path");

function windowsSilentArgs(asset) {
  const kind = String((asset && asset.installer) || "nsis").toLowerCase();
  if (kind === "inno") {
    return ["/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS", "/NORESTART"];
  }
  return ["/S"];
}

function windowsApplyPlan({ installerPath, exePath, pid, asset }) {
  return {
    platform: "win32",
    waitForPid: pid || 0,
    installer: installerPath,
    args: windowsSilentArgs(asset),
    relaunch: exePath,
    rollback: null,
  };
}

function macApplyPlan({ zipPath, appPath, stagingDir, pid }) {
  const appName = path.basename(appPath);
  return {
    platform: "darwin",
    waitForPid: pid || 0,
    zipPath,
    stagingDir,
    appPath,
    backupPath: appPath + ".sp-previous",
    extractedApp: path.join(stagingDir, appName),
    relaunch: appPath,
  };
}

function applyPlan(opts) {
  if (opts.platform === "win32") return windowsApplyPlan(opts);
  return macApplyPlan(opts);
}

function windowsApplyScript(plan) {
  const installer = String(plan.installer).replace(/'/g, "''");
  const relaunch = String(plan.relaunch).replace(/'/g, "''");
  const args = plan.args.map((a) => "'" + String(a).replace(/'/g, "''") + "'").join(",");
  return [
    "$ErrorActionPreference = 'Stop'",
    "$pidToWait = " + Number(plan.waitForPid || 0),
    "if ($pidToWait -gt 0) {",
    "  $deadline = (Get-Date).AddSeconds(60)",
    "  while ((Get-Date) -lt $deadline) {",
    "    $alive = Get-Process -Id $pidToWait -ErrorAction SilentlyContinue",
    "    if (-not $alive) { break }",
    "    Start-Sleep -Milliseconds 250",
    "  }",
    "}",
    "Start-Process -FilePath '" + installer + "' -ArgumentList @(" + args + ") -Wait",
    "Start-Process -FilePath '" + relaunch + "'",
    "",
  ].join("\r\n");
}

function macApplyScript(plan) {
  const q = (value) => "'" + String(value).replace(/'/g, "'\\''") + "'";
  return [
    "#!/bin/bash",
    "set -euo pipefail",
    "PID=" + Number(plan.waitForPid || 0),
    "if [ \"$PID\" -gt 0 ]; then",
    "  for _ in $(seq 1 120); do",
    "    if ! kill -0 \"$PID\" 2>/dev/null; then break; fi",
    "    sleep 0.25",
    "  done",
    "fi",
    "STAGE=" + q(plan.stagingDir),
    "ZIP=" + q(plan.zipPath),
    "APP=" + q(plan.appPath),
    "BACKUP=" + q(plan.backupPath),
    "mkdir -p \"$STAGE\"",
    "rm -rf \"$STAGE\"/*",
    "ditto -x -k \"$ZIP\" \"$STAGE\"",
    "NEW=$(find \"$STAGE\" -maxdepth 2 -name '*.app' -print -quit)",
    "if [ -z \"$NEW\" ]; then echo 'update archive has no .app' >&2; exit 1; fi",
    "rm -rf \"$BACKUP\"",
    "if [ -d \"$APP\" ]; then mv \"$APP\" \"$BACKUP\"; fi",
    "if ! mv \"$NEW\" \"$APP\"; then",
    "  if [ -d \"$BACKUP\" ]; then mv \"$BACKUP\" \"$APP\"; fi",
    "  exit 1",
    "fi",
    "open \"$APP\"",
    "",
  ].join("\n");
}

module.exports = {
  windowsSilentArgs,
  windowsApplyPlan,
  macApplyPlan,
  applyPlan,
  windowsApplyScript,
  macApplyScript,
};
