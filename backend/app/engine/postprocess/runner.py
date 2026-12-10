"""Run the enabled steps, in order, on a copy of the image."""

from __future__ import annotations

import time

import numpy as np

from ..gpu import backend_name
from .settings import normalize

# Linear steps first, then the display stretch, then steps that belong on the
# stretched picture. Modules that are not on this branch are skipped.
_ORDER = (
    "gradient",
    "colorcal",
    "deconv",
    "stretch",
    "star_reduction",
    "noise",
)


def _handlers() -> dict:
    found = {}
    from .gradient import extract_background
    from .stretch_step import autostretch
    found["gradient"] = extract_background
    found["stretch"] = autostretch
    for name, module, attr in (
        ("colorcal", "colorcal", "photometric_color"),
        ("deconv", "deconv", "deconvolve"),
        ("star_reduction", "starreduce", "reduce_stars"),
        ("noise", "starreduce", "reduce_noise"),
    ):
        try:
            mod = __import__(f"{__package__}.{module}", fromlist=[attr])
        except ImportError:
            continue
        fn = getattr(mod, attr, None)
        if callable(fn):
            found[name] = fn
    return found


def run_chain(image: np.ndarray, settings: dict | None = None, *, context: dict | None = None):
    """Return ``(processed_copy, report)``. ``image`` is not modified."""
    cfg = normalize(settings)
    ctx = context or {}
    work = np.array(image, dtype=np.float32, copy=True)
    handlers = _handlers()
    steps = []
    t0 = time.perf_counter()
    domain = "linear"
    for name in _ORDER:
        step = (cfg.get("steps") or {}).get(name) or {}
        if not step.get("enabled"):
            continue
        fn = handlers.get(name)
        if fn is None:
            steps.append({"name": name, "enabled": True, "skipped": "not installed"})
            continue
        started = time.perf_counter()
        try:
            work, detail = fn(work, step, ctx)
        except Exception as exc:
            steps.append({
                "name": name, "enabled": True, "error": f"{exc.__class__.__name__}: {exc}",
                "seconds": round(time.perf_counter() - started, 4),
            })
            continue
        if name == "stretch":
            domain = "display"
        steps.append({
            "name": name,
            "enabled": True,
            "seconds": round(time.perf_counter() - started, 4),
            "detail": detail,
        })
    report = {
        "steps": steps,
        "domain": domain,
        "backend": backend_name(),
        "seconds": round(time.perf_counter() - t0, 4),
        "view": cfg["view"],
    }
    return work, report
