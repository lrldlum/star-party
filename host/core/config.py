"""config.json load, validate and atomic save. DESIGN.md section 3.5.

Unknown keys are kept. Invalid values fall back to the default and a log line.
``port_fallback`` (default false) is the only addition to the published schema:
when true, a busy port may try the next 10 ports (DESIGN.md 3.3).
"""

from __future__ import annotations

import copy
import json
import logging
import os
from pathlib import Path
from typing import Any, Mapping

log = logging.getLogger("starparty.host.config")

SCHEMA_VERSION = 1


def default_config() -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "port": 8741,
        "port_fallback": False,
        "data_dir": None,
        "disk_cap_gb": 100,
        "min_free_gb": 5,
        "lan_mode": False,
        "lan_address": None,
        "tunnel": {"enabled": False, "metrics_port": None, "origin_port": None},
        "stack_backend": "auto",
        "max_concurrent_stacks": None,
        "party": {"name": None, "target": None},
        "asiair": {
            "enabled": True,
            "manual_host": None,
            "scan_interval_s": 12,
            "settle_polls": 3,
            "settle_interval_s": 2.0,
            "settle_max_wait_s": 120,
            "backfill_minutes": 10,
            "folder_fallback": None,
            "smb_port": None,
            "backoff_s": [1, 2, 4, 8, 16, 30, 60],
        },
        "limits": {
            "max_upload_mb": 400,
            "allowed_ext": [".fit", ".fits", ".fts", ".xisf", ".tif", ".tiff"],
            "invite_default_ttl_min": 240,
            "invite_max_ttl_min": 10080,
            "invite_default_max_uses": 10,
            "guest_session_days": 7,
            "member_uploads_per_min": 60,
        },
        "uploader": {"target": None, "source": "asiair", "folder": None, "status_port": None},
    }


def _warn(key: str) -> None:
    log.warning("config %s is invalid; using the default", key)


def _as_bool(value: Any, key: str, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    _warn(key)
    return default


def _as_int(value: Any, key: str, default: int | None, *, minimum: int | None = None, maximum: int | None = None) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _warn(key)
        return default
    if isinstance(value, float) and not float(value).is_integer():
        _warn(key)
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        _warn(key)
        return default
    if minimum is not None and number < minimum:
        _warn(key)
        return default
    if maximum is not None and number > maximum:
        _warn(key)
        return default
    return number


def _merge_dict(base: dict, raw: Mapping, prefix: str) -> dict:
    out = copy.deepcopy(base)
    for key, value in raw.items():
        full = f"{prefix}.{key}"
        if key not in base:
            out[key] = value
            continue
        if isinstance(base[key], bool):
            out[key] = _as_bool(value, full, base[key])
        elif isinstance(base[key], list):
            if isinstance(value, list):
                out[key] = list(value)
            else:
                _warn(full)
        elif isinstance(base[key], (int, float)) and not isinstance(base[key], bool):
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                out[key] = value
            else:
                _warn(full)
        else:
            out[key] = value
    return out


def normalize(raw: Mapping | None) -> dict:
    base = default_config()
    if not isinstance(raw, Mapping):
        _warn("config")
        return base
    out = copy.deepcopy(base)
    for key, value in raw.items():
        if key not in base:
            out[key] = value
            continue
        if key == "port":
            parsed = _as_int(value, "port", 8741, minimum=0, maximum=65535)
            out["port"] = 8741 if parsed is None else parsed
        elif key == "port_fallback":
            out["port_fallback"] = _as_bool(value, "port_fallback", False)
        elif key == "disk_cap_gb":
            parsed = _as_int(value, "disk_cap_gb", 100, minimum=0)
            out["disk_cap_gb"] = 100 if parsed is None else parsed
        elif key == "min_free_gb":
            parsed = _as_int(value, "min_free_gb", 5, minimum=0)
            out["min_free_gb"] = 5 if parsed is None else parsed
        elif key == "lan_mode":
            out["lan_mode"] = _as_bool(value, "lan_mode", False)
        elif key == "lan_address":
            out["lan_address"] = value if value is None or isinstance(value, str) else None
        elif key == "stack_backend":
            if value in {"auto", "cpu", "cuda", "mps", "metal"}:
                out["stack_backend"] = value
            else:
                _warn("stack_backend")
        elif key == "max_concurrent_stacks":
            if value is None:
                out["max_concurrent_stacks"] = None
            else:
                out["max_concurrent_stacks"] = _as_int(value, "max_concurrent_stacks", None, minimum=1)
        elif key == "schema_version":
            parsed = _as_int(value, "schema_version", SCHEMA_VERSION, minimum=1)
            out["schema_version"] = SCHEMA_VERSION if parsed is None else parsed
        elif key == "data_dir":
            out["data_dir"] = value if value is None or isinstance(value, str) else None
        elif key in {"tunnel", "party", "asiair", "limits", "uploader"} and isinstance(value, dict):
            out[key] = _merge_dict(base[key], value, key)
        elif key in {"tunnel", "party", "asiair", "limits", "uploader"}:
            _warn(key)
        else:
            out[key] = value
    return out


def save_config(path: Path, cfg: Mapping) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(cfg, indent=2) + "\n"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, path)


def load_config(path: Path) -> dict:
    path = Path(path)
    if not path.exists():
        cfg = default_config()
        save_config(path, cfg)
        return cfg
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        _warn("config.json")
        return default_config()
    return normalize(raw)


def host_page_changes(patch: Mapping) -> dict:
    """Keep only the keys the host page is allowed to change (DESIGN.md 3.5)."""
    kept: dict = {}
    if "lan_mode" in patch:
        kept["lan_mode"] = patch["lan_mode"]
    if "lan_address" in patch:
        kept["lan_address"] = patch["lan_address"]
    tunnel = patch.get("tunnel")
    if isinstance(tunnel, Mapping) and "enabled" in tunnel:
        kept["tunnel"] = {"enabled": tunnel["enabled"]}
    if "party" in patch and isinstance(patch["party"], Mapping):
        party = {}
        if "name" in patch["party"]:
            party["name"] = patch["party"]["name"]
        if "target" in patch["party"]:
            party["target"] = patch["party"]["target"]
        kept["party"] = party
    asiair = patch.get("asiair")
    if isinstance(asiair, Mapping):
        block = {}
        if "manual_host" in asiair:
            block["manual_host"] = asiair["manual_host"]
        if "enabled" in asiair:
            block["enabled"] = asiair["enabled"]
        if block:
            kept["asiair"] = block
    return kept
