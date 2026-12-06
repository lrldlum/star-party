"""Per-party post-process toggles.

Stored in the host config under ``postprocess_parties[<party id>]`` and copied
to ``<stack>/postprocess.json`` so the engine can read them without importing
the host.
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any, Mapping

# One entry per step. Later steps are added here as their modules land.
# ``enabled`` and ``strength`` are on every step. Extra keys are step-specific.
STEP_DEFAULTS: dict[str, dict] = {
    "gradient": {"enabled": False, "strength": 1.0, "order": 3, "method": "polynomial"},
    "colorcal": {"enabled": False, "strength": 1.0},
    "deconv": {"enabled": False, "strength": 0.6, "iterations": 6},
    "stretch": {"enabled": False, "strength": 1.0, "arcsinh": False, "saturation": 1.0, "local_flatten": False},
    "star_reduction": {"enabled": False, "strength": 0.5},
    "noise": {"enabled": False, "strength": 0.3},
}

_METHODS = {"polynomial", "rbf"}


def defaults() -> dict:
    return {
        "view": "raw",  # raw | processed  (which picture Live View shows)
        "every_n_frames": 5,
        "min_interval_s": 60.0,
        "network": False,  # Gaia queries stay off unless a party turns them on
        "steps": copy.deepcopy(STEP_DEFAULTS),
    }


def _bool(value: Any, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be true or false")
    return value


def _number(value: Any, name: str, lo: float, hi: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    number = float(value)
    if not lo <= number <= hi:
        raise ValueError(f"{name} must be between {lo:g} and {hi:g}")
    return number


def _strength(value: Any, name: str) -> float:
    return _number(value, f"{name} strength", 0.0, 1.0)


def _merge_step(name: str, base: dict, patch: Mapping) -> dict:
    if not isinstance(patch, Mapping):
        raise ValueError(f"{name} must be an object")
    out = dict(base)
    unknown = set(patch) - set(base)
    if unknown:
        raise ValueError(f"unknown {name} setting {sorted(unknown)[0]}")
    if "enabled" in patch:
        out["enabled"] = _bool(patch["enabled"], f"{name} enabled")
    if "strength" in patch:
        out["strength"] = _strength(patch["strength"], name)
    if "order" in patch:
        order = patch["order"]
        if isinstance(order, bool) or not isinstance(order, int) or not 1 <= order <= 3:
            raise ValueError("gradient order must be 1, 2 or 3")
        out["order"] = order
    if "method" in patch:
        method = patch["method"]
        if method not in _METHODS:
            raise ValueError("gradient method must be polynomial or rbf")
        out["method"] = method
    if "arcsinh" in patch:
        out["arcsinh"] = _bool(patch["arcsinh"], "stretch arcsinh")
    if "local_flatten" in patch:
        out["local_flatten"] = _bool(patch["local_flatten"], "stretch local_flatten")
    if "saturation" in patch:
        out["saturation"] = _number(patch["saturation"], "stretch saturation", 0.0, 3.0)
    if "iterations" in patch:
        iters = patch["iterations"]
        if isinstance(iters, bool) or not isinstance(iters, int) or not 1 <= iters <= 12:
            raise ValueError("deconv iterations must be from 1 to 12")
        out["iterations"] = iters
    return out


def normalize(raw: Mapping | None) -> dict:
    """Validate a full settings object. Unknown steps are rejected."""
    base = defaults()
    if raw is None:
        return base
    if not isinstance(raw, Mapping):
        raise ValueError("postprocess settings must be an object")
    out = copy.deepcopy(base)
    if "view" in raw:
        view = raw["view"]
        if view not in {"raw", "processed"}:
            raise ValueError("view must be raw or processed")
        out["view"] = view
    if "every_n_frames" in raw:
        n = raw["every_n_frames"]
        if isinstance(n, bool) or not isinstance(n, int) or n < 1 or n > 1000:
            raise ValueError("every_n_frames must be an integer from 1 to 1000")
        out["every_n_frames"] = n
    if "min_interval_s" in raw:
        out["min_interval_s"] = _number(raw["min_interval_s"], "min_interval_s", 0.0, 3600.0)
    if "network" in raw:
        out["network"] = _bool(raw["network"], "network")
    if "steps" in raw:
        steps = raw["steps"]
        if not isinstance(steps, Mapping):
            raise ValueError("steps must be an object")
        for name, patch in steps.items():
            if name not in out["steps"]:
                raise ValueError(f"unknown step {name}")
            out["steps"][name] = _merge_step(name, out["steps"][name], patch)
    return out


def apply_patch(current: Mapping | None, patch: Mapping | None) -> dict:
    """Merge a partial PUT body onto the current settings and validate."""
    base = normalize(current)
    if patch is None:
        return base
    if not isinstance(patch, Mapping):
        raise ValueError("postprocess settings must be an object")
    merged = copy.deepcopy(base)
    for key in ("view", "every_n_frames", "min_interval_s", "network"):
        if key in patch:
            merged[key] = patch[key]
    if "steps" in patch:
        steps = patch["steps"]
        if not isinstance(steps, Mapping):
            raise ValueError("steps must be an object")
        merged_steps = dict(merged["steps"])
        for name, vals in steps.items():
            if name not in merged_steps:
                raise ValueError(f"unknown step {name}")
            if not isinstance(vals, Mapping):
                raise ValueError(f"{name} must be an object")
            merged_steps[name] = {**merged_steps[name], **dict(vals)}
        merged["steps"] = merged_steps
    return normalize(merged)


def signature(settings: Mapping) -> str:
    import hashlib
    payload = json.dumps(normalize(settings), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def party_settings(config: Mapping | None, party_id: object) -> dict:
    bag = {}
    if isinstance(config, Mapping):
        raw = config.get("postprocess_parties")
        if isinstance(raw, Mapping):
            bag = raw
    saved = bag.get(str(party_id)) if party_id is not None else None
    try:
        return normalize(saved if isinstance(saved, Mapping) else None)
    except ValueError:
        return defaults()


def store_party_settings(config: dict, party_id: object, settings: Mapping) -> dict:
    clean = normalize(settings)
    bag = dict(config.get("postprocess_parties") or {})
    bag[str(party_id)] = clean
    config["postprocess_parties"] = bag
    return clean


def read_stack_settings(root: Path) -> dict:
    path = Path(root) / "postprocess.json"
    if not path.is_file():
        return defaults()
    try:
        return normalize(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError, ValueError):
        return defaults()


def write_stack_settings(root: Path, settings: Mapping) -> Path:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    path = root / "postprocess.json"
    payload = json.dumps(normalize(settings), indent=2) + "\n"
    tmp = root / "postprocess.json.tmp"
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, path)
    return path
