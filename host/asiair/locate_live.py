"""Wire the puller to the local resolver, neighbor table, and a short subnet scan.

Nothing here runs until a reconnect asks for the next address. Tests pass their
own command and probe so this module never reads a real LAN.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys

from host.asiair.discovery import ASIAIR_GATEWAY
from host.asiair.locate import confirmed_scan, live_plan, normalize_mac, parse_neighbors
from host.asiair.names import subnet_hosts

SMB = 445
NAME_TRIES = ("asiair.local", "asiair.lan")


def arp_text(run=None) -> str:
    runner = run or _arp_command
    try:
        return runner() or ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _arp_command() -> str:
    # arp -a is the fast path. Get-NetNeighbor is the same table and is much slower to start.
    completed = subprocess.run(
        ["arp", "-a"],
        capture_output=True,
        text=True,
        timeout=2,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
    )
    return completed.stdout or ""


def resolved_names(names=NAME_TRIES) -> list[str]:
    found: list[str] = []
    for name in names:
        try:
            rows = socket.getaddrinfo(name, SMB, socket.AF_INET, socket.SOCK_STREAM)
        except OSError:
            continue
        for row in rows:
            ip = row[4][0]
            if ip not in found:
                found.append(ip)
    return found


def _tcp_open(ip: str) -> bool:
    try:
        sock = socket.create_connection((ip, SMB), timeout=0.25)
    except OSError:
        return False
    try:
        sock.close()
    except OSError:
        pass
    return True


def _is_asiair(ip: str) -> bool:
    from host.asiair.windows_equipment import Candidate, verify

    return verify(Candidate(ip, "ASIAIR")) is not None


def scan_local(local_ips: list[str]) -> list[str]:
    hosts: list[str] = []
    seen: set[str] = set()
    for ip in local_ips:
        for host in subnet_hosts(ip):
            if host not in seen:
                seen.add(host)
                hosts.append(host)
    if not hosts:
        return []
    return confirmed_scan(hosts, _tcp_open, _is_asiair, workers=32, budget_s=5.0)


def _neighbors(mac, run_arp):
    table = parse_neighbors(arp_text(run_arp))
    if normalize_mac(mac) not in table and run_arp is None and os.name == "nt":
        table.update(parse_neighbors(arp_text(_net_neighbors)))
    return table


def _net_neighbors():
    from host.asiair.windows_equipment import powershell

    return powershell(
        "Get-NetNeighbor -AddressFamily IPv4 | Select-Object IPAddress,LinkLayerAddress "
        "| Format-Table -HideTableHeaders | Out-String", timeout=3,
    )


def discovery_plan(device, ssid, gateway, local_ips, *, run_arp=None, resolve=None, scan=None):
    on_hotspot = "asiair" in str(ssid or "").lower() or gateway == ASIAIR_GATEWAY
    return live_plan(
        saved_ip=device.get("host"),
        saved_mac=device.get("mac"),
        resolve_name=resolve or resolved_names,
        read_neighbors=lambda: _neighbors(device.get("mac"), run_arp),
        scan=scan or (lambda: scan_local(local_ips())),
        on_hotspot=on_hotspot,
        gateway=ASIAIR_GATEWAY if on_hotspot else gateway,
    )


def attach_locator(source, *, run_arp=None, resolve=None, scan=None) -> None:
    """Remember how to find the ASIAIR again. The first yield is the last IP that worked."""

    def plan():
        from host.asiair.windows_equipment import last_device

        device = last_device(source._root) or {}
        ssid = source._call(source._platform, "wifi_ssid")
        gateway = source._call(source._platform, "default_gateway")
        device.setdefault("host", getattr(source, "_address", None))
        return discovery_plan(device, ssid, gateway, source._lan_ips,
                              run_arp=run_arp, resolve=resolve, scan=scan)

    source._locate = plan
    source._neighbor_text = lambda: arp_text(run_arp)
