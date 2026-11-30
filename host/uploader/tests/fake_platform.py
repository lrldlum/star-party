"""Minimal platform for uploader tests. No system changes."""

from __future__ import annotations

import os
from pathlib import Path


class FakePlatform:
    name = "linux"

    def __init__(self, home: Path) -> None:
        self.home = Path(home)
        self.opened: str | None = None

    def root_dir(self) -> Path:
        return self.home

    def logs_dir(self) -> Path:
        return self.home / "logs"

    def cloudflared_path(self):
        return None

    def cloudflared_download(self):
        from host.contracts.platform import DownloadSpec
        return DownloadSpec(url="", sha256="", archive="none", member=None, filename="cloudflared")

    def prevent_sleep(self, reason: str):
        return self

    def release(self) -> None:
        return None

    def lan_addresses(self) -> list:
        return []

    def default_gateway(self):
        return None

    def wifi_ssid(self):
        return None

    def firewall_hint(self, port: int):
        return None

    def local_network_hint(self):
        return None

    def open_browser(self, url: str) -> None:
        self.opened = url

    def free_disk_bytes(self, path: Path) -> int:
        return 1 << 40

    def available_memory_bytes(self):
        return None

    def file_lock(self, path: Path):
        from contextlib import nullcontext
        return nullcontext()

    def atomic_replace(self, src: Path, dst: Path) -> None:
        os.replace(src, dst)

    def default_max_concurrent_stacks(self) -> int:
        return 1

    def gpu_backends(self) -> list[str]:
        return ["cpu"]
