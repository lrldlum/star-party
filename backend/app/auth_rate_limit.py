"""Per-IP and per-account rate limits for login, signup, and device pairing.

HTTP 429 when a bucket is exhausted. Tests disable the limiter by default
(STARPARTY_AUTH_RATE_LIMIT=0) so shared TestClient addresses cannot flake
unrelated suites; dedicated tests turn it back on and reset the buckets.
"""
from __future__ import annotations

import os
import threading
import time
from collections import defaultdict, deque

import ipaddress

from fastapi import HTTPException, Request

WINDOW_S = 60.0
LIMITS = {
    "login_ip": 20,
    "login_account": 8,
    "signup_ip": 8,
    "signup_account": 4,
    "pair_ip": 12,
    "pair_account": 8,
}

_lock = threading.Lock()
_hits: dict[str, deque] = defaultdict(deque)


def enabled() -> bool:
    raw = os.environ.get("STARPARTY_AUTH_RATE_LIMIT", "1").strip().lower()
    return raw not in {"0", "false", "off", "no"}


def reset() -> None:
    with _lock:
        _hits.clear()


def _peer_ip(request: Request) -> str:
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _is_loopback(host: str) -> bool:
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return host in {"localhost"}
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return bool(addr.is_loopback)


def _arrived_port(request: Request) -> int | None:
    server = request.scope.get("server") or (None, None)
    try:
        return int(server[1])
    except (TypeError, ValueError):
        return None


def _tunnel_origin_port() -> int | None:
    raw = (os.environ.get("STARPARTY_TUNNEL_ORIGIN_PORT") or "").strip()
    if raw.isdigit():
        port = int(raw)
        return port if port > 0 else None
    return None


def _trust_forwarded_headers_flag() -> bool:
    raw = (os.environ.get("STARPARTY_TRUST_FORWARDED_HEADERS") or "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def _trusted_proxy(request: Request) -> bool:
    """Forwarded client IPs are trusted only from an explicit local proxy hop.

    A loopback peer alone is not enough: a local caller can still spoof
    CF-Connecting-IP or X-Forwarded-For. Trust requires loopback AND either
    STARPARTY_TUNNEL_ORIGIN_PORT matching the accept port, or
    STARPARTY_TRUST_FORWARDED_HEADERS enabled.
    """
    if not _is_loopback(_peer_ip(request)):
        return False
    expected = _tunnel_origin_port()
    if expected is not None and _arrived_port(request) == expected:
        return True
    return _trust_forwarded_headers_flag()


def _parse_forwarded(value: str | None) -> str | None:
    text = (value or "").split(",")[0].strip()
    if not text:
        return None
    try:
        addr = ipaddress.ip_address(text)
    except ValueError:
        return None
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return str(addr)


def client_ip(request: Request) -> str:
    if _trusted_proxy(request):
        forwarded = _parse_forwarded(request.headers.get("cf-connecting-ip"))
        if forwarded:
            return forwarded
        forwarded = _parse_forwarded(request.headers.get("x-forwarded-for"))
        if forwarded:
            return forwarded
    return _peer_ip(request)


def _allow(key: str, limit: int) -> float | None:
    now = time.monotonic()
    with _lock:
        bucket = _hits[key]
        while bucket and now - bucket[0] >= WINDOW_S:
            bucket.popleft()
        if len(bucket) >= limit:
            retry = WINDOW_S - (now - bucket[0])
            return max(1.0, retry)
        bucket.append(now)
        return None


def check(request: Request, action: str, account: str | None = None) -> None:
    if not enabled():
        return
    ip = client_ip(request)
    retry = _allow(f"{action}:ip:{ip}", LIMITS[f"{action}_ip"])
    if retry is None and account:
        retry = _allow(f"{action}:acct:{account.strip().lower()}", LIMITS[f"{action}_account"])
    if retry is None:
        return
    raise HTTPException(
        status_code=429,
        detail="Too many attempts. Wait a minute and try again.",
        headers={"Retry-After": str(int(retry))},
    )
