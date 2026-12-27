"use strict";

const crypto = require("node:crypto");
const { parseSemver } = require("./semver");

const SCHEMA = 1;
const PLATFORMS = ["windows-x64", "macos-arm64"];
const SHA256_RE = /^[0-9a-f]{64}$/;
const LIVE_SERVER = "https://app.polaroystarparty.com";
const GITHUB_LATEST = "https://github.com/lrldlum/star-party/releases/latest/download/latest.json";
const BAKED_UPDATE_PUBKEY = require("./update_pubkey");

class ManifestError extends Error {
  constructor(message) {
    super(message);
    this.name = "ManifestError";
    this.code = "bad-manifest";
  }
}

function isLoopbackHost(hostname) {
  const host = String(hostname || "").toLowerCase();
  return host === "127.0.0.1" || host === "localhost" || host === "::1" || host === "[::1]";
}

function requireHttpsUrl(url, field, { allowLoopbackHttp = false } = {}) {
  let parsed;
  try { parsed = new URL(String(url || "").trim()); }
  catch { throw new ManifestError(field + " must be an https URL without credentials"); }
  const loopbackHttp = allowLoopbackHttp && parsed.protocol === "http:" && isLoopbackHost(parsed.hostname);
  if ((!loopbackHttp && parsed.protocol !== "https:") || !parsed.hostname || parsed.username || parsed.password) {
    throw new ManifestError(field + " must be an https URL without credentials");
  }
  return parsed.toString();
}

function defaultManifestUrls(env) {
  const source = env || process.env;
  const urls = [];
  const configured = String(source.STARPARTY_UPDATE_URL || "").trim();
  if (configured) urls.push(requireHttpsUrl(configured, "STARPARTY_UPDATE_URL", { allowLoopbackHttp: true }));
  urls.push(LIVE_SERVER + "/api/updates/latest.json");
  urls.push(GITHUB_LATEST);
  return [...new Set(urls)];
}

function platformAsset(raw, name) {
  if (!raw || typeof raw !== "object") throw new ManifestError("platforms." + name + " must be an object");
  const url = requireHttpsUrl(raw.url, "platforms." + name + ".url");
  const sha256 = String(raw.sha256 || "").trim().toLowerCase();
  if (!SHA256_RE.test(sha256)) {
    throw new ManifestError("platforms." + name + ".sha256 must be 64 lowercase hex characters");
  }
  const size = Number(raw.size_bytes);
  if (!Number.isInteger(size) || size <= 0) {
    throw new ManifestError("platforms." + name + ".size_bytes must be a positive integer");
  }
  const asset = { url, sha256, size_bytes: size };
  if (raw.installer != null) {
    const kind = String(raw.installer).trim().toLowerCase();
    if (!["nsis", "inno", "zip", "dmg"].includes(kind)) {
      throw new ManifestError("platforms." + name + ".installer is not a known kind");
    }
    asset.installer = kind;
  }
  if (raw.silent != null) asset.silent = !!raw.silent;
  if (raw.archive) asset.archive = String(raw.archive);
  if (raw.app_name) asset.app_name = String(raw.app_name);
  if (raw.delta != null) {
    if (!raw.delta || typeof raw.delta !== "object") {
      throw new ManifestError("platforms." + name + ".delta must be an object");
    }
    const deltaSha = String(raw.delta.sha256 || "").trim().toLowerCase();
    const deltaSize = Number(raw.delta.size_bytes);
    if (!SHA256_RE.test(deltaSha) || !Number.isInteger(deltaSize) || deltaSize <= 0) {
      throw new ManifestError("platforms." + name + ".delta is incomplete");
    }
    asset.delta = {
      url: requireHttpsUrl(raw.delta.url, "platforms." + name + ".delta.url"),
      sha256: deltaSha,
      size_bytes: deltaSize,
      from_version: String(raw.delta.from_version || ""),
    };
  }
  return asset;
}

function canonicalBody(manifest) {
  const platforms = {};
  const incoming = (manifest && manifest.platforms) || {};
  for (const name of PLATFORMS) {
    if (incoming[name]) platforms[name] = incoming[name];
  }
  const body = {
    schema: Number(manifest.schema || SCHEMA),
    version: String(manifest.version || ""),
    release_notes: String(manifest.release_notes || ""),
    published_at: String(manifest.published_at || ""),
    platforms,
  };
  if (manifest.channel) body.channel = String(manifest.channel);
  return body;
}

function sortValue(value) {
  if (Array.isArray(value)) return value.map(sortValue);
  if (value && typeof value === "object") {
    const out = {};
    for (const key of Object.keys(value).sort()) out[key] = sortValue(value[key]);
    return out;
  }
  return value;
}

function canonicalBytes(manifest) {
  return Buffer.from(JSON.stringify(sortValue(canonicalBody(manifest))), "utf8");
}

function manifestSha256(manifest) {
  return crypto.createHash("sha256").update(canonicalBytes(manifest)).digest("hex");
}

function parseManifest(raw, { verifyHash = true } = {}) {
  let data = raw;
  if (Buffer.isBuffer(data)) data = data.toString("utf8");
  if (typeof data === "string") {
    try { data = JSON.parse(data); }
    catch { throw new ManifestError("manifest is not valid JSON"); }
  }
  if (!data || typeof data !== "object" || Array.isArray(data)) {
    throw new ManifestError("manifest must be a JSON object");
  }
  const schema = Number(data.schema || SCHEMA);
  if (schema !== SCHEMA) throw new ManifestError("unsupported manifest schema " + schema);
  const version = String(data.version || "").trim();
  parseSemver(version);
  const published = String(data.published_at || "").trim();
  if (!published) throw new ManifestError("published_at is required");
  if (!data.platforms || typeof data.platforms !== "object") {
    throw new ManifestError("platforms is required");
  }
  const platforms = {};
  for (const [name, asset] of Object.entries(data.platforms)) {
    if (!PLATFORMS.includes(name)) continue;
    platforms[name] = platformAsset(asset, name);
  }
  if (!Object.keys(platforms).length) {
    throw new ManifestError("manifest has no supported platform packages");
  }
  const parsed = {
    schema,
    version: version.replace(/^v/, ""),
    release_notes: String(data.release_notes || ""),
    published_at: published,
    platforms,
  };
  if (data.channel) parsed.channel = String(data.channel);
  const digest = manifestSha256(parsed);
  const claimed = String(data.manifest_sha256 || "").trim().toLowerCase();
  if (verifyHash) {
    if (!claimed) throw new ManifestError("manifest_sha256 is required");
    if (claimed !== digest) throw new ManifestError("manifest_sha256 does not match the canonical body");
  }
  parsed.manifest_sha256 = digest;
  if (data.signature) {
    parsed.signature = String(data.signature);
    parsed.signature_alg = String(data.signature_alg || "ed25519");
  }
  return parsed;
}

function attachIntegrity(manifest) {
  const parsed = parseManifest(manifest, { verifyHash: false });
  parsed.manifest_sha256 = manifestSha256(parsed);
  return parsed;
}

function verifyHmac(manifest, key) {
  if (!manifest || !manifest.signature || !key) return false;
  const expected = crypto.createHmac("sha256", String(key)).update(canonicalBytes(manifest)).digest("hex");
  const actual = String(manifest.signature).trim().toLowerCase();
  if (expected.length !== actual.length) return false;
  return crypto.timingSafeEqual(Buffer.from(expected, "utf8"), Buffer.from(actual, "utf8"));
}

function verifyEd25519(manifest, publicKey) {
  if (!manifest || !manifest.signature || !publicKey) return false;
  try {
    const key = publicKey.includes("BEGIN")
      ? publicKey
      : crypto.createPublicKey({
        key: Buffer.from(String(publicKey), "base64"),
        format: "der",
        type: "spki",
      });
    return crypto.verify(null, canonicalBytes(manifest), key, Buffer.from(String(manifest.signature), "base64"));
  } catch {
    return false;
  }
}

function verifyManifestSignature(manifest, env) {
  const source = env || process.env;
  const pub = String(source.STARPARTY_UPDATE_PUBKEY || BAKED_UPDATE_PUBKEY || "").trim();
  const hmacKey = String(source.STARPARTY_UPDATE_HMAC_KEY || "").trim();
  if (!manifest.signature) {
    throw new ManifestError("update manifest is not signed");
  }
  const alg = String(manifest.signature_alg || "ed25519");
  if (alg === "hmac-sha256") {
    if (!hmacKey) throw new ManifestError("HMAC key is not configured");
    if (!verifyHmac(manifest, hmacKey)) throw new ManifestError("update manifest HMAC is invalid");
    return { ok: true, signed: true, alg };
  }
  if (!pub) throw new ManifestError("update public key is not configured");
  if (!verifyEd25519(manifest, pub)) throw new ManifestError("update manifest signature is invalid");
  return { ok: true, signed: true, alg: "ed25519" };
}

function platformKey(platform, arch) {
  if (platform === "win32") return "windows-x64";
  if (platform === "darwin" && (arch === "arm64" || arch === "aarch64")) return "macos-arm64";
  if (platform === "darwin") return "macos-arm64";
  return null;
}

module.exports = {
  SCHEMA,
  PLATFORMS,
  LIVE_SERVER,
  GITHUB_LATEST,
  ManifestError,
  defaultManifestUrls,
  requireHttpsUrl,
  isLoopbackHost,
  BAKED_UPDATE_PUBKEY,
  parseManifest,
  attachIntegrity,
  canonicalBody,
  canonicalBytes,
  manifestSha256,
  verifyHmac,
  verifyEd25519,
  verifyManifestSignature,
  platformKey,
};
