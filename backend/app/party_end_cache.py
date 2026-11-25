"""Per-process cache of a party's (ended, closed_at) for GET /stacks/{id} (QA b856fcc info; P3-G 482b5e5).

Phones poll the stack every few seconds; the answer only drives the raw-retention date, so it is cached for TTL_S.
Anything that ends or reopens a party calls forget(party_id) after its commit (end_party, the idle auto-end,
set_party_state), so the next poll reads the database. The clear only reaches this process: the api runs one
uvicorn worker (deploy: `uvicorn app.main:app --port 8741`, no --workers). With more workers, set
SP_PARTY_END_TTL_S=10 (or lower TTL_S) so another worker is at most 10 s late.
No imports from the app, so party_logic and engine_routes can both use it without a cycle."""
from __future__ import annotations

import os
import threading
import time
from datetime import datetime

TTL_S = float(os.environ.get("SP_PARTY_END_TTL_S", "60"))
MAX_ENTRIES = 2048
_cache: dict = {}  # int party id -> (monotonic time, ended, closed_at)
_lock = threading.Lock()


def _key(party_id) -> int | None:
    try:
        return int(party_id)
    except (TypeError, ValueError):
        return None


def get(party_id, ttl: float | None = None) -> tuple[bool, datetime | None] | None:
    k = _key(party_id)
    ttl = TTL_S if ttl is None else ttl
    hit = _cache.get(k) if k is not None else None
    if hit is None or time.monotonic() - hit[0] >= ttl:
        return None
    return hit[1], hit[2]


def put(party_id, ended: bool, closed_at: datetime | None) -> None:
    k = _key(party_id)
    if k is None:
        return
    with _lock:
        if len(_cache) > MAX_ENTRIES:
            _cache.clear()
        _cache[k] = (time.monotonic(), ended, closed_at)


def forget(party_id) -> None:
    k = _key(party_id)
    if k is not None:
        with _lock:
            _cache.pop(k, None)
