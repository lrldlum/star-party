"""The cloudflared 2026.11.2 pins are the release checksums, and copies match."""

from __future__ import annotations

import re
from pathlib import Path

from host.platform.cloudflared import (
    CLOUDFLARED_DARWIN_ARM64_SHA256,
    CLOUDFLARED_VERSION,
    CLOUDFLARED_WINDOWS_AMD64_BYTES,
    CLOUDFLARED_WINDOWS_AMD64_SHA256,
    darwin_arm64_download_spec,
    windows_download_spec,
)

ROOT = Path(__file__).resolve().parents[2]
WIN_SHA = "555b46c85582461d189cac30d14ad05480d612613801be9f110b8ce08c5b2113"
DARWIN_SHA = "8654fbdc9057f3e13e95f7892f417f8643113bee1b91ee2388fd0acb05210d55"
_SHA = re.compile(r'"([0-9a-f]{64})"')


def test_windows_pin_is_the_win_pkg_checksum():
    assert CLOUDFLARED_VERSION == "2026.11.2"
    assert CLOUDFLARED_WINDOWS_AMD64_SHA256 == WIN_SHA
    assert CLOUDFLARED_WINDOWS_AMD64_SHA256.startswith("555b46c8")
    assert CLOUDFLARED_WINDOWS_AMD64_BYTES == 55_470_800
    spec = windows_download_spec()
    assert spec.sha256 == WIN_SHA
    assert spec.archive == "none"
    assert spec.filename == "cloudflared-windows-amd64.exe"
    assert spec.url.endswith("/2026.11.2/cloudflared-windows-amd64.exe")


def test_darwin_arm64_pin_is_the_release_checksum():
    assert CLOUDFLARED_DARWIN_ARM64_SHA256 == DARWIN_SHA
    spec = darwin_arm64_download_spec()
    assert spec.sha256 == DARWIN_SHA
    assert spec.archive == "tgz"
    assert spec.member == "cloudflared"
    assert spec.filename == "cloudflared-darwin-arm64.tgz"
    assert spec.url.endswith("/2026.11.2/cloudflared-darwin-arm64.tgz")


def _quoted_sha(text: str, marker: str) -> str:
    """The 64-hex literal on the assignment that contains ``marker``."""
    for line in text.splitlines():
        if marker not in line or "=" not in line:
            continue
        found = _SHA.search(line)
        if found:
            return found.group(1)
    raise AssertionError(f"no sha256 near {marker}")


def test_packaging_and_platform_copies_match_the_source_of_truth():
    """When win-pkg or mac-pkg is in the tree, their pins must equal this module."""
    setup = ROOT / "packaging" / "windows" / "setup.ps1"
    if setup.is_file():
        assert _quoted_sha(setup.read_text(encoding="utf-8"), "CloudflaredSha") == WIN_SHA
    windows = ROOT / "host" / "platform" / "windows.py"
    if windows.is_file():
        assert _quoted_sha(windows.read_text(encoding="utf-8"), "CLOUDFLARED_SHA256") == WIN_SHA
    macos = ROOT / "host" / "platform" / "macos.py"
    if macos.is_file():
        assert _quoted_sha(macos.read_text(encoding="utf-8"), "CLOUDFLARED_SHA256") == DARWIN_SHA
