"use strict";

const fs = require("fs");
const path = require("path");

function updaterRoot() {
  const packed = path.join(__dirname, "updater");
  if (fs.existsSync(path.join(packed, "host.js"))) return packed;
  return path.join(__dirname, "..", "..", "desktop-update");
}

function loadHost() {
  return require(path.join(updaterRoot(), "host.js"));
}

module.exports = { updaterRoot, loadHost };
