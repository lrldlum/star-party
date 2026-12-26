"""Reference Platform for tests. No real sleep guard, no browser, fixed LAN address.

``root_dir`` honours ``STARPARTY_HOME``. Callers (tests) point that at a temp
directory so nothing is written into the repo or a user profile.
"""

from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Optional

from host.contracts.platform import DownloadSpec, LanAddress
from host.platform import cloudflared_download_spec, posix_atomic_replace, posix_file_lock

_FAKE_LAN = LanAddress(ip="192.168.1.50", iface="fake0", netmask="255.255.255.0", is_private=True)


def _os_name() -> str:
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


class _NoopSleep:
    def __init__(self) -> None:
        self.released = False

    def release(self) -> None:
        self.released = True


class FakePlatform:
    name = _os_name()

    def __init__(self) -> None:
        self.opened: list[str] = []
        self.sleeps: list[str] = []
        self.free_override: Optional[int] = None
        self._root: Optional[Path] = None

    def root_dir(self) -> Path:
        env = os.environ.get("STARPARTY_HOME")
        if env:
            path = Path(env)
            path.mkdir(parents=True, exist_ok=True)
            return path
        if self._root is None:
            self._root = Path(tempfile.mkdtemp(prefix="starparty-fake-"))
            atexit.register(lambda p=self._root: shutil.rmtree(p, ignore_errors=True))
        return self._root

    def logs_dir(self) -> Path:
        path = self.root_dir() / "logs"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def cloudflared_path(self) -> Optional[Path]:
        return None

    def cloudflared_download(self) -> DownloadSpec:
        return cloudflared_download_spec()

    def prevent_sleep(self, reason: str) -> _NoopSleep:
        self.sleeps.append(reason)
        return _NoopSleep()

    def lan_addresses(self) -> list[LanAddress]:
        return [_FAKE_LAN]

    def default_gateway(self) -> Optional[str]:
        return "192.168.1.1"

    def wifi_ssid(self) -> Optional[str]:
        return None

    def firewall_hint(self, port: int) -> Optional[str]:
        return (
            "The operating system may ask to allow Star Party Host on private networks. "
            "The app does not change the firewall."
        )

    def local_network_hint(self) -> Optional[str]:
        return None

    def open_browser(self, url: str) -> None:
        self.opened.append(url)

    def free_disk_bytes(self, path: Path) -> int:
        if self.free_override is not None:
            return int(self.free_override)
        probe = Path(path)
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        return int(shutil.disk_usage(probe).free)

    def available_memory_bytes(self) -> Optional[int]:
        # None: the engine keeps its own /proc reading. A number here would cap it.
        return None

    def file_lock(self, path: Path):
        return posix_file_lock(path)

    def atomic_replace(self, src: Path, dst: Path) -> None:
        posix_atomic_replace(src, dst)

    def default_max_concurrent_stacks(self) -> int:
        return 1 if sys.platform == "darwin" else 2

    def gpu_backends(self) -> list[str]:
        if sys.platform == "win32":
            return ["cuda", "cpu"]
        if sys.platform == "darwin":
            return ["metal", "mps", "cpu"]
        return ["cpu"]
