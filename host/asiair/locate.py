"""Find an ASIAIR without a reserved DHCP address.

The order is fixed: the last IP that worked for this user, then asiair.local
resolved to an IPv4 address, then that device's MAC in the neighbor table,
then a short scan of this PC's own /24, then the hotspot gateway when the PC
is on the ASIAIR's Wi-Fi. Callers connect to the IPv4 address. They never
open a session to the name asiair.local.
"""

from __future__ import annotations

import ipaddress
import re
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

MAC = re.compile(r"(?i)(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}")
ARP_LINE = re.compile(
    r"(?P<ip>(?:\d{1,3}\.){3}\d{1,3})\s+(?P<mac>(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2})",
    re.I,
)


def ipv4(value: str | None) -> str | None:
    try:
        addr = ipaddress.IPv4Address(str(value or "").strip())
    except (ipaddress.AddressValueError, ValueError):
        return None
    # Loopback stays valid: a local relay and a typed 127.0.0.1 are real targets.
    # 0.0.0.0, multicast, and the broadcast address are not a device.
    if addr.is_unspecified or addr.is_multicast or int(addr) == 0xFFFFFFFF:
        return None
    return str(addr)


def normalize_mac(value: str | None) -> str | None:
    match = MAC.search(str(value or ""))
    if not match:
        return None
    text = match.group(0).replace(":", "-").upper()
    return text


def parse_neighbors(text: str) -> dict[str, str]:
    """MAC -> IPv4 from `arp -a` or a Get-NetNeighbor table. Incomplete rows are skipped."""
    found: dict[str, str] = {}
    for line in text.splitlines():
        match = ARP_LINE.search(line)
        if not match:
            continue
        mac = normalize_mac(match.group("mac"))
        ip = ipv4(match.group("ip"))
        if mac and ip:
            found[mac] = ip
    return found


def mac_for_ip(neighbors: dict[str, str], ip: str | None) -> str | None:
    want = ipv4(ip)
    if not want:
        return None
    for mac, host in neighbors.items():
        if host == want:
            return mac
    return None


def candidate_ips(
    *,
    saved_ip: str | None = None,
    saved_mac: str | None = None,
    neighbors: dict[str, str] | None = None,
    name_ips: list[str] | None = None,
    scan_ips: list[str] | None = None,
    on_hotspot: bool = False,
    gateway: str | None = None,
) -> list[tuple[str, str]]:
    """IPv4 addresses to try, in order, with the step that produced each one.

    A hostname is never included. asiair.local belongs in ``name_ips`` only
    after a resolver has turned it into an address.
    """
    ordered: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(ip: str | None, via: str) -> None:
        host = ipv4(ip)
        if not host or host in seen:
            return
        seen.add(host)
        ordered.append((host, via))

    add(saved_ip, "saved-ip")
    for ip in name_ips or []:
        add(ip, "mdns")
    mac = normalize_mac(saved_mac)
    if mac:
        add((neighbors or {}).get(mac), "mac")
    for ip in scan_ips or []:
        add(ip, "scan")
    if on_hotspot:
        add(gateway, "hotspot")
    return ordered


def first_reachable(candidates: list[tuple[str, str]], probe) -> tuple[str, str] | None:
    """Return the first candidate whose probe says the ASIAIR is there."""
    for ip, via in candidates:
        try:
            ok = probe(ip)
        except Exception:
            ok = False
        if ok:
            return ip, via
    return None


def live_plan(
    *,
    saved_ip: str | None = None,
    saved_mac: str | None = None,
    resolve_name=None,
    read_neighbors=None,
    scan=None,
    on_hotspot: bool = False,
    gateway: str | None = None,
):
    """Yield IPv4 addresses in discovery order. Later steps run only if the caller keeps iterating."""
    seen: set[str] = set()

    def give(ip: str | None):
        host = ipv4(ip)
        if not host or host in seen:
            return None
        seen.add(host)
        return host

    host = give(saved_ip)
    if host:
        yield host
    if resolve_name is not None:
        try:
            names = resolve_name() or []
        except Exception:
            names = []
        for ip in names:
            host = give(ip)
            if host:
                yield host
    mac = normalize_mac(saved_mac)
    if mac and read_neighbors is not None:
        try:
            table = read_neighbors() or {}
        except Exception:
            table = {}
        host = give(table.get(mac))
        if host:
            yield host
    if scan is not None:
        try:
            hits = scan() or []
        except Exception:
            hits = []
        for ip in hits:
            host = give(ip)
            if host:
                yield host
    if on_hotspot:
        host = give(gateway)
        if host:
            yield host


def confirmed_scan(hosts: list[str], tcp_open, is_asiair, *, workers: int = 32, budget_s: float = 5.0) -> list[str]:
    """Open the service port, then keep only hosts that really are an ASIAIR."""
    open_hosts = scan_subnet(hosts, tcp_open, workers=workers, budget_s=budget_s)
    confirmed = []
    for host in open_hosts:
        try:
            ok = is_asiair(host)
        except Exception:
            ok = False
        if ok and host not in confirmed:
            confirmed.append(host)
    return confirmed


def scan_subnet(hosts: list[str], probe, *, workers: int = 32, budget_s: float = 5.0) -> list[str]:
    """Probe this PC's own subnet. Stops at ``budget_s`` even if hosts remain.

    ``probe(ip)`` must be the confirmation that the host is an ASIAIR, not merely
    that some TCP port is open. Workers are capped so a /24 cannot open hundreds
    of connections at once.
    """
    pending = [ip for ip in hosts if ipv4(ip)]
    if not pending or budget_s <= 0:
        return []
    deadline = time.monotonic() + budget_s
    found: list[str] = []
    width = max(1, min(int(workers), len(pending)))

    def one(ip: str) -> str | None:
        if time.monotonic() >= deadline:
            return None
        try:
            return ip if probe(ip) else None
        except Exception:
            return None

    pool = ThreadPoolExecutor(max_workers=width)
    try:
        pending_futures = {pool.submit(one, ip): ip for ip in pending}
        while pending_futures and time.monotonic() < deadline:
            done, _rest = wait(
                set(pending_futures),
                timeout=max(0.0, deadline - time.monotonic()),
                return_when=FIRST_COMPLETED,
            )
            if not done:
                break
            for future in done:
                pending_futures.pop(future, None)
                hit = future.result()
                if hit:
                    found.append(hit)
        for future in pending_futures:
            future.cancel()
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return found
