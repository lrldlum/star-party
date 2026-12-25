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


def client_ip(request: Request) -> str:
    forwarded = (request.headers.get("cf-connecting-ip") or "").strip()
    if forwarded:
        return forwarded
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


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
