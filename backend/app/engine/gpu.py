"""Optional CUDA backend (CuPy) for the heavy per-pixel steps: debayer, warp and integration.

Selection: ``STACK_BACKEND=cpu|cuda|auto`` (default ``auto``).

- ``cpu``: never import CuPy; the numpy/scipy code runs exactly as before.
- ``auto``: use CUDA when CuPy (``cupy-cuda12x``) imports and a CUDA device answers a tiny test kernel, else CPU.
  A server without CuPy (the live server today) therefore behaves byte-for-byte as before.
- ``cuda``: same as ``auto`` but logs a warning when CUDA is not usable (still falls back to CPU).

Fallback: when a GPU step raises (out of memory, driver error, a CuPy bug), it is logged and the same step is rerun on
the CPU, so a stack never fails because of the GPU. ``STACK_GPU_STRICT=1`` re-raises instead (the benchmark uses this
to find the real out-of-memory concurrency limit). ``Preempted`` (lights-first) always propagates.

The engine modules keep their numpy code; the GPU variants use the same functions with ``xp`` = cupy and
``cupyx.scipy.ndimage`` in place of numpy / scipy.ndimage (the "xp pattern").
"""

from __future__ import annotations

import logging
import os
import threading

from .preempt import Preempted

log = logging.getLogger("starparty.engine.gpu")

MODES = ("cpu", "cuda", "auto")

_lock = threading.Lock()
_cache: dict = {}  # mode -> (mods or None, reason)
_stats = {"gpu_calls": 0, "fallbacks": 0, "last_error": None}


def requested_mode() -> str:
    mode = (os.environ.get("STACK_BACKEND") or "auto").strip().lower()
    if mode not in MODES:
        log.warning("STACK_BACKEND=%r is not one of %s; using auto", mode, "|".join(MODES))
        mode = "auto"
    return mode


def strict() -> bool:
    return os.environ.get("STACK_GPU_STRICT", "0").strip() == "1"


def _probe():
    try:
        import cupy as cp  # noqa: WPS433 (optional dependency)
        import cupyx.scipy.ndimage as cnd
    except Exception as exc:  # ImportError, or a broken CUDA install raising at import
        return None, f"CuPy not available ({exc.__class__.__name__}: {exc})"
    try:
        n = int(cp.cuda.runtime.getDeviceCount())
        if n < 1:
            return None, "no CUDA device"
        a = cp.arange(8, dtype=cp.float32)
        if float((a * 2).sum()) != 56.0:
            return None, "CUDA test kernel gave a wrong result"
    except Exception as exc:
        return None, f"CUDA not usable ({exc.__class__.__name__}: {exc})"
    return (cp, cnd), "ok"


def get_cupy():
    """(cupy, cupyx.scipy.ndimage) when the CUDA backend is selected and usable, else None."""
    mode = requested_mode()
    if mode == "cpu":
        return None
    with _lock:
        if mode not in _cache:
            mods, reason = _probe()
            _cache[mode] = (mods, reason)
            if mods is not None:
                log.info("stack backend: CUDA (%s)", device_name(mods[0]))
            elif mode == "cuda":
                log.warning("STACK_BACKEND=cuda but %s; stacking on the CPU", reason)
            else:
                log.info("stack backend: CPU (%s)", reason)
        return _cache[mode][0]


def backend_name() -> str:
    return "cuda" if get_cupy() is not None else "cpu"


def reason() -> str:
    get_cupy()
    entry = _cache.get(requested_mode())
    return "STACK_BACKEND=cpu" if entry is None else entry[1]


def reset() -> None:
    """Forget the probe result (tests, or after changing STACK_BACKEND)."""
    with _lock:
        _cache.clear()
        _stats.update(gpu_calls=0, fallbacks=0, last_error=None)


def stats() -> dict:
    return dict(_stats)


def device_name(cp) -> str:
    try:
        props = cp.cuda.runtime.getDeviceProperties(cp.cuda.Device().id)
        name = props.get("name", b"?")
        return name.decode() if isinstance(name, bytes) else str(name)
    except Exception:
        return "unknown CUDA device"


def is_oom(exc: BaseException) -> bool:
    text = f"{exc.__class__.__name__} {exc}"
    return any(s in text for s in ("OutOfMemory", "out of memory", "cudaErrorMemoryAllocation",
                                   "CUBLAS_STATUS_ALLOC_FAILED", "CUFFT_ALLOC_FAILED"))


def free_pool(cp) -> None:
    try:
        cp.get_default_memory_pool().free_all_blocks()
        cp.get_default_pinned_memory_pool().free_all_blocks()
    except Exception:
        pass


def run(step: str, gpu_fn, cpu_fn):
    """Run ``gpu_fn(cp, cnd)`` on the CUDA backend, else / on failure ``cpu_fn()``."""
    mods = get_cupy()
    if mods is None:
        return cpu_fn()
    try:
        _stats["gpu_calls"] += 1
        return gpu_fn(*mods)
    except Preempted:
        raise
    except Exception as exc:
        if strict():
            raise
        _stats["fallbacks"] += 1
        _stats["last_error"] = f"{step}: {exc.__class__.__name__}: {exc}"
        log.warning("GPU %s failed (%s: %s); redoing it on the CPU", step, exc.__class__.__name__, exc)
        free_pool(mods[0])
        return cpu_fn()
