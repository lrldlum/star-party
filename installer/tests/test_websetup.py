"""Web-installer tests against a local mock download server. No production hosts."""
from __future__ import annotations

import hashlib
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
INSTALLER = ROOT / "installer"
sys.path.insert(0, str(INSTALLER))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import websetup  # noqa: E402
from mock_server import MockDownloadServer, write_payload_zip  # noqa: E402

GO_BIN = ROOT / "installer" / "dist" / "starparty-websetup"
MAC_BOOTSTRAP = ROOT / "installer" / "macos" / "bootstrap.sh"


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


@pytest.fixture
def payload_zip(tmp_path: Path) -> bytes:
    return write_payload_zip(tmp_path / "payload.zip", marker="fresh")


@pytest.fixture
def server(payload_zip: bytes):
    mock = MockDownloadServer(payload_zip, platform_id="linux-amd64")
    mock.start()
    try:
        yield mock
    finally:
        mock.stop()


def _opts(server: MockDownloadServer, install_dir: Path, **kwargs) -> websetup.Options:
    values = dict(
        url=server.manifest_url,
        silent=True,
        launch=False,
        install_dir=str(install_dir),
        platform_id="linux-amd64",
        timeout=2.0,
        retries=3,
        fallback_github=False,
        cache_dir=str(install_dir.parent / "cache"),
    )
    values.update(kwargs)
    return websetup.Options(**values)


def test_manifest_download_verify_and_install(server: MockDownloadServer, tmp_path: Path) -> None:
    install_dir = tmp_path / "app"
    websetup.run_setup(_opts(server, install_dir))
    assert (install_dir / "VERSION.txt").read_text(encoding="utf-8") == "fresh\n"
    assert (install_dir / "StarParty").is_file()
    assert server.manifest_hits >= 1
    assert server.payload_hits >= 1
    leftovers = list((tmp_path / "cache").glob("*.partial"))
    assert leftovers == []


def test_checksum_failure_leaves_no_partial_or_corrupt_install(payload_zip: bytes, tmp_path: Path) -> None:
    mock = MockDownloadServer(payload_zip, platform_id="linux-amd64", sha256="0" * 64)
    mock.start()
    install_dir = tmp_path / "app"
    install_dir.mkdir()
    (install_dir / "VERSION.txt").write_text("previous\n", encoding="utf-8")
    try:
        with pytest.raises(websetup.SetupError, match="SHA-256"):
            websetup.run_setup(_opts(mock, install_dir, retries=1))
    finally:
        mock.stop()
    assert (install_dir / "VERSION.txt").read_text(encoding="utf-8") == "previous\n"
    cache = tmp_path / "cache"
    if cache.exists():
        assert list(cache.glob("*")) == []


def test_retries_transient_manifest_and_payload_failures(payload_zip: bytes, tmp_path: Path) -> None:
    mock = MockDownloadServer(
        payload_zip,
        platform_id="linux-amd64",
        manifest_failures=1,
        payload_failures=1,
    )
    mock.start()
    try:
        install_dir = tmp_path / "app"
        websetup.run_setup(_opts(mock, install_dir, retries=3))
        assert (install_dir / "VERSION.txt").read_text(encoding="utf-8") == "fresh\n"
        assert mock.manifest_hits >= 2
        assert mock.payload_hits >= 2
    finally:
        mock.stop()


def test_offline_connection_error_is_user_facing(tmp_path: Path) -> None:
    port = _free_port()
    opts = websetup.Options(
        url=f"http://127.0.0.1:{port}/downloads/latest.json",
        silent=True,
        launch=False,
        install_dir=str(tmp_path / "app"),
        platform_id="linux-amd64",
        timeout=1.0,
        retries=1,
        fallback_github=False,
    )
    with pytest.raises(websetup.SetupError, match="Can't reach the Star Party download server"):
        websetup.run_setup(opts)
    assert not (tmp_path / "app" / "StarParty").exists()


def test_timeout_is_user_facing(payload_zip: bytes, tmp_path: Path) -> None:
    mock = MockDownloadServer(payload_zip, platform_id="linux-amd64", hang_manifest=True)
    mock.start()
    try:
        started = time.monotonic()
        with pytest.raises(websetup.SetupError, match="timed out|Can't reach"):
            websetup.run_setup(_opts(mock, tmp_path / "app", timeout=1.0, retries=1))
        assert time.monotonic() - started < 8
    finally:
        mock.stop()


def test_cli_flags_channel_url_silent(server: MockDownloadServer, tmp_path: Path) -> None:
    install_dir = tmp_path / "cli-app"
    result = subprocess.run(
        [
            sys.executable,
            str(INSTALLER / "websetup.py"),
            "--url",
            server.manifest_url,
            "--channel",
            "staging",
            "--silent",
            "--no-launch",
            "--install-dir",
            str(install_dir),
            "--platform",
            "linux-amd64",
            "--no-github-fallback",
            "--cache-dir",
            str(tmp_path / "cache"),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert (install_dir / "VERSION.txt").is_file()


def test_channel_selects_default_manifest_path() -> None:
    urls = websetup.default_manifest_urls("beta", "")
    assert urls[0].endswith("/downloads/beta/latest.json")
    stable = websetup.default_manifest_urls("stable", "")
    assert stable[0].endswith("/downloads/latest.json")
    explicit = websetup.default_manifest_urls("stable", "http://127.0.0.1:9/custom.json")
    assert explicit == ["http://127.0.0.1:9/custom.json"]


def test_parse_manifest_requires_sha256(server: MockDownloadServer) -> None:
    import json

    raw = server.manifest()
    raw["platforms"]["linux-amd64"]["sha256"] = "nope"
    with pytest.raises(websetup.SetupError, match="SHA-256"):
        websetup.parse_manifest(json.dumps(raw).encode("utf-8"), "linux-amd64", "stable")


def _ensure_go_binary() -> Path:
    if GO_BIN.is_file() and os.access(GO_BIN, os.X_OK):
        return GO_BIN
    subprocess.check_call(
        ["go", "build", "-o", str(GO_BIN), "."],
        cwd=ROOT / "installer" / "windows",
    )
    return GO_BIN


def test_go_launcher_checksum_pass_and_fail(server: MockDownloadServer, payload_zip: bytes, tmp_path: Path) -> None:
    binary = _ensure_go_binary()
    install_dir = tmp_path / "go-app"
    ok = subprocess.run(
        [
            str(binary),
            "-url",
            server.manifest_url,
            "-silent",
            "-no-launch",
            "-install-dir",
            str(install_dir),
            "-platform",
            "linux-amd64",
            "-no-github-fallback",
            "-cache-dir",
            str(tmp_path / "go-cache"),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert ok.returncode == 0, ok.stderr
    assert (install_dir / "VERSION.txt").read_text(encoding="utf-8") == "fresh\n"

    bad = MockDownloadServer(payload_zip, platform_id="linux-amd64", sha256="f" * 64)
    bad.start()
    bad_dir = tmp_path / "go-bad"
    try:
        failed = subprocess.run(
            [
                str(binary),
                "-url",
                bad.manifest_url,
                "-silent",
                "-no-launch",
                "-install-dir",
                str(bad_dir),
                "-platform",
                "linux-amd64",
                "-retries",
                "1",
                "-no-github-fallback",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
    finally:
        bad.stop()
    assert failed.returncode != 0
    assert "SHA-256" in failed.stderr
    assert not (bad_dir / "StarParty").exists()


def test_macos_bootstrap_script_installs_from_mock(server_macos, tmp_path: Path) -> None:
    install_dir = tmp_path / "Applications"
    result = subprocess.run(
        [
            "bash",
            str(MAC_BOOTSTRAP),
            "--url",
            server_macos.manifest_url,
            "--silent",
            "--no-launch",
            "--install-dir",
            str(install_dir),
            "--no-github-fallback",
            "--cache-dir",
            str(tmp_path / "mac-cache"),
        ],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "STARPARTY_PLATFORM_ID": "macos-arm64"},
    )
    assert result.returncode == 0, result.stderr + result.stdout
    assert (install_dir / "Star Party.app").is_dir() or (install_dir / "VERSION.txt").is_file()


@pytest.fixture
def server_macos(tmp_path: Path):
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("Star Party.app/Contents/MacOS/StarParty", "#!/bin/sh\necho ok\n")
        zf.writestr("Star Party.app/Contents/Info.plist", "<plist></plist>\n")
    payload = buf.getvalue()
    mock = MockDownloadServer(
        payload,
        platform_id="macos-arm64",
        filename="StarParty-mac-arm64.zip",
        kind="zip",
    )
    mock.start()
    try:
        yield mock
    finally:
        mock.stop()


def test_icon_single_source_and_packaging_hooks() -> None:
    icons = ROOT / "assets" / "icons"
    for name in (
        "starparty_installer.ico",
        "starparty_installer.icns",
        "starparty_installer_icon.png",
        "starparty_app.ico",
        "starparty_app.icns",
        "starparty_app_icon.png",
        "starparty.ico",
        "starparty.icns",
        "starparty-512.png",
        "starparty.png",
    ):
        assert (icons / name).is_file(), name
    build = (ROOT / "scripts" / "build_web_installer.sh").read_text(encoding="utf-8")
    assert "assets/icons" in build
    assert "starparty_installer.ico" in build
    assert "starparty_app.ico" in build
    readme = (icons / "README.md").read_text(encoding="utf-8")
    assert "frames-and-star" in readme
    assert "starparty_installer.ico" in readme
    win_installer = (ROOT / "packaging" / "windows" / "desktop" / "build_installer.sh").read_text(encoding="utf-8")
    win_client = (ROOT / "packaging" / "windows" / "desktop" / "build_client.sh").read_text(encoding="utf-8")
    mac_build = (ROOT / "packaging" / "mac" / "desktop" / "build_app.sh").read_text(encoding="utf-8")
    nsi = (ROOT / "packaging" / "windows" / "desktop" / "installer.nsi").read_text(encoding="utf-8")
    nsi_client = (ROOT / "packaging" / "windows" / "desktop" / "installer-client.nsi").read_text(encoding="utf-8")
    assert "assets/icons" in win_installer
    assert "assets/icons" in win_client
    assert "assets/icons" in mac_build
    assert "starparty_installer.ico" in nsi
    assert "starparty_app.ico" in nsi
    assert "UninstallIcon" in nsi
    assert "DisplayIcon" in nsi
    assert "starparty_installer.ico" in nsi_client
    assert "starparty_app.ico" in nsi_client
    mac_setup = (ROOT / "installer" / "macos" / "build_setup_app.sh").read_text(encoding="utf-8")
    assert "starparty_installer.icns" in mac_setup
    assert "CFBundleIconFile" in mac_setup
    assert "NSHumanReadableCopyright" in mac_setup
    assert "© 2026 Polaroy Technologies LLC" in mac_setup
    assert "Polaroy Technologies LLC" in mac_setup
    assert "https://polaroytech.com" in mac_setup
    assert "info@polaroytech.com" in mac_setup
    mac_build = (ROOT / "packaging" / "mac" / "desktop" / "build_app.sh").read_text(encoding="utf-8")
    assert "starparty_app.icns" in mac_build
    versioninfo = (ROOT / "installer" / "windows" / "versioninfo.json").read_text(encoding="utf-8")
    assert '"CompanyName": "Polaroy Technologies LLC"' in versioninfo
    assert '"LegalCopyright": "© 2026 Polaroy Technologies LLC"' in versioninfo
    assert "https://polaroytech.com" in versioninfo
    assert "info@polaroytech.com" in versioninfo
    nsi = (ROOT / "packaging" / "windows" / "desktop" / "installer.nsi").read_text(encoding="utf-8")
    nsi_client = (ROOT / "packaging" / "windows" / "desktop" / "installer-client.nsi").read_text(encoding="utf-8")
    for text in (nsi, nsi_client):
        assert 'CompanyName" "Polaroy Technologies LLC"' in text
        assert 'LegalCopyright" "Copyright © 2026 Polaroy Technologies LLC. All rights reserved."' in text
        assert 'Publisher" "Polaroy Technologies LLC"' in text
    ui = (ROOT / "installer" / "windows" / "ui_windows.go").read_text(encoding="utf-8")
    assert "aboutFooter" in ui


def test_build_script_produces_windows_exe_and_mac_app() -> None:
    subprocess.check_call(["bash", str(ROOT / "scripts" / "build_web_installer.sh")], cwd=ROOT)
    exe = ROOT / "installer" / "dist" / "windows" / "StarPartyWebSetup.exe"
    app = ROOT / "installer" / "dist" / "macos" / "Star Party Setup.app"
    assert exe.is_file()
    assert exe.stat().st_size < 20 * 1024 * 1024
    header = exe.read_bytes()[:2]
    assert header == b"MZ"
    assert (app / "Contents" / "Info.plist").is_file()
    plist = (app / "Contents" / "Info.plist").read_text(encoding="utf-8")
    assert "starparty_installer.icns" in plist
    assert "NSHumanReadableCopyright" in plist
    assert "© 2026 Polaroy Technologies LLC" in plist
    assert "Polaroy Technologies LLC" in plist
    assert "https://polaroytech.com" in plist
    assert "info@polaroytech.com" in plist
    assert (app / "Contents" / "Resources" / "starparty_installer.icns").is_file()
    exe_bytes = exe.read_bytes()
    assert "Polaroy Technologies LLC".encode("utf-16le") in exe_bytes or b"Polaroy Technologies LLC" in exe_bytes
    assert (ROOT / "installer" / "dist" / "windows" / "starparty_installer.ico").is_file()
    assert (ROOT / "installer" / "dist" / "windows" / "starparty_app.ico").is_file()
    assert (app / "Contents" / "MacOS" / "StarPartySetup").is_file()
    digest = hashlib.sha256(exe.read_bytes()).hexdigest()
    sums = (ROOT / "installer" / "dist" / "SHA256SUMS.txt").read_text(encoding="utf-8")
    assert digest in sums


def test_https_and_filename_guards() -> None:
    with pytest.raises(websetup.SetupError, match="HTTPS"):
        websetup.require_download_url("http://evil.example/StarPartySetup.exe")
    assert websetup.require_download_url("https://app.polaroystarparty.com/StarPartySetup.exe").startswith("https://")
    assert websetup.require_download_url("http://127.0.0.1:9/payload.zip").startswith("http://127.0.0.1")
    with pytest.raises(websetup.SetupError, match="safe file name"):
        websetup.safe_payload_filename("../../escape.exe")
    with pytest.raises(websetup.SetupError, match="safe file name"):
        websetup.safe_payload_filename("nested/StarPartySetup.exe")
    assert websetup.safe_payload_filename("StarPartySetup.exe") == "StarPartySetup.exe"


def test_redirect_handler_rejects_https_to_http_downgrade() -> None:
    handler = websetup._SafeRedirectHandler()
    with pytest.raises(websetup.SetupError, match="HTTPS"):
        handler.redirect_request(None, None, 302, "Found", {}, "http://evil.example/payload.zip")
    redirected = handler.redirect_request(
        urllib.request.Request("https://app.polaroystarparty.com/latest.json"),
        None,
        302,
        "Found",
        {},
        "https://app.polaroystarparty.com/payload.zip",
    )
    assert redirected.full_url.startswith("https://")


def test_sources_do_not_embed_secrets_or_lan_addresses() -> None:
    banned = ("BEGIN PRIVATE", "host_key=", "192.168.", "password=", "polaroy-host01")
    for path in [
        INSTALLER / "websetup.py",
        INSTALLER / "windows" / "setup.go",
        INSTALLER / "macos" / "bootstrap.sh",
        ROOT / "scripts" / "build_web_installer.sh",
    ]:
        text = path.read_text(encoding="utf-8")
        for needle in banned:
            assert needle not in text, f"{path} contains {needle}"
