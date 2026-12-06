"""ASIAIR discovery. Port of mobile/src/asiair/discovery.ts, ordered as DESIGN.md section 7."""

from __future__ import annotations

import re
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable

from host.asiair.errors import SmbLinkError, SmbLoginError, as_link
from host.asiair.names import ASIAIR_SHARES, in_hotspot_net, is_asiair_ssid, subnet_hosts

ASIAIR_GATEWAY = "10.0.0.1"
CANNOT_SEE = (
    "Cannot see an ASIAIR on this network. Join its Wi-Fi (ASIAIR_...) or check the address."
)
# A copied Autorun/Plan tree is not proof. Say this and do not pull.
POSSIBLE_ASIAIR = "possible ASIAIR, confirm"


@dataclass(frozen=True)
class BonjourHit:
    host: str
    port: int = 445
    name: str = ""


class Transport:
    """What discovery can do on the network. Tests substitute a fake."""

    def probe(self, host: str, port: int, timeout_s: float) -> bool:
        raise NotImplementedError

    def connect(self, host: str, port: int):
        raise NotImplementedError

    def bonjour(self, timeout_s: float) -> list[BonjourHit]:
        return []


@dataclass
class DiscoveryEnv:
    transport: Transport
    ssid: str | None = None
    gateway: str | None = None
    local_ips: list[str] = field(default_factory=list)
    manual_host: str | None = None
    manual_only: bool = False
    port: int = 445
    probe_timeout_s: float = 1.5
    sweep_timeout_s: float = 0.8
    sweep_workers: int = 32
    mdns_names: list[str] = field(default_factory=lambda: ["asiair.local", "asiair.lan"])
    share_names: list[str] = field(default_factory=lambda: list(ASIAIR_SHARES))
    bonjour_timeout_s: float = 0.0
    should_stop: Callable[[], bool] = lambda: False


@dataclass
class FoundAsiair:
    host: str
    port: int
    via: str
    shares: list[str]
    connection: object
    service_name: str = ""


@dataclass
class DiscoveryResult:
    found: FoundAsiair | None
    steps: list[dict]


def asiair_network_problem(net: dict | None, manual_host: str | None = None) -> str | None:
    """Plain sentence when the phone is clearly not on the ASIAIR network, else None.

    Port of discovery.ts. The host app has no cellular radio; the same rules still
    apply when a caller passes a network snapshot.
    """
    if not net:
        return None
    if net.get("type") == "none":
        return (
            "Your phone has no network. Join the ASIAIR's Wi-Fi (ASIAIR_…) or the Wi-Fi the ASIAIR is on, "
            "then tap Find again."
        )
    if net.get("type") == "cellular":
        return (
            "Your phone is on cellular, not Wi-Fi. Join the ASIAIR's Wi-Fi (ASIAIR_…) or the Wi-Fi the ASIAIR is on, "
            "then tap Find again."
        )
    host = _ip4(manual_host)
    me = _ip4(net.get("ipAddress"))
    if net.get("type") == "wifi" and host and me and host[0] != 127:
        mask = _ip4(net.get("subnet")) or [255, 255, 255, 0]
        if any((host[i] & mask[i]) != (me[i] & mask[i]) for i in range(4)):
            ssid = f" ({net['ssid']})" if net.get("ssid") else ""
            shown = manual_host
            return (
                f"The ASIAIR address {shown} is not on this Wi-Fi{ssid}: your phone is {net.get('ipAddress')}. "
                "Join the ASIAIR's Wi-Fi or the network it is on, or check the address."
            )
    return None


def _ip4(value: str | None) -> list[int] | None:
    match = re.match(r"^(\d+)\.(\d+)\.(\d+)\.(\d+)(?::\d+)?$", str(value or ""))
    if not match:
        return None
    return [int(match.group(i)) for i in range(1, 5)]


def split_host(text: str, default_port: int) -> tuple[str, int]:
    raw = text.strip()
    if ":" in raw and not raw.startswith("["):
        host, _, port_s = raw.rpartition(":")
        if host and port_s.isdigit():
            return host, int(port_s)
    return raw, default_port


def _step(steps: list[dict], method: str, host: str, ok: bool, detail: str) -> dict:
    item = {"method": method, "host": host, "ok": ok, "detail": detail}
    steps.append(item)
    return item


def _probe(env: DiscoveryEnv, host: str, port: int, timeout_s: float) -> bool:
    try:
        return bool(env.transport.probe(host, port, timeout_s))
    except Exception:
        return False


def asiair_named(via: str, host: str, service_name: str = "") -> bool:
    """True when mDNS/Bonjour itself says this is an ASIAIR, not merely a share name."""
    if via not in {"bonjour", "mdns"}:
        return False
    return "asiair" in f"{service_name} {host}".lower()


def share_has_asiair_layout(share) -> bool:
    """Autorun/ or Plan/ at the share root. A bare share name is not enough."""
    try:
        entries = share.scandir("")
    except (FileNotFoundError, PermissionError):
        return False
    except SmbLinkError:
        raise
    except Exception as exc:
        link = as_link(exc)
        if link is not None:
            raise link from exc
        raise
    for entry in entries:
        if getattr(entry, "is_dir", False) and str(getattr(entry, "name", "")).lower() in {"autorun", "plan"}:
            return True
    return False


def shares_that_count(
    conn,
    names: list[str],
    *,
    via: str,
    host: str,
    service_name: str = "",
    verified: bool = False,
) -> list[str]:
    """ASIAIR share names that also have the folder layout, unless mDNS already named an ASIAIR.

    Once this host has been verified, keep every exported ASIAIR share, including an empty
    USB stick that does not have Autorun/ yet.
    """
    named = asiair_named(via, host, service_name)
    try:
        present = list(conn.matching_shares(list(names)))
    except Exception:
        raise
    kept: list[str] = []
    for name in present:
        if verified or named or share_has_asiair_layout(conn.open_share(name)):
            kept.append(name)
    return kept


def _verify(env: DiscoveryEnv, steps: list[dict], host: str, port: int, via: str, service_name: str = "") -> FoundAsiair | None:
    try:
        conn = env.transport.connect(host, port)
    except SmbLoginError as exc:
        _step(steps, via, host, False, f"SMB login failed: {exc}")
        return None
    except Exception as exc:
        _step(steps, via, host, False, f"SMB login failed: {exc}")
        return None
    try:
        shares = shares_that_count(conn, list(env.share_names), via=via, host=host, service_name=service_name)
    except SmbLoginError as exc:
        _close(conn)
        _step(steps, via, host, False, f"SMB login failed: {exc}")
        return None
    except SmbLinkError:
        _close(conn)
        raise
    except Exception as exc:
        _close(conn)
        link = as_link(exc)
        if link is not None:
            raise link from exc
        raise
    if not shares:
        _close(conn)
        _step(steps, via, host, False, "SMB answers, but no ASIAIR folder layout (not an ASIAIR)")
        return None
    if not _may_auto_pick(env, via, host, service_name):
        _close(conn)
        _step(steps, via, host, False, POSSIBLE_ASIAIR)
        return None
    _step(steps, via, host, True, "ASIAIR shares: " + ", ".join(shares))
    return FoundAsiair(host=host, port=port, via=via, shares=shares, connection=conn, service_name=service_name)


def _may_auto_pick(env: DiscoveryEnv, via: str, host: str, service_name: str) -> bool:
    """Named ASIAIR and the hotspot gateway outrank a folder tree on a NAS.

    A host the user typed in config is pulled even when the name is not ASIAIR.
    Layout alone, with a hostname or NetBIOS name that is not an ASIAIR name, is not.
    """
    if via == "manual" or via == "hotspot" or host == ASIAIR_GATEWAY:
        return True
    if "asiair" in f"{service_name} {host}".lower():
        return True
    return "asiair" in _identity_blob(env, host).lower()


def _identity_blob(env: DiscoveryEnv, host: str) -> str:
    lookup = getattr(env.transport, "identity_name", None)
    if not callable(lookup):
        return ""
    try:
        return str(lookup(host) or "")
    except Exception:
        return ""


def _close(conn: object) -> None:
    closer = getattr(conn, "close", None)
    if closer is not None:
        try:
            closer()
        except Exception:
            pass


def _attempt(
    env: DiscoveryEnv,
    steps: list[dict],
    tried: set[str],
    host: str,
    via: str,
    port: int | None = None,
    service_name: str = "",
) -> FoundAsiair | None:
    use_port = env.port if port is None else port
    key = f"{host}:{use_port}"
    if not host or key in tried or env.should_stop():
        return None
    tried.add(key)
    if not _probe(env, host, use_port, env.probe_timeout_s):
        _step(steps, via, host, False, f"nothing on port {use_port}")
        return None
    return _verify(env, steps, host, use_port, via, service_name)


def _sweep(env: DiscoveryEnv, steps: list[dict], tried: set[str]) -> FoundAsiair | None:
    hosts: list[str] = []
    seen: set[str] = set()
    for ip in env.local_ips:
        for host in subnet_hosts(ip):
            if f"{host}:{env.port}" in tried or host in seen:
                continue
            seen.add(host)
            hosts.append(host)
    if not hosts:
        return None
    open_hosts: list[str] = []
    lock = threading.Lock()
    index = 0
    index_lock = threading.Lock()
    timeout = min(env.probe_timeout_s, env.sweep_timeout_s)

    def worker() -> None:
        nonlocal index
        while not env.should_stop():
            with index_lock:
                if index >= len(hosts):
                    return
                host = hosts[index]
                index += 1
            if _probe(env, host, env.port, timeout):
                with lock:
                    open_hosts.append(host)

    workers = min(env.sweep_workers, len(hosts))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(worker) for _ in range(workers)]
        for future in futures:
            future.result()
    open_hosts.sort(key=lambda host: (_auto_rank(env, host), _ip_key(host)))
    if not open_hosts:
        label = f"{env.local_ips[0]}/24" if env.local_ips else "/24"
        _step(steps, "subnet", label, False, f"no host with port {env.port} open")
        return None
    for host in open_hosts:
        if env.should_stop():
            return None
        tried.add(f"{host}:{env.port}")
        found = _verify(env, steps, host, env.port, "subnet")
        if found is not None:
            return found
    return None


def _auto_rank(env: DiscoveryEnv, host: str) -> int:
    """0 if this address is an ASIAIR by name or is the hotspot gateway."""
    if host == ASIAIR_GATEWAY or "asiair" in _identity_blob(env, host).lower():
        return 0
    return 1


def _ip_key(host: str) -> tuple:
    try:
        return tuple(int(part) for part in host.split("."))
    except ValueError:
        return (999,)


def _asiair_named(hit: BonjourHit) -> int:
    return 0 if "asiair" in (hit.name or "").lower() else 1


def discover(env: DiscoveryEnv) -> DiscoveryResult:
    """Try the typed address, the hotspot, Bonjour, asiair.local, the gateway, then a /24 sweep."""
    steps: list[dict] = []
    tried: set[str] = set()
    port = env.port

    manual = (env.manual_host or "").strip()
    if manual:
        host, manual_port = split_host(manual, port)
        found = _attempt(env, steps, tried, host, "manual", manual_port)
        if found is not None or env.manual_only:
            return DiscoveryResult(found, steps)
        if env.should_stop():
            return DiscoveryResult(None, steps)

    hotspot = is_asiair_ssid(env.ssid) or any(in_hotspot_net(ip) for ip in env.local_ips)
    if hotspot:
        found = _attempt(env, steps, tried, ASIAIR_GATEWAY, "hotspot")
        if found is not None or env.should_stop():
            return DiscoveryResult(found, steps)

    try:
        services = list(env.transport.bonjour(env.bonjour_timeout_s))
    except Exception as exc:
        _step(steps, "bonjour", "_smb._tcp", False, f"Bonjour unavailable: {exc}")
        services = []
    services.sort(key=_asiair_named)
    if not services:
        # A transport that does not implement Bonjour returns [] without an error.
        # Record the miss once so the status shows the step was tried.
        if not any(step["method"] == "bonjour" for step in steps):
            _step(steps, "bonjour", "_smb._tcp", False, "no SMB services advertised")
    for service in services:
        if env.should_stop():
            return DiscoveryResult(None, steps)
        found = _attempt(env, steps, tried, service.host, "bonjour", service.port or port, service.name)
        if found is not None:
            return DiscoveryResult(found, steps)

    for name in env.mdns_names:
        found = _attempt(env, steps, tried, name, "mdns", service_name=name)
        if found is not None or env.should_stop():
            return DiscoveryResult(found, steps)

    if env.gateway:
        found = _attempt(env, steps, tried, env.gateway, "gateway")
        if found is not None or env.should_stop():
            return DiscoveryResult(found, steps)

    if env.local_ips:
        found = _sweep(env, steps, tried)
        if found is not None:
            return DiscoveryResult(found, steps)
    return DiscoveryResult(None, steps)


class RealTransport(Transport):
    """TCP probe plus a guest smbprotocol session. Bonjour uses zeroconf when it is installed."""

    def probe(self, host: str, port: int, timeout_s: float) -> bool:
        try:
            with socket.create_connection((host, port), timeout=timeout_s):
                return True
        except OSError:
            return False

    def connect(self, host: str, port: int):
        from host.asiair.smb_io import SmbSession

        return SmbSession(host, port)

    def bonjour(self, timeout_s: float) -> list[BonjourHit]:
        # _smb._tcp answered nothing on the TUF. Do not wait on it. Names, then a /24 sweep.
        if timeout_s <= 0:
            return []
        return browse_smb(timeout_s)

    def identity_name(self, host: str) -> str:
        """Reverse DNS and NetBIOS names. Empty when neither answers."""
        parts: list[str] = []
        try:
            hostname, aliases, _addrs = socket.gethostbyaddr(host)
        except OSError:
            hostname, aliases = "", []
        if hostname:
            parts.append(hostname)
        parts.extend(str(alias) for alias in aliases if alias)
        parts.extend(netbios_names(host))
        return " ".join(parts)


def browse_smb(timeout_s: float, should_stop: Callable[[], bool] | None = None) -> list[BonjourHit]:
    try:
        from zeroconf import ServiceBrowser, ServiceListener, Zeroconf
    except ImportError as exc:
        raise RuntimeError(f"Bonjour unavailable: {exc}") from exc

    found: list[BonjourHit] = []

    class _Listener(ServiceListener):
        def add_service(self, zc, type_, name) -> None:  # noqa: ANN001
            info = zc.get_service_info(type_, name, timeout=1000)
            if info is None:
                return
            host = _ipv4_of(info)
            if host:
                found.append(BonjourHit(host=host, port=int(info.port or 445), name=name))

        def update_service(self, zc, type_, name) -> None:  # noqa: ANN001
            return None

        def remove_service(self, zc, type_, name) -> None:  # noqa: ANN001
            return None

    zc = Zeroconf()
    browser = None
    try:
        browser = ServiceBrowser(zc, "_smb._tcp.local.", _Listener())
        deadline = time.monotonic() + max(0.0, timeout_s)
        while time.monotonic() < deadline:
            if should_stop and should_stop():
                break
            time.sleep(0.2)
    finally:
        if browser is not None:
            try:
                browser.cancel()
            except Exception:
                pass
        zc.close()
    return found


def netbios_names(host: str, timeout_s: float = 0.3) -> list[str]:
    """NetBIOS node-status names. Empty on timeout or a short reply. Never raises."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    except OSError:
        return []
    try:
        sock.settimeout(timeout_s)
        sock.sendto(_nbns_query(), (host, 137))
        packet, _addr = sock.recvfrom(1024)
    except OSError:
        return []
    finally:
        sock.close()
    return _nbns_names(packet)


def _nbns_query() -> bytes:
    """NBSTAT for the wildcard name. 16 bytes: '*' then NULs."""
    wildcard = b"*" + b"\x00" * 15
    encoded = bytearray()
    for byte in wildcard:
        encoded.append((byte >> 4) + 0x41)
        encoded.append((byte & 0x0F) + 0x41)
    return b"\x12\x34\x00\x00\x00\x01\x00\x00\x00\x00\x00\x00" + bytes(encoded) + b"\x00\x00\x21\x00\x01"


def _nbns_names(packet: bytes) -> list[str]:
    """Names in an NBSTAT answer. A short or odd packet yields none."""
    if len(packet) < 12 or int.from_bytes(packet[6:8], "big") < 1:
        return []
    pos = _skip_nb_name(packet, 12)
    pos += 4  # type, class
    pos = _skip_nb_name(packet, pos)
    pos += 8  # type, class, ttl
    if pos + 2 > len(packet):
        return []
    rdlength = int.from_bytes(packet[pos : pos + 2], "big")
    rdata = packet[pos + 2 : pos + 2 + rdlength]
    if len(rdata) < 1:
        return []
    count = rdata[0]
    names: list[str] = []
    off = 1
    for _ in range(count):
        if off + 18 > len(rdata):
            break
        text = rdata[off : off + 15].decode("ascii", "replace").strip(" \x00")
        if text and text != "*":
            names.append(text)
        off += 18
    return names


def _skip_nb_name(packet: bytes, pos: int) -> int:
    while pos < len(packet):
        length = packet[pos]
        if length == 0:
            return pos + 1
        if length & 0xC0:
            return pos + 2
        pos += 1 + length
    return pos


def _ipv4_of(info: object) -> str | None:
    addresses = []
    parsed = getattr(info, "parsed_addresses", None)
    if callable(parsed):
        try:
            addresses = list(parsed())
        except Exception:
            addresses = []
    for address in addresses:
        if isinstance(address, str) and ":" not in address:
            return address
    server = getattr(info, "server", None)
    if isinstance(server, str) and server:
        return server.rstrip(".")
    return None
