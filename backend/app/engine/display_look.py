"""Host-only display settings for the live stack preview.

These sliders change how the live picture is painted. They are stored on the
stack session as ``display_look.json`` and never written into the linear stack,
the master downloads, ``postprocess.json``, or ``render_final.py``.

The Dec 6 acceptance look is the reset point: gradient polynomial order 2 at
strength 1, photometric colour at strength 1 with the star-average fallback,
Richardson-Lucy deconvolution at 6 iterations and strength 0.6 with a 15 px
PSF, STF stretch saturation 1.15, star reduction 0.45, noise reduction 0.25.
Black point 0 and midtone 0.5 add no extra levels on top of that stretch.
"""

from __future__ import annotations
from .atomic_io import atomic_replace

import copy
import json
import logging
import os
import threading
from pathlib import Path
from typing import Any, Mapping

log = logging.getLogger("starparty.engine.display_look")

# Fixed by the Dec 6 chain. Not sliders.
PSF_PX = 15
GRADIENT_ORDER = 2
# The live look is a display copy. Its long side is at least this many pixels,
# unless the stack itself is smaller. Masters are never resampled.
DISPLAY_LONG_EDGE = 1600

DEC6_DEFAULTS: dict[str, Any] = {
    "stretch": {
        "strength": 1.0,
        "black_point": 0.0,
        "midtone": 0.5,
        "saturation": 1.15,
    },
    "gradient": {"strength": 1.0, "order": GRADIENT_ORDER, "method": "polynomial"},
    "colorcal": {"strength": 1.0, "fallback": "star-average"},
    "deconv": {"strength": 0.6, "iterations": 6, "psf_px": PSF_PX},
    "star_reduction": {"strength": 0.45},
    "noise": {"strength": 0.25},
}

_STRETCH_RANGES = {
    "strength": (0.0, 1.0),
    "black_point": (0.0, 0.2),
    "midtone": (0.05, 0.95),
    "saturation": (0.0, 3.0),
}

_timers: dict[str, threading.Timer] = {}
_timers_lock = threading.Lock()


def defaults() -> dict:
    base = copy.deepcopy(DEC6_DEFAULTS)
    base["applied_version"] = 0
    base["set_by"] = None
    base["preset"] = "auto"
    return base


def _number(value: Any, name: str, lo: float, hi: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    number = float(value)
    if not lo <= number <= hi:
        raise ValueError(f"{name} must be between {lo:g} and {hi:g}")
    return number


def _merge_group(name: str, base: dict, patch: Mapping) -> dict:
    if not isinstance(patch, Mapping):
        raise ValueError(f"{name} must be an object")
    out = dict(base)
    for key, value in patch.items():
        if key not in base:
            raise ValueError(f"unknown {name} setting {key}")
        if key == "iterations":
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 12:
                raise ValueError("deconv iterations must be from 1 to 12")
            out[key] = value
        elif key in ("order", "psf_px"):
            # Fixed by the Dec 6 chain. A reset restores them; a slider cannot move them.
            if int(value) != int(base[key]):
                raise ValueError(f"{name} {key} stays at the Dec 6 value {base[key]}")
            out[key] = int(base[key])
        elif key in ("method", "fallback"):
            if value != base[key]:
                raise ValueError(f"{name} {key} stays {base[key]}")
            out[key] = base[key]
        elif name == "stretch" and key in _STRETCH_RANGES:
            lo, hi = _STRETCH_RANGES[key]
            out[key] = _number(value, f"stretch {key}", lo, hi)
        elif key == "strength":
            out[key] = _number(value, f"{name} strength", 0.0, 1.0)
        else:
            raise ValueError(f"unknown {name} setting {key}")
    return out


def normalize(raw: Mapping | None) -> dict:
    base = defaults()
    if raw is None:
        return base
    if not isinstance(raw, Mapping):
        raise ValueError("display look must be an object")
    out = copy.deepcopy(base)
    for name in ("stretch", "gradient", "colorcal", "deconv", "star_reduction", "noise"):
        if name in raw:
            out[name] = _merge_group(name, out[name], raw[name])
    if "preset" in raw:
        preset = raw["preset"]
        if not isinstance(preset, str) or len(preset) > 32:
            raise ValueError("preset must be a short name")
        out["preset"] = preset
    if "applied_version" in raw and raw["applied_version"] is not None:
        version = raw["applied_version"]
        if isinstance(version, bool) or not isinstance(version, int) or version < 0:
            raise ValueError("applied_version must be a positive integer")
        out["applied_version"] = version
    if "set_by" in raw:
        set_by = raw["set_by"]
        if set_by is not None and not isinstance(set_by, str):
            set_by = str(set_by)
        out["set_by"] = set_by
    return out


def apply_patch(current: Mapping | None, patch: Mapping | None) -> dict:
    base = normalize(current)
    if patch is None:
        return base
    if not isinstance(patch, Mapping):
        raise ValueError("display look must be an object")
    merged = copy.deepcopy(base)
    for name in ("stretch", "gradient", "colorcal", "deconv", "star_reduction", "noise"):
        if name in patch:
            group = patch[name]
            if not isinstance(group, Mapping):
                raise ValueError(f"{name} must be an object")
            merged[name] = {**merged[name], **dict(group)}
    if "preset" in patch:
        merged["preset"] = patch["preset"]
    return normalize(merged)


def chip_text(look: Mapping | None = None) -> str:
    """The read-only chip participants see. The settings in use travel with it."""
    look = normalize(look)
    stretch = look["stretch"]
    return (
        "Stretch set by host"
        f" · sat {stretch['saturation']:.2f}×"
        f" · black {stretch['black_point'] * 100:.2f}%"
        f" · mid {stretch['midtone']:.2f}"
        f" · gradient {look['gradient']['strength']:.2f}"
        f" · colour {look['colorcal']['strength']:.2f}"
        f" · deconv {look['deconv']['strength']:.2f}/{int(look['deconv']['iterations'])}"
        f" · stars {look['star_reduction']['strength']:.2f}"
        f" · noise {look['noise']['strength']:.2f}"
    )


def chain_settings(look: Mapping | None) -> dict:
    """Post-process settings for a preview copy. Not written to the stack."""
    from .postprocess.settings import defaults as chain_defaults

    look = normalize(look)
    cfg = chain_defaults()
    cfg["view"] = "processed"
    steps = cfg["steps"]
    steps["gradient"].update(
        enabled=look["gradient"]["strength"] > 0,
        strength=look["gradient"]["strength"],
        order=GRADIENT_ORDER,
        method="polynomial",
    )
    steps["colorcal"].update(enabled=look["colorcal"]["strength"] > 0, strength=look["colorcal"]["strength"])
    steps["deconv"].update(
        enabled=look["deconv"]["strength"] > 0 and int(look["deconv"]["iterations"]) >= 1,
        strength=look["deconv"]["strength"],
        iterations=int(look["deconv"]["iterations"]),
    )
    steps["stretch"].update(
        enabled=True,
        strength=look["stretch"]["strength"],
        saturation=look["stretch"]["saturation"],
        arcsinh=False,
    )
    steps["star_reduction"].update(
        enabled=look["star_reduction"]["strength"] > 0,
        strength=look["star_reduction"]["strength"],
    )
    steps["noise"].update(enabled=look["noise"]["strength"] > 0, strength=look["noise"]["strength"])
    return cfg


def apply_levels(image, black_point: float, midtone: float):
    """Extra display levels. Black 0 and midtone 0.5 leave the stretch unchanged."""
    import numpy as np

    from .stretch import mtf

    out = np.clip(np.asarray(image, dtype=np.float32), 0, 1)
    black = float(black_point)
    if black > 0:
        out = np.clip((out - np.float32(black)) / np.float32(max(1.0 - black, 1e-6)), 0, 1)
    mid = float(midtone)
    if abs(mid - 0.5) > 1e-6:
        out = np.clip(mtf(mid, out), 0, 1).astype(np.float32)
    return out


def render_copy(image, look: Mapping | None):
    """Paint one copy. ``image`` is not written."""
    import numpy as np

    from .postprocess.runner import run_chain

    look = normalize(look)
    work, report = run_chain(
        np.asarray(image),
        chain_settings(look),
        context={"solve": False, "network": False},
    )
    shown = apply_levels(work, look["stretch"]["black_point"], look["stretch"]["midtone"])
    return shown, report


def look_path(root: Path) -> Path:
    return Path(root) / "display_look.json"


def read_look(root: Path) -> dict:
    path = look_path(root)
    if not path.is_file():
        return defaults()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return defaults()
    try:
        return normalize(raw if isinstance(raw, Mapping) else None)
    except ValueError:
        return defaults()


def write_look(root: Path, look: Mapping) -> dict:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    clean = normalize(look)
    payload = json.dumps(clean, indent=2) + "\n"
    path = look_path(root)
    tmp = root / "display_look.json.tmp"
    tmp.write_text(payload, encoding="utf-8")
    atomic_replace(tmp, path)
    return clean


def _preview_copy(root: Path):
    """A small copy of the linear stack. The files on disk are only read."""
    import numpy as np

    from .postprocess.linear import load_linear_copy
    from .session import preview_source

    image = load_linear_copy(root)
    if image is None:
        from .outputs import load_master_npy

        arr = load_master_npy(root / "outputs" / "master_linear.npy")
        if arr is None:
            return None
        image = np.array(arr, dtype=np.float32, copy=True)
    shown = preview_source(np.asarray(image), DISPLAY_LONG_EDGE)
    return np.array(shown, dtype=np.float32, copy=True)


def publish_display(root: Path, look: Mapping | None = None) -> dict:
    """Render the live display preview from a copy. Masters are not opened for write."""
    root = Path(root)
    cfg = normalize(look) if look is not None else read_look(root)
    image = _preview_copy(root)
    if image is None:
        return {"ran": False, "reason": "no linear stack", "applied_version": int(cfg.get("applied_version") or 0)}
    shown, report = render_copy(image, cfg)
    from .outputs import write_jpeg, write_preview_png

    out = root / "outputs"
    out.mkdir(parents=True, exist_ok=True)
    long_side = max(int(shown.shape[0]), int(shown.shape[1]))
    write_preview_png(out / "display_preview.png", shown, max_edge=long_side)
    write_jpeg(out / "display_preview.jpg", shown, quality=85, max_edge=long_side)
    return {
        "ran": True,
        "applied_version": int(cfg.get("applied_version") or 0),
        "seconds": (report or {}).get("seconds"),
    }


def schedule_publish(root: Path, delay: float = 0.45) -> None:
    """Coalesce slider updates so the preview renders once, off the request thread."""
    key = str(Path(root))

    def fire() -> None:
        with _timers_lock:
            _timers.pop(key, None)
        try:
            publish_display(Path(key))
        except Exception:
            log.warning("display preview failed for %s", key, exc_info=True)

    with _timers_lock:
        old = _timers.pop(key, None)
        if old is not None:
            old.cancel()
        timer = threading.Timer(max(0.0, float(delay)), fire)
        timer.daemon = True
        _timers[key] = timer
        timer.start()


def party_host_id(party_id: object) -> str | None:
    """The party host's user id, or None when this stack is not on a party."""
    if party_id is None:
        return None
    try:
        from ..db import session
        from ..models import Party

        with session() as db:
            party = db.get(Party, int(party_id))
            if party is None:
                return None
            return str(party.host_user_id)
    except Exception:
        return None


def viewer_can_edit(manifest: Mapping, user_id: object) -> bool:
    """True only for the party host. Co-hosts and members are not the host."""
    party_id = manifest.get("party_id")
    if party_id is None:
        mem = (manifest.get("members") or {}).get(str(user_id)) or {}
        role = str(mem.get("role") or "")
        return bool(mem.get("host")) and role not in {"cohost", "co-host"}
    host_id = party_host_id(party_id)
    return host_id is not None and str(user_id) == str(host_id)


def require_party_host(manifest: Mapping, user_id: object) -> None:
    from fastapi import HTTPException

    if viewer_can_edit(manifest, user_id):
        return
    raise HTTPException(403, "only the party host can change the live look")


