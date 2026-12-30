"use strict";

const fs = require("fs");
const path = require("path");

function splashRoot() {
  const packed = path.join(__dirname, "splash");
  if (fs.existsSync(path.join(packed, "host.js"))) return packed;
  return path.join(__dirname, "..", "..", "desktop-splash");
}

function loadHost() {
  return require(path.join(splashRoot(), "host.js"));
}

module.exports = { splashRoot, loadHost };
