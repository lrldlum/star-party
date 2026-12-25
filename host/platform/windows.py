"""Windows Platform for the Star Party Host App (DESIGN.md 3.4).

Target: Justin's ASUS TUF Gaming A15 (64-bit Windows, NVIDIA laptop GPU).
The app makes no system changes: these calls only read, or set the current
thread's execution state, which is released by SleepGuard.release().
"""

from __future__ import annotations

import ipaddress
import logging
import os
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator, Literal, Optional

log = logging.getLogger("starparty.host.platform")

# cloudflared 2026.11.2 windows-amd64, hashed from the release asset (55,470,800 bytes).
CLOUDFLARED_VERSION = "2026.11.2"
CLOUDFLARED_URL = (
    "https://github.com/cloudflare/cloudflared/releases/download/"
    "2026.11.2/cloudflared-windows-amd64.exe"
)
# Literal required by host/tests/test_cloudflared_pin.py. Must equal host.platform.cloudflared.
CLOUDFLARED_SHA256 = "555b46c85582461d189cac30d14ad05480d612613801be9f110b8ce08c5b2113"
CLOUDFLARED_FILENAME = "cloudflared.exe"
FIREWALL_HINT = (
    "Windows may ask to allow Star Party Host on private networks. Click Allow access."
)

# SetThreadExecutionState flags (winbase.h).
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001

try:
    from host.contracts.platform import DownloadSpec, LanAddress
except ImportError:  # core has not landed the frozen contracts yet; same fields as DESIGN.md 3.4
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


def is_rfc1918(ip: str) -> bool:
    """True for 10/8, 172.16/12 and 192.168/16. Link-local 169.254/16 is not private here."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if not isinstance(addr, ipaddress.IPv4Address):
        return False
    n = int(addr)
    if (n & 0xFF000000) == 0x0A000000:
        return True
    if (n & 0xFFF00000) == 0xAC100000:
        return True
    if (n & 0xFFFF0000) == 0xC0A80000:
        return True
    return False


def prefix_to_netmask(prefix: int) -> str:
    """IPv4 prefix length to a dotted netmask. Out of range becomes 0.0.0.0."""
    if prefix <= 0 or prefix > 32:
        return "0.0.0.0"
    mask = (0xFFFFFFFF << (32 - prefix)) & 0xFFFFFFFF
    return socket.inet_ntoa(struct.pack("!I", mask))


def addresses_from_rows(rows: list[tuple[str, str, str]]) -> list[LanAddress]:
    """Build LanAddress rows from (ip, interface, netmask). Skips loopback and junk."""
    out: list[LanAddress] = []
    seen: set[str] = set()
    for ip, iface, netmask in rows:
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if not isinstance(addr, ipaddress.IPv4Address):
            continue
        if addr.is_loopback or addr.is_unspecified or addr.is_multicast:
            continue
        if ip in seen:
            continue
        seen.add(ip)
        out.append(LanAddress(ip=ip, iface=iface or "", netmask=netmask or "", is_private=is_rfc1918(ip)))
    return out


def parse_wifi_ssid(text: str) -> Optional[str]:
    """SSID from `netsh wlan show interfaces`. Ignores BSSID. None when not connected."""
    import re

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.upper().startswith("BSSID"):
            continue
        match = re.match(r"^SSID\s*\d*\s*:\s*(.*)$", stripped, re.IGNORECASE)
        if not match:
            continue
        value = match.group(1).strip()
        if value and value.lower() not in {"n/a", "none"}:
            return value
    return None


def routes_from_route_print(text: str) -> list[tuple[str, str, str, int]]:
    """Parse `route print -4` into (dest, mask, gateway, metric). Numeric, so locale-safe."""
    rows: list[tuple[str, str, str, int]] = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 5:
            continue
        dest, mask, gateway, _iface, metric_s = parts[0], parts[1], parts[2], parts[3], parts[4]
        if dest.count(".") != 3 or mask.count(".") != 3:
            continue
        try:
            metric = int(metric_s)
        except ValueError:
            continue
        rows.append((dest, mask, gateway, metric))
    return rows


def pick_default_gateway(rows: list[tuple[str, str, str, int]]) -> Optional[str]:
    """Lowest-metric 0.0.0.0/0 next hop, ignoring on-link placeholders."""
    best: Optional[tuple[int, str]] = None
    for dest, mask, hop, metric in rows:
        if dest != "0.0.0.0" or mask != "0.0.0.0":
            continue
        if hop in {"", "0.0.0.0", "On-link"}:
            continue
        if best is None or metric < best[0]:
            best = (metric, hop)
    return None if best is None else best[1]


def rows_from_powershell_ips(text: str) -> list[tuple[str, str, str]]:
    """Parse `ip|interface|prefix` lines from Get-NetIPAddress."""
    rows: list[tuple[str, str, str]] = []
    for line in text.splitlines():
        parts = line.strip().split("|")
        if len(parts) != 3:
            continue
        ip, iface, prefix_s = (p.strip() for p in parts)
        try:
            prefix = int(prefix_s)
        except ValueError:
            continue
        rows.append((ip, iface, prefix_to_netmask(prefix)))
    return rows


class WindowsSleepGuard:
    """Holds ES_CONTINUOUS|ES_SYSTEM_REQUIRED until release(). A second release() is a no-op."""

    def __init__(self, reason: str, setter: Callable[[int], None]):
        self.reason = reason
        self._setter = setter
        self._released = False
        setter(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)

    def release(self) -> None:
        if self._released:
            return
        self._released = True
        self._setter(ES_CONTINUOUS)


class WindowsPlatform:
    """DESIGN.md 3.4 Platform for Windows. `name` is the literal \"windows\"."""

    name: Literal["windows", "macos", "linux"] = "windows"
    replace_delay_s: float = 0.1

    def root_dir(self) -> Path:
        """%LOCALAPPDATA%\\StarPartyHost, unless STARPARTY_HOME is set."""
        override = os.environ.get("STARPARTY_HOME")
        if override:
            return Path(override)
        local = os.environ.get("LOCALAPPDATA")
        if local:
            return Path(local) / "StarPartyHost"
        return Path.home() / "AppData" / "Local" / "StarPartyHost"

    def logs_dir(self) -> Path:
        return self.root_dir() / "logs"

    def app_dir(self) -> Path:
        """Unzipped kit root: the folder that contains setup.bat and bin\\."""
        env = os.environ.get("STARPARTY_APP")
        if env:
            return Path(env)
        here = Path(__file__).resolve()
        for parent in here.parents:
            if (parent / "setup.bat").is_file() and (parent / "bin").is_dir():
                return parent
        # Zip layout: <kit>/app/host/platform/windows.py
        if len(here.parents) >= 4 and here.parents[2].name == "app":
            return here.parents[3]
        return here.parents[min(2, len(here.parents) - 1)]

    def cloudflared_path(self) -> Optional[Path]:
        candidate = self.app_dir() / "bin" / CLOUDFLARED_FILENAME
        if candidate.is_file():
            return candidate
        return None

    def cloudflared_download(self) -> DownloadSpec:
        from host.platform.cloudflared import windows_download_spec
        spec = windows_download_spec()
        if spec.sha256 != CLOUDFLARED_SHA256:
            raise RuntimeError("cloudflared pin drifted from host.platform.cloudflared")
        return spec

    def prevent_sleep(self, reason: str) -> WindowsSleepGuard:
        return WindowsSleepGuard(reason, self._set_execution_state)

    def _set_execution_state(self, flags: int) -> None:
        if sys.platform != "win32":
            return
        import ctypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        fn = kernel.SetThreadExecutionState
        fn.argtypes = [ctypes.c_uint]
        fn.restype = ctypes.c_uint
        fn(flags)

    def lan_addresses(self) -> list[LanAddress]:
        try:
            rows = self._adapter_rows()
        except Exception as exc:
            log.warning("lan_addresses failed (%s: %s)", exc.__class__.__name__, exc)
            return []
        return addresses_from_rows(rows)

    def _adapter_rows(self) -> list[tuple[str, str, str]]:
        if sys.platform != "win32":
            return []
        try:
            rows = _win32_adapter_rows()
        except Exception as exc:
            log.warning("GetAdaptersAddresses failed (%s: %s)", exc.__class__.__name__, exc)
            rows = []
        if rows:
            return rows
        return _powershell_adapter_rows()

    def default_gateway(self) -> Optional[str]:
        try:
            return pick_default_gateway(self._route_rows())
        except Exception as exc:
            log.warning("default_gateway failed (%s: %s)", exc.__class__.__name__, exc)
            return None

    def _route_rows(self) -> list[tuple[str, str, str, int]]:
        if sys.platform != "win32":
            return []
        try:
            out = subprocess.run(
                ["route", "print", "-4"],
                capture_output=True, text=True, timeout=10, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
            )
        except (OSError, subprocess.TimeoutExpired):
            return []
        return routes_from_route_print(out.stdout or "")

    def wifi_ssid(self) -> Optional[str]:
        text = self._wlan_interfaces_text()
        if not text:
            return None
        return parse_wifi_ssid(text)

    def _wlan_interfaces_text(self) -> Optional[str]:
        if sys.platform != "win32":
            return None
        try:
            out = subprocess.run(
                ["netsh", "wlan", "show", "interfaces"],
                capture_output=True, text=True, timeout=10, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if out.returncode != 0:
            return None
        return out.stdout or ""

    def firewall_hint(self, port: int) -> Optional[str]:
        return FIREWALL_HINT

    def local_network_hint(self) -> Optional[str]:
        return None

    def open_browser(self, url: str) -> None:
        if not url.startswith(("http://", "https://")):
            raise ValueError("open_browser only opens http(s) URLs")
        self._open_url(url)

    def _open_url(self, url: str) -> None:
        if sys.platform == "win32":
            os.startfile(url)  # type: ignore[attr-defined]
            return
        import webbrowser
        webbrowser.open(url)

    def free_disk_bytes(self, path: Path) -> int:
        current = Path(path)
        while not current.exists():
            parent = current.parent
            if parent == current:
                current = Path.cwd()
                break
            current = parent
        return int(shutil.disk_usage(current).free)

    def available_memory_bytes(self) -> Optional[int]:
        if sys.platform != "win32":
            return None
        return _win32_available_memory()

    @contextmanager
    def file_lock(self, path: Path) -> Iterator[None]:
        """Exclusive lock. msvcrt covers other processes; a thread lock covers other threads
        in this process (msvcrt locks are per process, and the platform contract waits on a second thread)."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        thread_lock = _thread_lock(path)
        thread_lock.acquire()
        fh = open(path, "a+b")
        try:
            if path.stat().st_size < 1:
                fh.write(b"\0")
                fh.flush()
            os.lseek(fh.fileno(), 0, os.SEEK_SET)
            self._lock_fd(fh.fileno())
            try:
                yield
            finally:
                os.lseek(fh.fileno(), 0, os.SEEK_SET)
                self._unlock_fd(fh.fileno())
        finally:
            fh.close()
            thread_lock.release()

    def _lock_fd(self, fileno: int) -> None:
        import msvcrt
        os.lseek(fileno, 0, os.SEEK_SET)
        msvcrt.locking(fileno, msvcrt.LK_LOCK, 1)

    def _unlock_fd(self, fileno: int) -> None:
        import msvcrt
        os.lseek(fileno, 0, os.SEEK_SET)
        msvcrt.locking(fileno, msvcrt.LK_UNLCK, 1)

    def atomic_replace(self, src: Path, dst: Path) -> None:
        """os.replace, retrying 5 times, 100 ms apart, on PermissionError."""
        last: Optional[BaseException] = None
        for attempt in range(5):
            try:
                os.replace(src, dst)
                return
            except PermissionError as exc:
                last = exc
                if attempt == 4:
                    break
                time.sleep(self.replace_delay_s)
        assert last is not None
        raise last

    def default_max_concurrent_stacks(self) -> int:
        return 2

    def gpu_backends(self) -> list[str]:
        return ["cuda", "cpu"]


_THREAD_LOCKS: dict[str, threading.Lock] = {}
_THREAD_LOCKS_GUARD = threading.Lock()


def _thread_lock(path: Path) -> threading.Lock:
    key = str(path.resolve()).lower()
    with _THREAD_LOCKS_GUARD:
        lock = _THREAD_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _THREAD_LOCKS[key] = lock
        return lock


def _win32_available_memory() -> Optional[int]:
    import ctypes
    from ctypes import wintypes

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", wintypes.DWORD),
            ("dwMemoryLoad", wintypes.DWORD),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    status = MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    fn = kernel.GlobalMemoryStatusEx
    fn.argtypes = [ctypes.POINTER(MEMORYSTATUSEX)]
    fn.restype = wintypes.BOOL
    if not fn(ctypes.byref(status)):
        return None
    return int(status.ullAvailPhys)


def _win32_adapter_rows() -> list[tuple[str, str, str]]:
    """IPv4 unicast addresses via GetAdaptersAddresses. Returns (ip, name, netmask)."""
    import ctypes
    from ctypes import wintypes

    AF_INET = 2
    GAA_FLAG_SKIP_ANYCAST = 0x0002
    GAA_FLAG_SKIP_MULTICAST = 0x0004
    GAA_FLAG_SKIP_DNS_SERVER = 0x0008
    GAA_FLAG_INCLUDE_PREFIX = 0x0010
    ERROR_BUFFER_OVERFLOW = 111
    NO_ERROR = 0

    class sockaddr(ctypes.Structure):
        _fields_ = [("sa_family", ctypes.c_ushort), ("sa_data", ctypes.c_byte * 14)]

    class sockaddr_in(ctypes.Structure):
        _fields_ = [
            ("sin_family", ctypes.c_short),
            ("sin_port", ctypes.c_ushort),
            ("sin_addr", ctypes.c_ubyte * 4),
            ("sin_zero", ctypes.c_char * 8),
        ]

    class SOCKET_ADDRESS(ctypes.Structure):
        _fields_ = [("lpSockaddr", ctypes.POINTER(sockaddr)), ("iSockaddrLength", ctypes.c_int)]

    class IP_ADAPTER_UNICAST_ADDRESS(ctypes.Structure):
        pass

    IP_ADAPTER_UNICAST_ADDRESS._fields_ = [
        ("Length", wintypes.ULONG),
        ("Flags", wintypes.DWORD),
        ("Next", ctypes.POINTER(IP_ADAPTER_UNICAST_ADDRESS)),
        ("Address", SOCKET_ADDRESS),
        ("PrefixOrigin", ctypes.c_uint),
        ("SuffixOrigin", ctypes.c_uint),
        ("DadState", ctypes.c_uint),
        ("ValidLifetime", wintypes.ULONG),
        ("PreferredLifetime", wintypes.ULONG),
        ("LeaseLifetime", wintypes.ULONG),
        ("OnLinkPrefixLength", ctypes.c_uint8),
    ]

    class IP_ADAPTER_ADDRESSES(ctypes.Structure):
        pass

    IP_ADAPTER_ADDRESSES._fields_ = [
        ("Length", wintypes.ULONG),
        ("IfIndex", wintypes.DWORD),
        ("Next", ctypes.POINTER(IP_ADAPTER_ADDRESSES)),
        ("AdapterName", ctypes.c_char_p),
        ("FirstUnicastAddress", ctypes.POINTER(IP_ADAPTER_UNICAST_ADDRESS)),
        ("FirstAnycastAddress", ctypes.c_void_p),
        ("FirstMulticastAddress", ctypes.c_void_p),
        ("FirstDnsServerAddress", ctypes.c_void_p),
        ("DnsSuffix", ctypes.c_wchar_p),
        ("Description", ctypes.c_wchar_p),
        ("FriendlyName", ctypes.c_wchar_p),
        ("PhysicalAddress", ctypes.c_ubyte * 8),
        ("PhysicalAddressLength", wintypes.ULONG),
        ("Flags", wintypes.ULONG),
        ("Mtu", wintypes.ULONG),
        ("IfType", wintypes.DWORD),
        ("OperStatus", ctypes.c_uint),
        ("Ipv6IfIndex", wintypes.DWORD),
        ("ZoneIndices", wintypes.DWORD * 16),
    ]

    iphlpapi = ctypes.WinDLL("iphlpapi", use_last_error=True)
    get_adapters = iphlpapi.GetAdaptersAddresses
    get_adapters.argtypes = [
        wintypes.ULONG, wintypes.ULONG, ctypes.c_void_p, ctypes.c_void_p,
        ctypes.POINTER(wintypes.ULONG),
    ]
    get_adapters.restype = wintypes.ULONG

    flags = (
        GAA_FLAG_SKIP_ANYCAST | GAA_FLAG_SKIP_MULTICAST
        | GAA_FLAG_SKIP_DNS_SERVER | GAA_FLAG_INCLUDE_PREFIX
    )
    size = wintypes.ULONG(15 * 1024)
    retval = ERROR_BUFFER_OVERFLOW
    buf = None
    for _ in range(4):
        buf = ctypes.create_string_buffer(size.value)
        retval = get_adapters(AF_INET, flags, None, ctypes.byref(buf), ctypes.byref(size))
        if retval != ERROR_BUFFER_OVERFLOW:
            break
    if retval != NO_ERROR:
        raise OSError(f"GetAdaptersAddresses returned {retval}")

    rows: list[tuple[str, str, str]] = []
    address = IP_ADAPTER_ADDRESSES.from_buffer(buf)
    while True:
        name = address.FriendlyName or address.Description or ""
        if isinstance(name, bytes):
            name = name.decode("utf-8", "replace")
        current = address.FirstUnicastAddress
        while current:
            item = current.contents
            sockaddr_ptr = item.Address.lpSockaddr
            if sockaddr_ptr and sockaddr_ptr.contents.sa_family == AF_INET:
                ipv4 = ctypes.cast(sockaddr_ptr, ctypes.POINTER(sockaddr_in)).contents
                ip = socket.inet_ntoa(bytes(ipv4.sin_addr))
                rows.append((ip, str(name), prefix_to_netmask(int(item.OnLinkPrefixLength))))
            current = item.Next
        if not address.Next:
            break
        address = address.Next.contents
    return rows


def _powershell_adapter_rows() -> list[tuple[str, str, str]]:
    script = (
        "Get-NetIPAddress -AddressFamily IPv4 | "
        "ForEach-Object { '{0}|{1}|{2}' -f $_.IPAddress, $_.InterfaceAlias, $_.PrefixLength }"
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True, text=True, timeout=20, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if out.returncode != 0:
        return []
    return rows_from_powershell_ips(out.stdout or "")
