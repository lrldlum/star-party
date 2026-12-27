"use strict";

const crypto = require("node:crypto");
const fs = require("node:fs");
const http = require("node:http");
const https = require("node:https");
const path = require("node:path");
const { ManifestError } = require("./manifest");

function requestOnce(url, { timeoutMs, headers } = {}) {
  return new Promise((resolve, reject) => {
    let parsed;
    try { parsed = new URL(url); }
    catch (err) { reject(err); return; }
    const lib = parsed.protocol === "http:" ? http : https;
    const req = lib.get(parsed, { timeout: timeoutMs || 15000, headers: headers || {} }, (res) => {
      resolve({ res, parsed });
    });
    req.on("error", reject);
    req.on("timeout", () => { req.destroy(); reject(Object.assign(new Error("timeout"), { code: "timeout" })); });
  });
}

function assertSafeUpdateUrl(url) {
  let parsed;
  try { parsed = new URL(String(url || "")); }
  catch { throw new ManifestError("update URL is invalid"); }
  const loopback = parsed.hostname === "127.0.0.1" || parsed.hostname === "localhost" || parsed.hostname === "::1" || parsed.hostname === "[::1]";
  if (parsed.protocol === "https:") return parsed;
  if (parsed.protocol === "http:" && loopback) return parsed;
  throw new ManifestError("update URL must stay on HTTPS");
}

async function fetchFollow(url, opts, hops = 0) {
  if (hops > 5) throw new ManifestError("too many redirects");
  assertSafeUpdateUrl(url);
  const { res } = await requestOnce(url, opts);
  const status = res.statusCode || 0;
  if (status >= 300 && status < 400 && res.headers.location) {
    res.resume();
    const next = new URL(res.headers.location, url).toString();
    assertSafeUpdateUrl(next);
    return fetchFollow(next, opts, hops + 1);
  }
  return res;
}

async function fetchJson(url, opts) {
  const res = await fetchFollow(url, opts);
  const status = res.statusCode || 0;
  const chunks = [];
  for await (const chunk of res) chunks.push(chunk);
  const body = Buffer.concat(chunks).toString("utf8");
  if (status !== 200) {
    const err = new Error("manifest HTTP " + status);
    err.code = "http";
    err.status = status;
    throw err;
  }
  return body;
}

async function downloadToFile(url, dest, { timeoutMs, expectedSize, onProgress } = {}) {
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  const tmp = dest + ".part";
  const res = await fetchFollow(url, { timeoutMs: timeoutMs || 120000 });
  const status = res.statusCode || 0;
  if (status !== 200) {
    res.resume();
    throw new ManifestError("package HTTP " + status);
  }
  const total = Number(res.headers["content-length"] || expectedSize || 0);
  const hash = crypto.createHash("sha256");
  const out = fs.createWriteStream(tmp);
  let received = 0;
  try {
    for await (const chunk of res) {
      received += chunk.length;
      hash.update(chunk);
      if (!out.write(chunk)) {
        await new Promise((resolve) => out.once("drain", resolve));
      }
      if (onProgress) onProgress({ received, total, ratio: total ? received / total : 0 });
    }
    await new Promise((resolve, reject) => {
      out.end(() => resolve());
      out.on("error", reject);
    });
  } catch (err) {
    out.destroy();
    try { fs.rmSync(tmp, { force: true }); } catch { /* ignore */ }
    throw err;
  }
  fs.renameSync(tmp, dest);
  return { path: dest, sha256: hash.digest("hex"), size_bytes: received };
}

function isOfflineError(err) {
  if (!err) return false;
  const code = String(err.code || "");
  if (["ENOTFOUND", "EAI_AGAIN", "ECONNREFUSED", "ECONNRESET", "ETIMEDOUT", "ENETUNREACH", "timeout"].includes(code)) {
    return true;
  }
  const text = String(err.message || err);
  return /network|offline|getaddrinfo|timed out|timeout/i.test(text);
}

module.exports = { fetchJson, downloadToFile, isOfflineError, fetchFollow, assertSafeUpdateUrl };
