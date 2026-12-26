"""Star Party desktop update manifest: schema, canonical hash, and load helpers.

The live server and the desktop apps share this contract. Package integrity is
SHA-256. The manifest itself carries ``manifest_sha256`` of the canonical body
and an optional Ed25519 or HMAC-SHA256 signature. Private keys never live in
the repo; the release machine signs, and clients verify with a public key or
an HMAC key from the environment.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

SCHEMA = 1
PLATFORMS = ("windows-x64", "macos-arm64")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
SEMVER_RE = re.compile(
    r"^v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:\.(0|[1-9]\d*))?"
    r"(?:-([0-9A-Za-z.-]+))?(?:\+([0-9A-Za-z.-]+))?$"
)
DEFAULT_MANIFEST_PATHS = (
    "STARPARTY_UPDATE_MANIFEST",
)
LIVE_SERVER = "https://app.polaroystarparty.com"
GITHUB_LATEST = "https://github.com/lrldlum/star-party/releases/latest/download/latest.json"


class ManifestError(ValueError):
    """The update manifest is missing, malformed, or fails an integrity check."""


def default_manifest_urls() -> list[str]:
    configured = (os.environ.get("STARPARTY_UPDATE_URL") or "").strip()
    urls: list[str] = []
    if configured:
        urls.append(configured)
    urls.append(f"{LIVE_SERVER}/api/updates/latest.json")
    urls.append(GITHUB_LATEST)
    # Keep order, drop duplicates.
    seen: set[str] = set()
    out: list[str] = []
    for url in urls:
        if url not in seen:
            seen.add(url)
            out.append(url)
    return out


def parse_semver(value: str) -> tuple[int, int, int, int, str]:
    text = str(value or "").strip()
    match = SEMVER_RE.match(text)
    if not match:
        raise ManifestError(f"version is not semver: {value!r}")
    major, minor, patch, revision, pre, _build = match.groups()
    return int(major), int(minor), int(patch), int(revision or 0), pre or ""


def compare_semver(left: str, right: str) -> int:
    """Return -1 if left < right, 0 if equal, 1 if left > right.

    Star Party desktop builds use a fourth numeric field (1.0.3.4). A missing
    fourth field is treated as 0, so 1.0.4 is newer than 1.0.3.4.
    """
    a = parse_semver(left)
    b = parse_semver(right)
    for i in range(4):
        if a[i] != b[i]:
            return -1 if a[i] < b[i] else 1
    # A prerelease is older than the same core version without one.
    if a[4] == b[4]:
        return 0
    if not a[4]:
        return 1
    if not b[4]:
        return -1
    return -1 if a[4] < b[4] else 1


def is_newer(latest: str, current: str) -> bool:
    return compare_semver(latest, current) > 0


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _require_https_url(url: str, field: str) -> str:
    text = str(url or "").strip()
    parsed = urlparse(text)
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
        raise ManifestError(f"{field} must be an https URL without credentials")
    return text


def _platform_asset(raw: Any, name: str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ManifestError(f"platforms.{name} must be an object")
    url = _require_https_url(raw.get("url"), f"platforms.{name}.url")
    sha = str(raw.get("sha256") or "").strip().lower()
    if not SHA256_RE.match(sha):
        raise ManifestError(f"platforms.{name}.sha256 must be 64 lowercase hex characters")
    try:
        size = int(raw.get("size_bytes"))
    except (TypeError, ValueError) as exc:
        raise ManifestError(f"platforms.{name}.size_bytes must be a positive integer") from exc
    if size <= 0:
        raise ManifestError(f"platforms.{name}.size_bytes must be a positive integer")
    asset: dict[str, Any] = {"url": url, "sha256": sha, "size_bytes": size}
    installer = raw.get("installer")
    if installer is not None:
        kind = str(installer).strip().lower()
        if kind not in {"nsis", "inno", "zip", "dmg"}:
            raise ManifestError(f"platforms.{name}.installer is not a known kind")
        asset["installer"] = kind
    if raw.get("silent") is not None:
        asset["silent"] = bool(raw.get("silent"))
    if raw.get("delta") is not None:
        delta = raw.get("delta")
        if not isinstance(delta, dict):
            raise ManifestError(f"platforms.{name}.delta must be an object")
        asset["delta"] = {
            "url": _require_https_url(delta.get("url"), f"platforms.{name}.delta.url"),
            "sha256": str(delta.get("sha256") or "").strip().lower(),
            "size_bytes": int(delta.get("size_bytes") or 0),
            "from_version": str(delta.get("from_version") or ""),
        }
        if not SHA256_RE.match(asset["delta"]["sha256"]) or asset["delta"]["size_bytes"] <= 0:
            raise ManifestError(f"platforms.{name}.delta is incomplete")
    if raw.get("archive"):
        asset["archive"] = str(raw.get("archive"))
    if raw.get("app_name"):
        asset["app_name"] = str(raw.get("app_name"))
    return asset


def canonical_body(manifest: dict[str, Any]) -> dict[str, Any]:
    """Fields that are hashed and signed. Signature fields are excluded."""
    platforms = {}
    raw_platforms = manifest.get("platforms") or {}
    for name in PLATFORMS:
        if name in raw_platforms:
            platforms[name] = raw_platforms[name]
    body = {
        "schema": int(manifest.get("schema") or SCHEMA),
        "version": str(manifest.get("version") or ""),
        "release_notes": str(manifest.get("release_notes") or ""),
        "published_at": str(manifest.get("published_at") or ""),
        "platforms": platforms,
    }
    if manifest.get("channel"):
        body["channel"] = str(manifest.get("channel"))
    return body


def canonical_bytes(manifest: dict[str, Any]) -> bytes:
    return json.dumps(canonical_body(manifest), sort_keys=True, separators=(",", ":")).encode("utf-8")


def manifest_sha256(manifest: dict[str, Any]) -> str:
    return sha256_hex(canonical_bytes(manifest))


def parse_manifest(raw: Any, *, verify_hash: bool = True) -> dict[str, Any]:
    if isinstance(raw, (bytes, bytearray)):
        try:
            raw = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ManifestError("manifest is not valid JSON") from exc
    elif isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ManifestError("manifest is not valid JSON") from exc
    if not isinstance(raw, dict):
        raise ManifestError("manifest must be a JSON object")
    schema = int(raw.get("schema") or SCHEMA)
    if schema != SCHEMA:
        raise ManifestError(f"unsupported manifest schema {schema}")
    version = str(raw.get("version") or "").strip()
    parse_semver(version)
    published = str(raw.get("published_at") or "").strip()
    if not published:
        raise ManifestError("published_at is required")
    platforms_in = raw.get("platforms")
    if not isinstance(platforms_in, dict) or not platforms_in:
        raise ManifestError("platforms is required")
    platforms = {}
    for name, asset in platforms_in.items():
        if name not in PLATFORMS:
            continue
        platforms[name] = _platform_asset(asset, name)
    if not platforms:
        raise ManifestError("manifest has no supported platform packages")
    parsed: dict[str, Any] = {
        "schema": schema,
        "version": version.lstrip("v"),
        "release_notes": str(raw.get("release_notes") or ""),
        "published_at": published,
        "platforms": platforms,
    }
    if raw.get("channel"):
        parsed["channel"] = str(raw.get("channel"))
    digest = manifest_sha256(parsed)
    claimed = str(raw.get("manifest_sha256") or "").strip().lower()
    if verify_hash:
        if not claimed:
            raise ManifestError("manifest_sha256 is required")
        if claimed != digest:
            raise ManifestError("manifest_sha256 does not match the canonical body")
    parsed["manifest_sha256"] = digest
    if raw.get("signature"):
        parsed["signature"] = str(raw.get("signature"))
        parsed["signature_alg"] = str(raw.get("signature_alg") or "ed25519")
    return parsed


def attach_integrity(manifest: dict[str, Any]) -> dict[str, Any]:
    parsed = parse_manifest(manifest, verify_hash=False)
    parsed["manifest_sha256"] = manifest_sha256(parsed)
    return parsed


def verify_hmac(manifest: dict[str, Any], key: str) -> bool:
    signature = str(manifest.get("signature") or "")
    if not signature or not key:
        return False
    expected = hmac.new(key.encode("utf-8"), canonical_bytes(manifest), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.lower())


def verify_package(path: Path, sha256: str, size_bytes: int | None = None) -> None:
    if not path.is_file():
        raise ManifestError("update package is missing")
    if size_bytes is not None and path.stat().st_size != int(size_bytes):
        raise ManifestError("update package size does not match the manifest")
    actual = sha256_file(path)
    if actual != str(sha256).strip().lower():
        raise ManifestError("update package SHA-256 does not match the manifest")


def load_manifest_file(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ManifestError(f"could not read manifest {path}") from exc
    return parse_manifest(text)


def configured_manifest_path() -> Path | None:
    raw = (os.environ.get("STARPARTY_UPDATE_MANIFEST") or "").strip()
    if raw:
        return Path(raw)
    data = (os.environ.get("DATA_DIR") or os.environ.get("ASTRO_DATA") or "").strip()
    candidates = []
    if data:
        candidates.append(Path(data) / "updates" / "latest.json")
    candidates.append(Path(__file__).resolve().parent / "static" / "updates" / "latest.json")
    for path in candidates:
        if path.is_file():
            return path
    return None


def current_manifest() -> dict[str, Any] | None:
    path = configured_manifest_path()
    if path is None or not path.is_file():
        return None
    return load_manifest_file(path)


def build_manifest(
    *,
    version: str,
    release_notes: str,
    published_at: str,
    platforms: dict[str, Any],
    channel: str = "stable",
) -> dict[str, Any]:
    return attach_integrity({
        "schema": SCHEMA,
        "version": version,
        "release_notes": release_notes,
        "published_at": published_at,
        "channel": channel,
        "platforms": platforms,
    })
