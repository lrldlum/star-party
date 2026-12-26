"""Read-only ASIAIR check for the macOS desktop window.

The Windows equipment probe uses Windows adapters and the firewall. On a Mac the
same desktop routes answer with a TCP check of SMB port 445, so the window does
not log a 404 for every equipment poll.
"""

from __future__ import annotations

import ipaddress
import socket

from host.asiair.names import ASIAIR_SHARES


def _private_host(address: str | None) -> str | None:
    text = str(address or "").strip()
    if not text:
        return None
    host = text.split(":")[0].strip()
    if host.lower() in {"asiair.local", "asiair.lan"}:
        return host.lower()
    try:
        ip = ipaddress.IPv4Address(host)
    except ValueError:
        return None
    if ip.is_private and not ip.is_loopback and not ip.is_link_local:
        return str(ip)
    return None


def _smb_open(host: str, timeout: float = 1.5) -> bool:
    try:
        with socket.create_connection((host, 445), timeout=timeout):
            return True
    except OSError:
        return False


def request(action: str, address: str | None = None, saved=None) -> dict:
    if action == "discover":
        host = None
        if isinstance(saved, dict):
            host = _private_host(saved.get("host"))
        if host and _smb_open(host):
            return {"host": host, "shares": list(ASIAIR_SHARES)}
        for candidate in ("asiair.local", "10.0.0.1"):
            if _smb_open(candidate):
                return {"host": candidate, "shares": list(ASIAIR_SHARES)}
        return {"error": "not_found"}
    host = _private_host(address)
    if not host:
        return {"error": "wrong_network"}
    if not _smb_open(host):
        return {"error": "not_found"}
    return {"host": host, "shares": list(ASIAIR_SHARES)}
