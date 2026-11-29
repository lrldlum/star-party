"""macOS Platform implementation for the Star Party Host app.

Data stays under ~/Library/Application Support/StarPartyHost (or STARPARTY_HOME).
This module never changes system settings: no firewall rules, no launch agents,
no preference changes, no admin. Sleep prevention is a caffeinate process that
stops when the guard is released or when this process exits.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator, Literal, Optional

try:
    from host.contracts.platform import DownloadSpec, LanAddress
except ImportError:  # core has not landed; shapes match DESIGN.md 3.4
    @dataclass(frozen=True)
    class LanAddress:
        ip: str
        iface: str
        netmask: str
        is_private: bool

    @dataclass(frozen=True)
    class DownloadSpec:
        url: str
        sha256: str
        archive: Literal["none", "tgz", "zip"]
        member: Optional[str]
        filename: str


# cloudflared 2026.11.2 darwin-arm64 asset, hashed from the GitHub release tarball.
# Member inside the tarball is the arm64 Mach-O named "cloudflared".
CLOUDFLARED_VERSION = "2026.11.2"
CLOUDFLARED_FILENAME = "cloudflared-darwin-arm64.tgz"
CLOUDFLARED_MEMBER = "cloudflared"
CLOUDFLARED_SHA256 = "f6d58eeec91ad1ec5fd1f7e4a587303772929b2625be5d24068033851c36ff55"
CLOUDFLARED_URL = (
    "https://github.com/cloudflare/cloudflared/releases/download/"
    f"{CLOUDFLARED_VERSION}/{CLOUDFLARED_FILENAME}"
)

FIREWALL_HINT = (
    "macOS may ask whether Star Party Host may accept incoming network connections. Click Allow."
)
LOCAL_NETWORK_HINT = (
    "macOS asks for Local Network access so Star Party can find your ASIAIR. "
    "Click Allow; if you clicked Don't Allow, enable it in "
    "System Settings > Privacy & Security > Local Network."
)

_HIDDEN_SSID = {"", "<redacted>", "redacted", "<none>"}
Run = Callable[..., subprocess.CompletedProcess[str]]
Popen = Callable[..., subprocess.Popen[str]]


class CaffeinateGuard:
    """Stops the caffeinate process started for one party."""

    def __init__(self, process: subprocess.Popen[str], reason: str) -> None:
        self._process = process
        self.reason = reason
        self._released = False

    def release(self) -> None:
        if self._released:
            return
        self._released = True
        if self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait(timeout=5)


def _is_private_ipv4(ip: str) -> bool:
    parts = ip.split(".")
    if len(parts) != 4:
        return False
    try:
        octets = [int(part) for part in parts]
    except ValueError:
        return False
    if any(octet < 0 or octet > 255 for octet in octets):
        return False
    a, b = octets[0], octets[1]
    if a == 10:
        return True
    if a == 172 and 16 <= b <= 31:
        return True
    if a == 192 and b == 168:
        return True
    return False


def _dotted_netmask(mask: str) -> str:
    text = mask.strip()
    if text.startswith("0x") or text.startswith("0X"):
        value = int(text, 16)
        return ".".join(str((value >> shift) & 0xFF) for shift in (24, 16, 8, 0))
    return text


def parse_ifconfig(text: str) -> list[LanAddress]:
    """Parse `ifconfig` output into non-loopback IPv4 addresses."""
    found: list[LanAddress] = []
    iface = ""
    for raw in text.splitlines():
        if raw and not raw[0].isspace() and ":" in raw:
            iface = raw.split(":", 1)[0].strip()
            continue
        match = re.search(r"\binet\s+(\d+\.\d+\.\d+\.\d+)\s+netmask\s+(\S+)", raw)
        if not match or not iface:
            continue
        ip = match.group(1)
        if ip.startswith("127."):
            continue
        found.append(
            LanAddress(
                ip=ip,
                iface=iface,
                netmask=_dotted_netmask(match.group(2)),
                is_private=_is_private_ipv4(ip),
            )
        )
    return found


def parse_default_gateway(text: str) -> Optional[str]:
    """Parse `route -n get default` and return the gateway IPv4, if any."""
    for raw in text.splitlines():
        match = re.match(r"\s*gateway:\s+(\d+\.\d+\.\d+\.\d+)\s*$", raw)
        if match:
            return match.group(1)
    return None


def _ssid_hidden(ssid: str) -> bool:
    return ssid.strip().lower() in _HIDDEN_SSID


def classify_networksetup(text: str) -> tuple[str, Optional[str]]:
    """Return (ssid|none|hidden|unknown, ssid-or-None) for networksetup output."""
    lowered = text.lower()
    if "not associated" in lowered or "not a wi-fi interface" in lowered or "not a wifi interface" in lowered:
        return "none", None
    for raw in text.splitlines():
        if ":" not in raw:
            continue
        label, _, value = raw.partition(":")
        if "wi-fi network" in label.lower() or label.strip().lower() == "ssid":
            ssid = value.strip()
            if _ssid_hidden(ssid):
                return "hidden", None
            if ssid:
                return "ssid", ssid
    if text.strip():
        return "unknown", None
    return "unknown", None


def parse_system_profiler_ssid(text: str) -> Optional[str]:
    """Read the SSID from `system_profiler SPAirPortDataType`, or None when macOS hides it."""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if "Current Network Information" not in line:
            continue
        for nxt in lines[index + 1 : index + 8]:
            stripped = nxt.strip()
            if not stripped:
                continue
            if stripped.endswith(":") and not stripped.lower().startswith("phy "):
                name = stripped[:-1].strip()
                if _ssid_hidden(name):
                    return None
                return name or None
        return None
    return None


def _page_count(line: str) -> Optional[int]:
    match = re.search(r"(\d+)", line)
    if not match:
        return None
    return int(match.group(1))


def parse_available_memory(vm_stat: str, memsize_text: str = "") -> Optional[int]:
    """Bytes free+inactive from vm_stat, capped by hw.memsize when that text is present."""
    page = 4096
    page_match = re.search(r"page size of (\d+) bytes", vm_stat, flags=re.IGNORECASE)
    if page_match:
        page = int(page_match.group(1))
    free: Optional[int] = None
    inactive: Optional[int] = None
    for raw in vm_stat.splitlines():
        lowered = raw.lower()
        if lowered.startswith("pages free:"):
            free = _page_count(raw)
        elif lowered.startswith("pages inactive:"):
            inactive = _page_count(raw)
    if free is None or inactive is None:
        return None
    available = (free + inactive) * page
    size_match = re.search(r"(\d+)", memsize_text)
    if size_match:
        total = int(size_match.group(1))
        if total > 0:
            available = min(available, total)
    return available


class MacOSPlatform:
    """DESIGN.md 3.4 Platform for Justin's M1 Mac (macOS 14+, arm64)."""

    name: Literal["windows", "macos", "linux"] = "macos"

    def __init__(self, run: Optional[Run] = None, popen: Optional[Popen] = None) -> None:
        self._run = run or subprocess.run
        self._popen = popen or subprocess.Popen

    def root_dir(self) -> Path:
        override = os.environ.get("STARPARTY_HOME", "").strip()
        if override:
            return Path(override).expanduser()
        return Path.home() / "Library" / "Application Support" / "StarPartyHost"

    def logs_dir(self) -> Path:
        return self.root_dir() / "logs"

    def cloudflared_path(self) -> Optional[Path]:
        """Bundled binary at <app>/Contents/Resources/bin/cloudflared, if it is there."""
        candidates: list[Path] = []
        env = os.environ.get("STARPARTY_CLOUDFLARED", "").strip()
        if env:
            candidates.append(Path(env))
        if getattr(sys, "frozen", False):
            contents = Path(sys.executable).resolve().parent.parent
            # The shipped path is Contents/Resources/bin. PyInstaller also drops
            # data files under Contents/Frameworks; accept either.
            candidates.append(contents / "Resources" / "bin" / "cloudflared")
            candidates.append(contents / "Frameworks" / "bin" / "cloudflared")
            meipass = getattr(sys, "_MEIPASS", "")
            if meipass:
                candidates.append(Path(meipass) / "bin" / "cloudflared")
        here = Path(__file__).resolve()
        # host/platform/macos.py -> repo root is parents[2]
        if len(here.parents) >= 3:
            candidates.append(here.parents[2] / "packaging" / "mac" / "vendor" / "cloudflared")
        for candidate in candidates:
            if candidate.is_file():
                return candidate
        return None

    def cloudflared_download(self) -> DownloadSpec:
        return DownloadSpec(
            url=CLOUDFLARED_URL,
            sha256=CLOUDFLARED_SHA256,
            archive="tgz",
            member=CLOUDFLARED_MEMBER,
            filename=CLOUDFLARED_FILENAME,
        )

    def prevent_sleep(self, reason: str) -> CaffeinateGuard:
        """Spawn `caffeinate -i -w <pid>`. `reason` is not placed on the command line."""
        process = self._popen(
            ["caffeinate", "-i", "-w", str(os.getpid())],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return CaffeinateGuard(process, reason)

    def lan_addresses(self) -> list[LanAddress]:
        text = self._run_text(["ifconfig"], timeout=10)
        if text is None:
            return []
        return parse_ifconfig(text)

    def default_gateway(self) -> Optional[str]:
        text = self._run_text(["route", "-n", "get", "default"], timeout=10)
        if text is None:
            return None
        return parse_default_gateway(text)

    def wifi_ssid(self) -> Optional[str]:
        """SSID via networksetup, then system_profiler. None when macOS hides it.

        The private Wi-Fi framework is intentionally not used.
        """
        text = self._run_text(["networksetup", "-getairportnetwork", "en0"], timeout=15)
        if text is not None:
            status, ssid = classify_networksetup(text)
            if status == "ssid":
                return ssid
            if status == "none":
                return None
        profiler = self._run_text(["system_profiler", "SPAirPortDataType"], timeout=60)
        if profiler is None:
            return None
        return parse_system_profiler_ssid(profiler)

    def firewall_hint(self, port: int) -> Optional[str]:
        if port <= 0 or port > 65535:
            return None
        return FIREWALL_HINT

    def local_network_hint(self) -> Optional[str]:
        return LOCAL_NETWORK_HINT

    def open_browser(self, url: str) -> None:
        if not re.match(r"https?://\S+$", url):
            raise ValueError("url must be http or https")
        self._popen(["open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def free_disk_bytes(self, path: Path) -> int:
        current = Path(path)
        while not current.exists():
            parent = current.parent
            if parent == current:
                break
            current = parent
        return int(shutil.disk_usage(current).free)

    def available_memory_bytes(self) -> Optional[int]:
        vm = self._run_text(["vm_stat"], timeout=10)
        memsize = self._run_text(["sysctl", "hw.memsize"], timeout=10) or ""
        if vm:
            parsed = parse_available_memory(vm, memsize)
            if parsed is not None:
                return parsed
        return _psutil_available()

    @contextmanager
    def file_lock(self, path: Path) -> Iterator[None]:
        import fcntl

        path.parent.mkdir(parents=True, exist_ok=True)
        handle = path.open("a+")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            yield
        finally:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            finally:
                handle.close()

    def atomic_replace(self, src: Path, dst: Path) -> None:
        os.replace(src, dst)

    def default_max_concurrent_stacks(self) -> int:
        return 1

    def gpu_backends(self) -> list[str]:
        return ["metal", "cpu"]

    def _run_text(self, args: list[str], timeout: float) -> Optional[str]:
        try:
            completed = self._run(
                args,
                capture_output=True,
                text=True,
                check=False,
                timeout=timeout,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        stdout = getattr(completed, "stdout", "") or ""
        code = getattr(completed, "returncode", 1)
        if code != 0 and not stdout.strip():
            return None
        return stdout


def _psutil_available() -> Optional[int]:
    try:
        import psutil
    except ImportError:
        return None
    return int(psutil.virtual_memory().available)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
