"""Optional GPU backend for the heavy per-pixel steps: debayer, warp and integration.

Selection: ``STACK_BACKEND=cpu|cuda|mps|metal|auto`` (default ``cpu``; QA 90334e1 P2-5: the GPU numerics are not verified on
real hardware yet, so no server switches to them just because a GPU library and a device happen to be present).

- ``cpu`` (default, also for an unknown value): never import CuPy, PyTorch or MLX; the numpy/scipy code runs exactly as before.
- ``auto``: probe CUDA, then MLX Metal, then Apple MPS, then CPU. CUDA wins when CuPy imports and a
  CUDA device answers a tiny test kernel. Otherwise MLX wins when it imports and ``mx.metal.is_available()``.
  Otherwise MPS wins when PyTorch imports and ``torch.backends.mps.is_available()``.
  The probe lives here; it does not import ``host``.
- ``cuda``: CUDA is required. ``startup_check()`` (API and worker startup) and the first heavy step raise
  ``GpuUnavailable`` when it is not usable (QA P3-3), instead of quietly stacking on the CPU.
- ``mps``: Apple Metal via PyTorch MPS is required, same rule, implemented in ``gpu_mps.py``.
- ``metal``: Metal is required, same rule, implemented in ``gpu_metal.py`` (MLX). CPU and CUDA numerics are unchanged.

Fallback: when a GPU step raises (out of memory, driver error, a CuPy bug), it is logged and the same step is rerun on
the CPU, so a stack never fails because of the GPU. ``STACK_GPU_STRICT=1`` re-raises instead (the benchmark uses this
to find the real out-of-memory concurrency limit). ``Preempted`` (lights-first) always propagates. A GPU result whose
non-finite pixels do not match the expected coverage counts as a failure too (``GpuResultError``, QA P3-1).

The engine modules keep their numpy code; the CUDA variants use the same functions with ``xp`` = cupy and
``cupyx.scipy.ndimage`` in place of numpy / scipy.ndimage (the "xp pattern"). Metal uses the same fallback
(``run``) with an MLX module in place of that pair. A failing Metal step is logged and rerun on the CPU.
"""

from __future__ import annotations

import logging
import os
import threading

from .preempt import Preempted

log = logging.getLogger("starparty.engine.gpu")

MODES = ("cpu", "cuda", "mps", "metal", "auto")

_lock = threading.Lock()
_stats_lock = threading.Lock()
_cache: dict = {}  # mode -> (mods or None, reason)
_stats = {"gpu_calls": 0, "fallbacks": 0, "last_error": None}


class GpuUnavailable(RuntimeError):
    """STACK_BACKEND=cuda, mps or metal, but that device is not usable."""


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


def _resolve_mps():
    with _lock:
        if "mps" not in _cache:
            from . import gpu_mps
            runtime, why = gpu_mps.probe()
            mods = None if runtime is None else (runtime, None)
            _cache["mps"] = (mods, why)
            if mods is not None:
                log.info("stack backend: mps (Apple Metal GPU, %s)", gpu_mps.device_name(runtime))
            elif requested_mode() == "mps":
                log.error("STACK_BACKEND=mps but %s", why)
        return _cache["mps"]


def _resolve_metal():
    with _lock:
        if "metal" not in _cache:
            from . import gpu_metal
            mx, why = gpu_metal.probe()
            mods = None if mx is None else (mx, None)
            _cache["metal"] = (mods, why)
            if mods is not None:
                log.info("stack backend: metal (mlx, %s)", gpu_metal.device_name(mx))
            elif requested_mode() == "metal":
                log.error("STACK_BACKEND=metal but %s", why)
        return _cache["metal"]


def get_cupy():
    """(cupy, cupyx.scipy.ndimage) when the CUDA backend is selected and usable, else None.
    Raises GpuUnavailable for STACK_BACKEND=cuda without a usable CUDA device."""
    mode = requested_mode()
    if mode in ("cpu", "mps", "metal"):
        return None
    mods, why = _resolve(mode)
    if mods is None and mode == "cuda":
        raise GpuUnavailable(f"STACK_BACKEND=cuda but {why}")
    return mods


def get_mps():
    """(torch, None) when the MPS backend is selected and usable, else None.

    Raises GpuUnavailable for STACK_BACKEND=mps without a usable MPS device.
    ``auto`` does not raise: it returns None when MPS is not usable (and does not
    probe MPS at all when CUDA already won).
    """
    mode = requested_mode()
    if mode in ("cpu", "cuda", "metal"):
        return None
    if mode == "auto" and get_cupy() is not None:
        return None
    if mode == "auto" and get_metal() is not None:
        return None
    mods, why = _resolve_mps()
    if mods is None and mode == "mps":
        raise GpuUnavailable(f"STACK_BACKEND=mps but {why}")
    return mods


def get_metal():
    """(mlx.core, None) when the Metal backend is selected and usable, else None.

    Raises GpuUnavailable for STACK_BACKEND=metal without a usable Metal device.
    ``auto`` does not raise: it returns None when Metal is not usable (and does not
    probe Metal at all when CUDA already won).
    """
    mode = requested_mode()
    if mode in ("cpu", "cuda", "mps"):
        return None
    if mode == "auto" and get_cupy() is not None:
        return None
    mods, why = _resolve_metal()
    if mods is None and mode == "metal":
        raise GpuUnavailable(f"STACK_BACKEND=metal but {why}")
    return mods


def accelerator() -> tuple[str, tuple | None]:
    """``('cpu'|'cuda'|'mps'|'metal', modules)``.

    CUDA modules are ``(cupy, cupyx.scipy.ndimage)``. MPS modules are ``(torch, None)``.
    Metal modules are ``(mlx.core, None)``.
    ``auto`` tries cuda, then metal (MLX), then mps, then cpu. Raises GpuUnavailable when cuda, mps
    or metal was requested and that device is not usable.
    """
    mode = requested_mode()
    if mode == "cpu":
        return "cpu", None
    if mode == "cuda":
        return "cuda", get_cupy()
    if mode == "mps":
        return "mps", get_mps()
    if mode == "metal":
        return "metal", get_metal()
    mods = get_cupy()
    if mods is not None:
        return "cuda", mods
    metal = get_metal()
    if metal is not None:
        return "metal", metal
    mps = get_mps()
    if mps is not None:
        return "mps", mps
    return "cpu", None


def startup_check() -> str:
    """Call at process start: returns the backend name.

    Raises GpuUnavailable for cuda/mps/metal mode without a usable device. ``cpu`` and ``auto``
    do not raise; ``auto`` returns whichever of cuda, metal, mps, cpu the probe selected.
    """
    kind, _mods = accelerator()
    return "cpu" if kind == "cpu" else kind


def backend_name() -> str:
    """Active backend. Does not raise (status calls must not)."""
    mode = requested_mode()
    if mode == "cpu":
        return "cpu"
    if mode == "cuda":
        return "cpu" if _resolve(mode)[0] is None else "cuda"
    if mode == "mps":
        return "cpu" if _resolve_mps()[0] is None else "mps"
    if mode == "metal":
        return "cpu" if _resolve_metal()[0] is None else "metal"
    if _resolve("auto")[0] is not None:
        return "cuda"
    if _resolve_metal()[0] is not None:
        return "metal"
    if _resolve_mps()[0] is not None:
        return "mps"
    return "cpu"


def reason() -> str:
    """Why ``backend_name()`` is what it is. Does not raise.

    When ``auto`` finds neither GPU and MLX is not installed, the CUDA probe string is
    returned unchanged (existing callers match it exactly). A Metal device that was
    probed and rejected is appended.
    """
    mode = requested_mode()
    if mode == "cpu":
        return "STACK_BACKEND=cpu"
    if mode == "cuda":
        return _resolve(mode)[1]
    if mode == "mps":
        return _resolve_mps()[1]
    if mode == "metal":
        return _resolve_metal()[1]
    mods, why = _resolve("auto")
    if mods is not None:
        return why
    metal_mods, metal_why = _resolve_metal()
    if metal_mods is not None:
        return metal_why
    mps_mods, mps_why = _resolve_mps()
    if mps_mods is not None:
        return mps_why
    if metal_why.startswith("MLX not available") and (
        mps_why.startswith("PyTorch not available") or mps_why.startswith("no MPS device")
        or mps_why.startswith("PyTorch was built without MPS")
    ):
        return why
    if metal_why.startswith("MLX not available"):
        return why
    extra = metal_why
    if not mps_why.startswith("PyTorch not available"):
        extra = f"{metal_why}; {mps_why}"
    return f"{why}; {extra}"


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
                                   "CUBLAS_STATUS_ALLOC_FAILED", "CUFFT_ALLOC_FAILED",
                                   "kIOGPUCommandBufferCallbackErrorOutOfMemory", "Failed to allocate"))


def free_pool(cp) -> None:
    try:
        cp.get_default_memory_pool().free_all_blocks()
        cp.get_default_pinned_memory_pool().free_all_blocks()
    except Exception:
        pass


def run(step: str, gpu_fn, cpu_fn):
    """Run ``gpu_fn(*mods)`` on the active CUDA or Metal backend, else / on failure ``cpu_fn()``.

    CUDA passes ``(cupy, cupyx.scipy.ndimage)``. MPS passes ``(torch, None)``.
    Metal passes ``(mlx.core, None)``.
    """
    kind, mods = accelerator()
    if kind == "cpu" or mods is None:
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
        if kind == "cuda":
            free_pool(mods[0])
        elif kind == "mps":
            from .gpu_mps import free_pool as free_mps
            free_mps(mods[0])
        else:
            from .gpu_metal import free_pool as free_metal
            free_metal(mods[0])
        return cpu_fn()
