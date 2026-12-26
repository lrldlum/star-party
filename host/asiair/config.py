"""Read the asiair block of config.json. Invalid values fall back to the defaults."""

from __future__ import annotations

import logging
import os

log = logging.getLogger("host.asiair")

DEFAULTS = {
    "enabled": True,
    "manual_host": None,
    "scan_interval_s": 12.0,
    "settle_polls": 3,
    "settle_interval_s": 2.0,
    "settle_max_wait_s": 120.0,
    "backfill_minutes": 10.0,
    "folder_fallback": None,
    "backoff_s": [1, 2, 4, 8, 16, 30, 60],
    "manual_only": False,
    "smb_port": 445,
}


def load_config(raw: dict | None) -> dict:
    src = raw if isinstance(raw, dict) else {}
    out = {
        "enabled": DEFAULTS["enabled"],
        "manual_host": None,
        "scan_interval_s": DEFAULTS["scan_interval_s"],
        "settle_polls": DEFAULTS["settle_polls"],
        "settle_interval_s": DEFAULTS["settle_interval_s"],
        "settle_max_wait_s": DEFAULTS["settle_max_wait_s"],
        "backfill_minutes": DEFAULTS["backfill_minutes"],
        "folder_fallback": None,
        "backoff_s": list(DEFAULTS["backoff_s"]),
        "manual_only": False,
        "smb_port": 445,
    }
    if "enabled" in src:
        out["enabled"] = bool(src["enabled"])
    if "manual_only" in src:
        out["manual_only"] = bool(src["manual_only"])
    out["manual_host"] = _optional_str(src, "manual_host")
    out["folder_fallback"] = _optional_str(src, "folder_fallback")
    _nonneg(src, out, "scan_interval_s", float)
    _nonneg(src, out, "settle_interval_s", float)
    _nonneg(src, out, "settle_max_wait_s", float)
    _nonneg(src, out, "backfill_minutes", float)
    if "settle_polls" in src and src["settle_polls"] is not None:
        try:
            polls = int(src["settle_polls"])
            if polls < 1:
                raise ValueError
            out["settle_polls"] = polls
        except (TypeError, ValueError):
            log.warning("invalid asiair.settle_polls; using default")
    out["smb_port"] = resolve_smb_port(src)
    # Optional multi-gear hints. Absent keys keep the ASIAIR defaults in discovery.
    for key in ("ecosystem", "device_name"):
        value = _optional_str(src, key)
        if value:
            out[key] = value
    for key in ("share_names", "mdns_names", "light_roots", "ssid_prefixes"):
        values = src.get(key)
        if isinstance(values, (list, tuple)) and values:
            cleaned = [str(item) for item in values if str(item).strip() or key == "light_roots"]
            if cleaned:
                out[key] = cleaned
    if "backoff_s" in src and src["backoff_s"] is not None:
        try:
            values = [float(item) for item in src["backoff_s"]]
            if not values or any(item < 0 for item in values):
                raise ValueError
            out["backoff_s"] = values
        except (TypeError, ValueError):
            log.warning("invalid asiair.backoff_s; using default")
    return out


def resolve_smb_port(config: dict | None = None) -> int:
    """SMB port. Env STARPARTY_ASIAIR_SMB_PORT, then config smb_port, then 445."""
    src = config or {}
    candidates = [os.environ.get("STARPARTY_ASIAIR_SMB_PORT"), src.get("smb_port"), 445]
    for raw in candidates:
        if raw in (None, ""):
            continue
        try:
            port = int(raw)
        except (TypeError, ValueError):
            log.warning("invalid ASIAIR SMB port %r; trying the next", raw)
            continue
        if 1 <= port <= 65535:
            return port
        log.warning("invalid ASIAIR SMB port %r; trying the next", raw)
    return 445


def _optional_str(src: dict, key: str) -> str | None:
    if key not in src or src[key] in (None, ""):
        return None
    return str(src[key])


def _nonneg(src: dict, out: dict, key: str, kind) -> None:
    if key not in src or src[key] is None:
        return
    try:
        value = kind(src[key])
        if value < 0:
            raise ValueError
        out[key] = value
    except (TypeError, ValueError):
        log.warning("invalid asiair.%s; using default", key)
