"""Pinned cloudflared 2026.11.2 downloads.

This module is the source of truth for the Windows and Mac setup packages.
``packaging/windows/setup.ps1`` and ``host/platform/windows.py`` must use the
windows-amd64 pin. ``host/platform/macos.py`` must use the darwin-arm64 pin.
A test fails if those copies drift.
"""

from __future__ import annotations

from host.contracts.platform import DownloadSpec

CLOUDFLARED_VERSION = "2026.11.2"

# windows-amd64.exe, 55,470,800 bytes. Copied from host-win-pkg setup.ps1 and
# checked against the official 2026.11.2 release checksum.
CLOUDFLARED_WINDOWS_AMD64_SHA256 = "555b46c85582461d189cac30d14ad05480d612613801be9f110b8ce08c5b2113"
CLOUDFLARED_WINDOWS_AMD64_BYTES = 55_470_800
CLOUDFLARED_WINDOWS_SHA256 = CLOUDFLARED_WINDOWS_AMD64_SHA256
CLOUDFLARED_WINDOWS_AMD64_URL = (
    "https://github.com/cloudflare/cloudflared/releases/download/"
    f"{CLOUDFLARED_VERSION}/cloudflared-windows-amd64.exe"
)

# Official release checksum for cloudflared-darwin-arm64.tgz. The tarball
# contains one member, the Mach-O named cloudflared.
CLOUDFLARED_DARWIN_ARM64_SHA256 = "8654fbdc9057f3e13e95f7892f417f8643113bee1b91ee2388fd0acb05210d55"
CLOUDFLARED_DARWIN_ARM64_URL = (
    "https://github.com/cloudflare/cloudflared/releases/download/"
    f"{CLOUDFLARED_VERSION}/cloudflared-darwin-arm64.tgz"
)


def windows_download_spec() -> DownloadSpec:
    return DownloadSpec(
        url=CLOUDFLARED_WINDOWS_AMD64_URL,
        sha256=CLOUDFLARED_WINDOWS_AMD64_SHA256,
        archive="none",
        member=None,
        filename="cloudflared-windows-amd64.exe",
    )


def darwin_arm64_download_spec() -> DownloadSpec:
    return DownloadSpec(
        url=CLOUDFLARED_DARWIN_ARM64_URL,
        sha256=CLOUDFLARED_DARWIN_ARM64_SHA256,
        archive="tgz",
        member="cloudflared",
        filename="cloudflared-darwin-arm64.tgz",
    )


def cloudflared_download_spec() -> DownloadSpec:
    """The Windows asset. Linux and the fake platform expose this pin."""
    return windows_download_spec()
