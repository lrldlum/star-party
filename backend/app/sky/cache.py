"""Forecast cache: one entry per 0.1° cell and night count, in memory and on disk.

A fully successful fetch is kept for an hour. A fetch with a source down is kept
for 10 minutes, so a blip is not pinned for the whole hour and a dead host is
not called on every page view.
"""

from __future__ import annotations

from ..engine.atomic_io import atomic_replace

import json
import math
import os
import time
from pathlib import Path

TTL_OK_S = 3600
TTL_DEGRADED_S = 600

_memory: dict[tuple, tuple[float, dict]] = {}


def clear_memory() -> None:
    _memory.clear()


def round_tenth(value: float) -> float:
    """Round half away from zero to one decimal (0.1° cells)."""
    tenths = math.floor(abs(float(value)) * 10.0 + 0.5) / 10.0
    rounded = math.copysign(tenths, float(value))
    if rounded == 0:
        return 0.0
    return rounded


def cell_key(lat: float, lon: float, nights: int) -> tuple[float, float, int]:
    return (round_tenth(lat), round_tenth(lon), int(nights))


def _ttl(payload: dict) -> int:
    ok = payload.get("open_meteo", {}).get("status") == "ok" and payload.get("7timer", {}).get("status") == "ok"
    return TTL_OK_S if ok else TTL_DEGRADED_S


def _path(cache_dir: Path, key: tuple[float, float, int]) -> Path:
    lat, lon, nights = key
    return cache_dir / f"{lat:.1f}_{lon:.1f}_{nights}.json"


def _fresh(stored_at: float, payload: dict, now: float) -> bool:
    return now - stored_at < _ttl(payload)


def get_cached(cache_dir: Path, key: tuple, now: float | None = None) -> tuple[dict, float] | None:
    now = time.time() if now is None else now
    mem = _memory.get((str(cache_dir), key))
    if mem and _fresh(mem[0], mem[1], now):
        return mem[1], now - mem[0]
    path = _path(cache_dir, key)
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text())
        stored_at = float(raw["stored_at"])
        payload = raw["payload"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not _fresh(stored_at, payload, now):
        return None
    _memory[(str(cache_dir), key)] = (stored_at, payload)
    return payload, now - stored_at


def put_cached(cache_dir: Path, key: tuple, payload: dict, now: float | None = None) -> None:
    now = time.time() if now is None else now
    _memory[(str(cache_dir), key)] = (now, payload)
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = _path(cache_dir, key)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"stored_at": now, "payload": payload}))
    atomic_replace(tmp, path)
