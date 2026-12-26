from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import ContextManager, Literal, Optional, Protocol

@dataclass(frozen=True)
class LanAddress:
    ip: str; iface: str; netmask: str; is_private: bool
@dataclass(frozen=True)
class DownloadSpec:
    url: str; sha256: str; archive: Literal["none", "tgz", "zip"]; member: Optional[str]; filename: str

class SleepGuard(Protocol):
    def release(self) -> None: ...

PLATFORM_API_VERSION = 1
class Platform(Protocol):
    name: Literal["windows", "macos", "linux"]
    def root_dir(self) -> Path: ...                         # 3.2 default, honouring STARPARTY_HOME
    def logs_dir(self) -> Path: ...
    def cloudflared_path(self) -> Optional[Path]: ...       # <app>/bin/cloudflared(.exe) if present; None if not installed
    def cloudflared_download(self) -> DownloadSpec: ...     # pinned release + sha256; used by setup scripts, never at runtime without the user pressing the tunnel toggle
    def prevent_sleep(self, reason: str) -> SleepGuard: ... # Windows SetThreadExecutionState; macOS `caffeinate -i -w <pid>`
    def lan_addresses(self) -> list[LanAddress]: ...
    def default_gateway(self) -> Optional[str]: ...
    def wifi_ssid(self) -> Optional[str]: ...               # None when unknown (no admin rights, no Wi-Fi)
    def firewall_hint(self, port: int) -> Optional[str]: ... # plain text shown on the host page; NEVER changes the firewall
    def local_network_hint(self) -> Optional[str]: ...      # macOS Local Network permission text, else None
    def open_browser(self, url: str) -> None: ...
    def free_disk_bytes(self, path: Path) -> int: ...
    def available_memory_bytes(self) -> Optional[int]: ...
    def file_lock(self, path: Path) -> ContextManager[None]: ...   # cross-process exclusive lock (replaces fcntl.flock)
    def atomic_replace(self, src: Path, dst: Path) -> None: ...    # os.replace with retry on Windows PermissionError (5 x 100 ms)
    def default_max_concurrent_stacks(self) -> int: ...             # Windows: 2; macOS (16 GB unified): 1
    def gpu_backends(self) -> list[str]: ...                        # preference order for STACK_BACKEND=auto: windows ["cuda","cpu"]; macos ["mps","metal","cpu"]
