"use strict";

const fs = require("fs");
const path = require("path");

function splashRoot(fromDir) {
  const packed = path.join(fromDir, "splash");
  if (fs.existsSync(path.join(packed, "host.js"))) return packed;
  return path.join(fromDir, "..", "..", "desktop-splash");
}

function loadHost(fromDir) {
  return require(path.join(splashRoot(fromDir), "host.js"));
}

module.exports = { splashRoot, loadHost };
