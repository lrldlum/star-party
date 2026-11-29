"""Shared fixtures for the ASIAIR tests. Everything lives under pytest tmp_path."""

from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path

from host.asiair.errors import SmbLinkError
from host.asiair.fits import FITS_BLOCK
from host.contracts.types import SinkStatus

NOW = 1_000_000.0


class FakeClock:
    def __init__(self, start: float = NOW) -> None:
        self.t = start
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float, stop) -> bool:
        self.sleeps.append(float(seconds))
        self.t += float(seconds)
        time.sleep(0)
        return stop.is_set()


class SettleClock:
    """The settle helper's clock: sleep(seconds) -> bool, no thread event."""

    def __init__(self) -> None:
        self.t = 0.0
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> bool:
        self.sleeps.append(float(seconds))
        self.t += float(seconds)
        return False


class FakePlatform:
    def __init__(self, ssid=None, gateway=None, lans=None) -> None:
        self._ssid = ssid
        self._gateway = gateway
        self._lans = list(lans or [])

    def wifi_ssid(self):
        return self._ssid

    def default_gateway(self):
        return self._gateway

    def lan_addresses(self):
        return list(self._lans)

    def atomic_replace(self, src, dst) -> None:
        os.replace(src, dst)


class Lan:
    def __init__(self, ip: str) -> None:
        self.ip = ip
        self.iface = "eth0"
        self.netmask = "255.255.255.0"
        self.is_private = True


class MemorySink:
    def __init__(self) -> None:
        self.frames = []
        self.fail = None
        self.started = False

    def accept(self, frame) -> None:
        if self.fail is not None:
            self.fail(frame)
        self.frames.append(frame)

    def status(self) -> SinkStatus:
        return SinkStatus(uploaded=len({frame.sha256 for frame in self.frames}))

    def start(self) -> None:
        self.started = True

    def stop(self) -> None:
        self.started = False


class _MarkerShare:
    """Share that only has a name. layout=True means Autorun/ is at the root."""

    def __init__(self, layout: bool) -> None:
        self._layout = layout

    def scandir(self, path: str):
        from host.asiair.share import DirEnt

        if path.strip("/") == "" and self._layout:
            return [DirEnt(name="Autorun", is_dir=True, size=0, mtime_ns=0)]
        return []

    def stat(self, path: str):
        from host.asiair.share import ShareStat

        return ShareStat(size=0, mtime_ns=0, is_dir=True)

    def open_rb(self, path: str):
        raise FileNotFoundError(path)


class HostBox:
    def __init__(self, shares: dict, layout: bool = True) -> None:
        self.shares = shares
        self.layout = layout
        self.login_error = None

    def matching_shares(self, names):
        if self.login_error:
            _login(self.login_error)
        return [name for name in names if name in self.shares]

    def open_share(self, name):
        share = self.shares[name]
        if hasattr(share, "scandir"):
            return share
        return _MarkerShare(self.layout)

    def close(self) -> None:
        return None


def _login(message: str):
    from host.asiair.errors import SmbLoginError

    raise SmbLoginError(message)


class FakeTransport:
    def __init__(self, hosts: dict | None = None) -> None:
        self.hosts = dict(hosts or {})
        self.names: dict[str, str] = {}
        self.probes: list[str] = []
        self.bonjour_services = []
        self.bonjour_error = None
        self.max_inflight = 0
        self._inflight = 0
        self.probe_delay = 0.0
        self._lock = __import__("threading").Lock()

    def probe(self, host: str, port: int, timeout: float) -> bool:
        if self.probe_delay:
            with self._lock:
                self._inflight += 1
                self.max_inflight = max(self.max_inflight, self._inflight)
            try:
                time.sleep(self.probe_delay)
                with self._lock:
                    self.probes.append(host)
                return host in self.hosts
            finally:
                with self._lock:
                    self._inflight -= 1
        self.probes.append(host)
        return host in self.hosts

    def connect(self, host: str, port: int):
        if host not in self.hosts:
            raise SmbLinkError(f"cannot connect to {host}")
        box = self.hosts[host]
        if getattr(box, "down", False):
            raise SmbLinkError("connection lost")
        return box

    def bonjour(self, timeout: float):
        if self.bonjour_error:
            raise RuntimeError(self.bonjour_error)
        return list(self.bonjour_services)

    def identity_name(self, host: str) -> str:
        return str(self.names.get(host, ""))


def card(key: str, value) -> str:
    if isinstance(value, bool):
        body = f"{key:<8}= {'T' if value else 'F':>20}"
    elif isinstance(value, int):
        body = f"{key:<8}= {value:>20d}"
    elif isinstance(value, float):
        body = f"{key:<8}= {value:>20}"
    else:
        body = f"{key:<8}= '{value}'"
    return body[:80].ljust(80)


def fits_header(image_type: str, naxis1: int, naxis2: int, bitpix: int = 16) -> bytes:
    naxis = 0 if naxis1 == 0 and naxis2 == 0 else 2
    cards = [
        card("SIMPLE", True),
        card("BITPIX", bitpix),
        card("NAXIS", naxis),
    ]
    if naxis:
        cards.append(card("NAXIS1", naxis1))
        cards.append(card("NAXIS2", naxis2))
    cards.append(card("IMAGETYP", image_type))
    raw = "".join(cards) + "END".ljust(80)
    if len(raw) > FITS_BLOCK:
        raise RuntimeError("header does not fit in one block")
    return raw.ljust(FITS_BLOCK).encode("ascii")


def fits_size(naxis1: int, naxis2: int, bitpix: int = 16) -> int:
    if naxis1 == 0 and naxis2 == 0:
        return FITS_BLOCK
    data = naxis1 * naxis2 * (abs(bitpix) // 8)
    pad = (FITS_BLOCK - (data % FITS_BLOCK)) % FITS_BLOCK
    return FITS_BLOCK + data + pad


def write_fits(path: Path, image_type: str = "Light", naxis1: int = 0, naxis2: int = 0, pattern: int = 1, mtime: float | None = None) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    header = fits_header(image_type, naxis1, naxis2)
    total = fits_size(naxis1, naxis2)
    payload = total - len(header)
    with path.open("wb") as handle:
        handle.write(header)
        remaining = payload
        blob = bytes([pattern & 0xFF]) * min(1 << 20, max(remaining, 1))
        while remaining:
            take = min(len(blob), remaining)
            handle.write(blob[:take])
            remaining -= take
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return total


def tree_signature(root: Path) -> str:
    digest = hashlib.sha256()
    paths = [root] + sorted(root.rglob("*"))
    for path in paths:
        rel = path.relative_to(root).as_posix()
        st = path.lstat()
        digest.update(rel.encode())
        digest.update(str(st.st_size).encode())
        digest.update(str(st.st_mtime_ns).encode())
        if path.is_file():
            digest.update(path.read_bytes())
    return digest.hexdigest()


def wait_until(predicate, timeout: float = 5.0, detail: str = "timed out") -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError(detail)


FAST = {
    "scan_interval_s": 0,
    "settle_polls": 3,
    "settle_interval_s": 0,
    "settle_max_wait_s": 120,
    "backfill_minutes": 10,
    "backoff_s": [1, 2, 4, 8, 16, 30, 60],
}
