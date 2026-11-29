"""Platform factory and the Linux implementation.

``get_platform()`` selects by ``sys.platform``. ``STARPARTY_PLATFORM=fake``
(tests) returns ``host.platform.fake.FakePlatform``. Windows and macOS
implementations live in ``host.platform.windows`` and ``host.platform.macos``
(other agents). This module is the POSIX default those call sites use until
then, and the implementation CI runs on Linux.
"""

from __future__ import annotations

import fcntl
import os
import shutil
import socket
import sys
import time
import webbrowser
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

from host.contracts.platform import DownloadSpec, LanAddress

# Pinned cloudflared the setup scripts download. The Windows binary size in
# DESIGN.md section 5 is release 2026.11.2. The sha256 is filled from that
# release's checksum file when it is published; an empty string means the pin
# is not verified yet and setup must refuse to download.
CLOUDFLARED_VERSION = "2026.11.2"
CLOUDFLARED_WINDOWS_SHA256 = ""


def cloudflared_download_spec() -> DownloadSpec:
    return DownloadSpec(
        url=(
            "https://github.com/cloudflare/cloudflared/releases/download/"
            f"{CLOUDFLARED_VERSION}/cloudflared-windows-amd64.exe"
        ),
        sha256=CLOUDFLARED_WINDOWS_SHA256,
        archive="none",
        member=None,
        filename="cloudflared-windows-amd64.exe",
    )


@contextmanager
def posix_file_lock(path: Path) -> Iterator[None]:
    """Exclusive lock via fcntl.flock. Same process, different fds block."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(path, "a+")
    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        finally:
            fh.close()


def posix_atomic_replace(src: Path, dst: Path) -> None:
    """os.replace, retried 5 times at 100 ms on PermissionError (Windows readers)."""
    src, dst = Path(src), Path(dst)
    last: Optional[BaseException] = None
    for attempt in range(5):
        try:
            os.replace(src, dst)
            return
        except PermissionError as exc:
            last = exc
            if attempt < 4:
                time.sleep(0.1)
    assert last is not None
    raise last


def proc_available_bytes() -> Optional[int]:
    try:
        text = Path("/proc/meminfo").read_text(encoding="utf-8")
    except OSError:
        return None
    for line in text.splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) * 1024
    return None


def free_disk_bytes(path: Path) -> int:
    probe = Path(path)
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    return int(shutil.disk_usage(probe).free)


def _private_ipv4(ip: str) -> bool:
    parts = ip.split(".")
    if len(parts) != 4:
        return False
    try:
        a, b = int(parts[0]), int(parts[1])
    except ValueError:
        return False
    if a == 10:
        return True
    if a == 172 and 16 <= b <= 31:
        return True
    if a == 192 and b == 168:
        return True
    if a == 169 and b == 254:
        return True
    return False


class _NoopSleep:
    def __init__(self) -> None:
        self.released = False

    def release(self) -> None:
        self.released = True


class LinuxPlatform:
    """POSIX host. Makes no firewall, registry, or service changes."""

    name = "linux"

    def root_dir(self) -> Path:
        env = os.environ.get("STARPARTY_HOME")
        if env:
            path = Path(env)
        else:
            path = Path.home() / ".local" / "share" / "StarPartyHost"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def logs_dir(self) -> Path:
        path = self.root_dir() / "logs"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def cloudflared_path(self) -> Optional[Path]:
        candidate = self.root_dir() / "bin" / "cloudflared"
        return candidate if candidate.is_file() else None

    def cloudflared_download(self) -> DownloadSpec:
        return cloudflared_download_spec()

    def prevent_sleep(self, reason: str) -> _NoopSleep:
        return _NoopSleep()

    def lan_addresses(self) -> list[LanAddress]:
        ip = _udp_route_ip()
        if not ip or ip.startswith("127."):
            return []
        return [LanAddress(ip=ip, iface="route", netmask="255.255.255.0", is_private=_private_ipv4(ip))]

    def default_gateway(self) -> Optional[str]:
        try:
            text = Path("/proc/net/route").read_text(encoding="utf-8")
        except OSError:
            return None
        for line in text.splitlines()[1:]:
            cols = line.split()
            if len(cols) < 3 or cols[1] != "00000000":
                continue
            raw = cols[2]
            if len(raw) != 8:
                continue
            octets = [str(int(raw[i:i + 2], 16)) for i in (6, 4, 2, 0)]
            return ".".join(octets)
        return None

    def wifi_ssid(self) -> Optional[str]:
        return None

    def firewall_hint(self, port: int) -> Optional[str]:
        return None

    def local_network_hint(self) -> Optional[str]:
        return None

    def open_browser(self, url: str) -> None:
        webbrowser.open(url)

    def free_disk_bytes(self, path: Path) -> int:
        return free_disk_bytes(path)

    def available_memory_bytes(self) -> Optional[int]:
        return proc_available_bytes()

    def file_lock(self, path: Path):
        return posix_file_lock(path)

    def atomic_replace(self, src: Path, dst: Path) -> None:
        posix_atomic_replace(src, dst)

    def default_max_concurrent_stacks(self) -> int:
        return 2

    def gpu_backends(self) -> list[str]:
        return ["cpu"]


def _udp_route_ip() -> Optional[str]:
    """Local IPv4 the routing table would use. UDP connect does not send a packet."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("192.0.2.1", 9))
        ip = sock.getsockname()[0]
    except OSError:
        return None
    finally:
        sock.close()
    return ip


def get_platform():
    """Return the Platform for this process.

    ``STARPARTY_PLATFORM=fake`` is the test double. Otherwise ``sys.platform``
    selects Windows, macOS, or this Linux default.
    """
    choice = os.environ.get("STARPARTY_PLATFORM", "").strip().lower()
    if choice == "fake":
        from host.platform.fake import FakePlatform
        return FakePlatform()
    if choice in {"windows", "win32"} or (not choice and sys.platform == "win32"):
        from host.platform.windows import WindowsPlatform
        return WindowsPlatform()
    if choice in {"macos", "darwin"} or (not choice and sys.platform == "darwin"):
        from host.platform.macos import MacOSPlatform
        return MacOSPlatform()
    if choice in {"linux"} or not choice:
        return LinuxPlatform()
    raise ImportError(f"unknown STARPARTY_PLATFORM {choice!r}")
