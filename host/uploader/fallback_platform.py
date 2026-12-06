"""Linux stand-in used only when `host.platform` has not landed.

It does not change firewall rules, services, or power settings. The real
platform (core) replaces it as soon as `host.platform.get_platform` imports.
"""

from __future__ import annotations

import os
import shutil
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional


class _Guard:
    def release(self) -> None:
        return None


class FallbackPlatform:
    name = "linux"

    def root_dir(self) -> Path:
        env = os.environ.get("STARPARTY_HOME")
        if env:
            return Path(env)
        return Path.home() / ".local" / "share" / "StarPartyHost"

    def logs_dir(self) -> Path:
        path = self.root_dir() / "logs"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def cloudflared_path(self) -> Optional[Path]:
        return None

    def cloudflared_download(self):
        from host.contracts.platform import DownloadSpec
        return DownloadSpec(url="", sha256="", archive="none", member=None, filename="cloudflared")

    def prevent_sleep(self, reason: str) -> _Guard:
        return _Guard()

    def lan_addresses(self) -> list:
        return []

    def default_gateway(self) -> Optional[str]:
        return None

    def wifi_ssid(self) -> Optional[str]:
        return None

    def firewall_hint(self, port: int) -> Optional[str]:
        return None

    def local_network_hint(self) -> Optional[str]:
        return None

    def open_browser(self, url: str) -> None:
        import webbrowser
        try:
            webbrowser.open(url)
        except Exception:
            return None

    def free_disk_bytes(self, path: Path) -> int:
        return int(shutil.disk_usage(path).free)

    def available_memory_bytes(self) -> Optional[int]:
        return None

    @contextmanager
    def file_lock(self, path: Path) -> Iterator[None]:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(path, "a", encoding="utf-8")
        try:
            try:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            except (ImportError, OSError):
                pass
            yield
        finally:
            try:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except (ImportError, OSError):
                pass
            handle.close()

    def atomic_replace(self, src: Path, dst: Path) -> None:
        last: Optional[BaseException] = None
        for _ in range(5):
            try:
                os.replace(src, dst)
                return
            except PermissionError as exc:
                last = exc
                time_sleep()
        if last:
            raise last

    def default_max_concurrent_stacks(self) -> int:
        return 1

    def gpu_backends(self) -> list[str]:
        return ["cpu"]


def time_sleep() -> None:
    import time
    time.sleep(0.1)
