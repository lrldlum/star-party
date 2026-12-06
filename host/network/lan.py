"""Choose the single LAN address the host may bind.

Private ranges only: 192.168.0.0/16, then 10.0.0.0/8, then 172.16.0.0/12.
169.254.0.0/16 is a candidate only when nothing else is, and it is not
auto-selected: the caller has to pass it. Loopback, public addresses, and
IPv6 are ignored. Virtual adapters (names containing ``vEthernet``,
``docker``, ``utun``, or ``awdl``) are ignored when a physical adapter has
a usable address.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable
from typing import Protocol

_VIRTUAL_TOKENS = ("vethernet", "docker", "utun", "awdl")

NO_LAN_ADDRESS = "No private LAN address is available."
LINK_LOCAL_ONLY = (
    "Only a link-local address is available. Pick it explicitly to use LAN mode."
)


class _HasIp(Protocol):
    ip: str
    iface: str


class _Ranked:
    __slots__ = ("ip", "rank", "virtual", "order")

    def __init__(self, ip: str, rank: int, virtual: bool, order: int) -> None:
        self.ip = ip
        self.rank = rank
        self.virtual = virtual
        self.order = order


def select_candidates(addresses: Iterable[_HasIp]) -> list[str]:
    """Return usable LAN IPs, best first, stable within a preference class."""
    parsed: list[_Ranked] = []
    for order, entry in enumerate(addresses):
        ip = _parse_v4(getattr(entry, "ip", ""))
        if ip is None:
            continue
        rank = _rank(ip)
        if rank is None:
            continue
        iface = str(getattr(entry, "iface", "") or "")
        parsed.append(_Ranked(str(ip), rank, _is_virtual(iface), order))

    physical = [item for item in parsed if not item.virtual]
    pool = physical if physical else parsed
    if any(item.rank < 3 for item in pool):
        pool = [item for item in pool if item.rank < 3]
    pool.sort(key=lambda item: (item.rank, item.order))
    seen: set[str] = set()
    chosen: list[str] = []
    for item in pool:
        if item.ip in seen:
            continue
        seen.add(item.ip)
        chosen.append(item.ip)
    return chosen


def choose_lan(candidates: list[str], address: str | None) -> str:
    """Pick ``address``, or the first candidate. Raises ``ValueError`` on a miss."""
    if not candidates:
        raise ValueError(NO_LAN_ADDRESS)
    if address is None:
        if all(_is_link_local_text(item) for item in candidates):
            raise ValueError(LINK_LOCAL_ONLY)
        return candidates[0]
    wanted = _parse_v4(address)
    if wanted is None or str(wanted) not in candidates:
        raise ValueError(f"{address} is not one of the available LAN addresses.")
    return str(wanted)


def _parse_v4(value: object) -> ipaddress.IPv4Address | None:
    if isinstance(value, ipaddress.IPv4Address):
        return value
    text = str(value).strip()
    parts = text.split(".")
    # Decimal octets, including a typed "192.168.001.020". ipaddress rejects
    # leading zeros, so normalize each octet first.
    if len(parts) == 4 and all(part.isdigit() for part in parts):
        try:
            numbers = [int(part) for part in parts]
        except ValueError:
            return None
        if all(0 <= number <= 255 for number in numbers):
            return ipaddress.IPv4Address(".".join(str(number) for number in numbers))
        return None
    try:
        parsed = ipaddress.ip_address(text)
    except ValueError:
        return None
    if isinstance(parsed, ipaddress.IPv4Address):
        return parsed
    return None


def _rank(ip: ipaddress.IPv4Address) -> int | None:
    if (
        ip.is_loopback
        or ip.is_multicast
        or ip.is_unspecified
        or ip == ipaddress.IPv4Address("255.255.255.255")
    ):
        return None
    first, second = ip.packed[0], ip.packed[1]
    if first == 192 and second == 168:
        return 0
    if first == 10:
        return 1
    if first == 172 and 16 <= second <= 31:
        return 2
    if first == 169 and second == 254:
        return 3
    return None


def _is_virtual(iface: str) -> bool:
    name = iface.lower()
    return any(token in name for token in _VIRTUAL_TOKENS)


def _is_link_local_text(text: str) -> bool:
    ip = _parse_v4(text)
    return ip is not None and ip.packed[0] == 169 and ip.packed[1] == 254
