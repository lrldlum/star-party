"""Packaging checks for the macOS desktop app. These run on Linux."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import importlib.util

def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module

HERE = Path(__file__).resolve().parents[1]
info_plist = _load("desktop_info_plist", HERE / "info_plist.py")
_fetch = _load("desktop_fetch_runtime", HERE / "fetch_runtime.py")
CLOUDFLARED = _fetch.CLOUDFLARED
PYTHON = _fetch.PYTHON

ROOT = HERE.parents[2]


def test_info_plist_is_a_gui_app_with_privacy_keys() -> None:
    plist = info_plist.info_plist("1.0.3.4", "7")
    info_plist.assert_plist(plist)
    assert plist["CFBundleIdentifier"] == "com.polaroytech.starparty.desktop"
    assert plist["LSUIElement"] is False
    assert plist["LSMinimumSystemVersion"] == "14.0"
    assert plist["NSBonjourServices"] == ["_smb._tcp"]
    assert "ASIAIR" in str(plist["NSLocalNetworkUsageDescription"])
    assert "USB" in str(plist["NSRemovableVolumesUsageDescription"])
    assert plist["CFBundleIconFile"] == "starparty_app.icns"
    assert plist["NSHumanReadableCopyright"] == "Copyright © 2026 Polaroy Technologies LLC. All rights reserved."


def test_build_script_covers_both_architectures() -> None:
    text = (HERE / "build_app.sh").read_text(encoding="utf-8")
    assert "--arch arm64|x64" in text
    assert "StarParty-mac-$ARCH.dmg" in text
    assert "hdiutil create" in text
    assert "electron-packager" in text
    assert "packaging/desktop-update" in text
    assert "updater" in text
    assert "packaging/desktop-splash" in text
    assert "splash-intro.mp4" in (HERE.parents[1] / "desktop-splash" / "splash-intro.mp4").name
    assert (HERE.parents[1] / "desktop-splash" / "splash-intro.mp4").is_file()
    assert "PYTHONDONTWRITEBYTECODE" in text or "compileall" in text
    assert "compileall" in text
    assert "compileall -q" in text
    assert "|| true" not in text
    assert "docs/images" in text
    assert "import_shims" in text
    assert "python.tgz" in text
    assert '${RUN[@]+"${RUN[@]}"}' in text
    assert "--exclude tests" in text
    assert "starparty_app.icns" in text
    assert "starparty_installer.icns" in text
    assert ".VolumeIcon.icns" in text
    mode = (HERE / "build_app.sh").stat().st_mode
    assert mode & stat.S_IXUSR


def test_runtime_pins_match_downloaded_hashes() -> None:
    assert PYTHON["arm64"]["sha256"] == "608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255"
    assert PYTHON["x64"]["sha256"] == "c6383b7e07bfda82bde259e716b1a66b57e794601bc883c4a60a14d5685fa995"
    assert CLOUDFLARED["arm64"]["sha256"] == "8654fbdc9057f3e13e95f7892f417f8643113bee1b91ee2388fd0acb05210d55"
    assert CLOUDFLARED["x64"]["sha256"] == "870dc2094f98befdd993c455234562be4eee51f8fca6e2e356df4579fa7e6766"


def test_launch_host_never_opens_a_browser_or_requires_cuda() -> None:
    text = (HERE / "launch_host.py").read_text(encoding="utf-8")
    assert "--no-browser" in text
    assert "SIGTERM" in text
    assert "cuda" in text
    assert "open_browser" not in text
    req = (HERE / "requirements-desktop-mac.txt").read_text(encoding="utf-8")
    assert "torch==" in req
    assert "cupy" not in req
    assert "platform_machine == \"arm64\"" in req


def test_windows_desktop_entry_is_unchanged() -> None:
    package = (ROOT / "packaging" / "windows" / "desktop" / "package.json").read_text(encoding="utf-8")
    assert '"main": "client-main.js"' in package
    installer = (ROOT / "packaging" / "windows" / "desktop" / "build_installer.sh").read_text(encoding="utf-8")
    assert "win32" in installer


def test_readme_documents_m1_build() -> None:
    text = (HERE / "README.md").read_text(encoding="utf-8")
    for phrase in (
        "build_app.sh --arch arm64",
        "build_app.sh --arch x64",
        "StarParty-mac-arm64.dmg",
        "Library/Application Support/StarParty",
        "Library/Logs/StarParty",
        "Command-Q",
        "MPS",
    ):
        assert phrase in text


def test_desktop_sources_do_not_embed_secrets() -> None:
    banned = ("BEGIN PRIVATE", "host_key=", "192.168.", "password=")
    for path in HERE.rglob("*"):
        if path.suffix.lower() not in {".js", ".py", ".sh", ".md", ".html", ".json"}:
            continue
        if "node_modules" in path.parts or path.name == "test_desktop_packaging.py":
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for needle in banned:
            assert needle not in text, f"{path} contains {needle}"
