"""Optional CUDA backend (CuPy) for the heavy per-pixel steps: debayer, warp and integration.

Selection: ``STACK_BACKEND=cpu|cuda|auto`` (default ``cpu``; QA 90334e1 P2-5: the GPU numerics are not verified on
real hardware yet, so no server switches to them just because CuPy and a GPU happen to be present).

- ``cpu`` (default, also for an unknown value): never import CuPy; the numpy/scipy code runs exactly as before.
- ``auto``: use CUDA when CuPy (``cupy-cuda12x``) imports and a CUDA device answers a tiny test kernel, else CPU.
- ``cuda``: CUDA is required. ``startup_check()`` (API and worker startup) and the first heavy step raise
  ``GpuUnavailable`` when it is not usable (QA P3-3), instead of quietly stacking on the CPU.

Fallback: when a GPU step raises (out of memory, driver error, a CuPy bug), it is logged and the same step is rerun on
the CPU, so a stack never fails because of the GPU. ``STACK_GPU_STRICT=1`` re-raises instead (the benchmark uses this
to find the real out-of-memory concurrency limit). ``Preempted`` (lights-first) always propagates. A GPU result whose
non-finite pixels do not match the expected coverage counts as a failure too (``GpuResultError``, QA P3-1).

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
_stats_lock = threading.Lock()
_cache: dict = {}  # mode -> (mods or None, reason)
_stats = {"gpu_calls": 0, "fallbacks": 0, "last_error": None}


class GpuUnavailable(RuntimeError):
    """STACK_BACKEND=cuda but CUDA is not usable."""


class GpuResultError(RuntimeError):
    """A GPU step returned non-finite pixels where the input coverage says there must be data."""


def requested_mode() -> str:
    mode = (os.environ.get("STACK_BACKEND") or "cpu").strip().lower()
    if mode not in MODES:
        log.warning("STACK_BACKEND=%r is not one of %s; using cpu", mode, "|".join(MODES))
        mode = "cpu"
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


def _resolve(mode: str):
    with _lock:
        if mode not in _cache:
            mods, why = _probe()
            _cache[mode] = (mods, why)
            if mods is not None:
                log.info("stack backend: CUDA (%s)", device_name(mods[0]))
            elif mode == "cuda":
                log.error("STACK_BACKEND=cuda but %s", why)
            else:
                log.info("stack backend: CPU (%s)", why)
        return _cache[mode]


def get_cupy():
    """(cupy, cupyx.scipy.ndimage) when the CUDA backend is selected and usable, else None.
    Raises GpuUnavailable for STACK_BACKEND=cuda without a usable CUDA device."""
    mode = requested_mode()
    if mode == "cpu":
        return None
    mods, why = _resolve(mode)
    if mods is None and mode == "cuda":
        raise GpuUnavailable(f"STACK_BACKEND=cuda but {why}")
    return mods


def startup_check() -> str:
    """Call at process start: returns the backend name; raises GpuUnavailable for cuda mode without CUDA."""
    return "cuda" if get_cupy() is not None else "cpu"


def backend_name() -> str:
    mode = requested_mode()
    return "cpu" if mode == "cpu" or _resolve(mode)[0] is None else "cuda"


def reason() -> str:
    mode = requested_mode()
    return "STACK_BACKEND=cpu" if mode == "cpu" else _resolve(mode)[1]


def reset() -> None:
    """Forget the probe result (tests, or after changing STACK_BACKEND)."""
    with _lock:
        _cache.clear()
    with _stats_lock:
        _stats.update(gpu_calls=0, fallbacks=0, last_error=None)


def stats() -> dict:
    with _stats_lock:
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
        with _stats_lock:
            _stats["gpu_calls"] += 1
        return gpu_fn(*mods)
    except Preempted:
        raise
    except Exception as exc:
        if strict():
            raise
        with _stats_lock:
            _stats["fallbacks"] += 1
            _stats["last_error"] = f"{step}: {exc.__class__.__name__}: {exc}"
        log.warning("GPU %s failed (%s: %s); redoing it on the CPU", step, exc.__class__.__name__, exc)
        free_pool(mods[0])
        return cpu_fn()
