"""Desktop update manifest schema, hash, package verification, and HTTP endpoint."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.update_manifest import (
    ManifestError,
    attach_integrity,
    build_manifest,
    compare_semver,
    is_newer,
    parse_manifest,
    parse_semver,
    sha256_file,
    verify_hmac,
    verify_package,
)
from app.update_routes import router as update_router


def _platforms(tmp_path: Path | None = None) -> dict:
    windows = {
        "url": "https://app.polaroystarparty.com/releases/StarPartySetup.exe",
        "sha256": "a" * 64,
        "size_bytes": 1200,
        "installer": "nsis",
        "silent": True,
    }
    mac = {
        "url": "https://app.polaroystarparty.com/releases/StarParty-mac-arm64.zip",
        "sha256": "b" * 64,
        "size_bytes": 3400,
        "installer": "zip",
        "archive": "zip",
        "app_name": "Star Party.app",
    }
    if tmp_path is not None:
        win_file = tmp_path / "StarPartySetup.exe"
        win_file.write_bytes(b"windows-setup")
        mac_file = tmp_path / "StarParty-mac-arm64.zip"
        mac_file.write_bytes(b"mac-zip-bytes")
        windows["sha256"] = sha256_file(win_file)
        windows["size_bytes"] = win_file.stat().st_size
        mac["sha256"] = sha256_file(mac_file)
        mac["size_bytes"] = mac_file.stat().st_size
    return {"windows-x64": windows, "macos-arm64": mac}


def _manifest(**overrides):
    body = build_manifest(
        version="1.0.4",
        release_notes="Faster live stack.",
        published_at="2026-12-26T00:00:00Z",
        platforms=_platforms(),
    )
    body.update(overrides)
    if "manifest_sha256" not in overrides and "platforms" not in overrides and "version" not in overrides:
        return body
    return attach_integrity(body) if "manifest_sha256" not in overrides else body


def test_semver_orders_core_and_prerelease():
    assert parse_semver("v1.2.3")[:3] == (1, 2, 3)
    assert parse_semver("1.0.3.4")[:4] == (1, 0, 3, 4)
    assert compare_semver("1.0.4", "1.0.3.4") == 1
    assert compare_semver("1.0.3.4", "1.0.3.3") == 1
    assert compare_semver("1.0.3", "1.0.3") == 0
    assert compare_semver("1.0.3-alpha", "1.0.3") == -1
    assert is_newer("1.0.4", "1.0.3")
    assert not is_newer("1.0.3", "1.0.4")
    with pytest.raises(ManifestError):
        parse_semver("nightly")


def test_parse_manifest_requires_platform_hashes():
    parsed = parse_manifest(_manifest())
    assert parsed["version"] == "1.0.4"
    assert parsed["platforms"]["windows-x64"]["installer"] == "nsis"
    assert parsed["platforms"]["macos-arm64"]["sha256"] == "b" * 64
    bad = _manifest()
    bad["platforms"]["windows-x64"]["sha256"] = "nope"
    with pytest.raises(ManifestError):
        parse_manifest(bad)


def test_manifest_hash_rejects_tampering():
    parsed = parse_manifest(_manifest())
    tampered = dict(parsed)
    tampered["release_notes"] = "tampered"
    with pytest.raises(ManifestError, match="manifest_sha256"):
        parse_manifest(tampered)


def test_package_sha256_pass_and_tamper(tmp_path):
    platforms = _platforms(tmp_path)
    package = tmp_path / "StarPartySetup.exe"
    verify_package(package, platforms["windows-x64"]["sha256"], platforms["windows-x64"]["size_bytes"])
    package.write_bytes(b"WINDOWS-SETUP")  # same length, different bytes
    with pytest.raises(ManifestError, match="SHA-256"):
        verify_package(package, platforms["windows-x64"]["sha256"], platforms["windows-x64"]["size_bytes"])


def test_hmac_signature_round_trip():
    manifest = _manifest()
    key = "unit-test-hmac-key-not-a-secret-for-prod"
    import hashlib
    import hmac
    from app.update_manifest import canonical_bytes

    manifest["signature_alg"] = "hmac-sha256"
    manifest["signature"] = hmac.new(key.encode(), canonical_bytes(manifest), hashlib.sha256).hexdigest()
    assert verify_hmac(manifest, key) is True
    manifest["signature"] = "0" * 64
    assert verify_hmac(manifest, key) is False


def test_latest_json_endpoint_serves_configured_manifest(tmp_path, monkeypatch):
    manifest = _manifest()
    path = tmp_path / "latest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setenv("STARPARTY_UPDATE_MANIFEST", str(path))
    app = FastAPI()
    app.include_router(update_router)
    client = TestClient(app)
    for url in ("/api/updates/latest.json", "/latest.json"):
        response = client.get(url)
        assert response.status_code == 200, url
        body = response.json()
        assert body["version"] == "1.0.4"
        assert body["platforms"]["windows-x64"]["sha256"] == "a" * 64
        assert "manifest_sha256" in body
    channel = client.get("/api/updates/channel")
    assert channel.status_code == 200
    assert any("app.polaroystarparty.com" in url for url in channel.json()["urls"])
    publisher = channel.json()["publisher"]
    assert publisher["company"] == "Polaroy Technologies LLC"
    assert publisher["copyright"] == "© 2026 Polaroy Technologies LLC"
    assert publisher["website"] == "https://polaroytech.com"
    assert publisher["email"] == "info@polaroytech.com"


def test_latest_json_404_when_unpublished(monkeypatch, tmp_path):
    monkeypatch.setenv("STARPARTY_UPDATE_MANIFEST", str(tmp_path / "missing.json"))
    app = FastAPI()
    app.include_router(update_router)
    client = TestClient(app)
    response = client.get("/api/updates/latest.json")
    assert response.status_code == 404
