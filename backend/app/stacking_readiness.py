"""Host computer stacking readiness: GPU for fast live stacking, CPU fallback, or incapable.

The Windows/Mac host already reports the active stacker on ``/host/api/status``. This module
turns that same CUDA / CuPy / Metal probe into a UI-facing readiness check used when creating
or hosting a Star Party. CPU-only machines stay usable; the warning recommends a GPU without
blocking a capable host.
"""

from __future__ import annotations

from typing import Any

GPU_READY = "gpu_ready"
CPU_ONLY = "cpu_only"
INCAPABLE = "incapable"

GPU_READY_TITLE = "GPU ready for live stacking"
GPU_READY_BODY = "This computer has a GPU available for fast live stacking."

CPU_ONLY_TITLE = "CPU-only stacking on this computer"
CPU_ONLY_BODY = (
    "A stacking-capable computer with a GPU is recommended for fast live stacking. "
    "This host can still stack frames on the CPU."
)

INCAPABLE_TITLE = "This computer is not ready to stack"
INCAPABLE_BODY = (
    "A stacking-capable computer, preferably with a GPU for fast live stacking, "
    "is recommended before hosting a Star Party."
)


def classify_stacking_readiness(
    *,
    capable: bool,
    backend: str | None,
    gpu_name: str | None = None,
    reason: str | None = None,
    disk_full: bool = False,
    disk_reason: str | None = None,
) -> dict[str, Any]:
    """Map a probe result to gpu_ready / cpu_only / incapable without blocking CPU hosts."""
    active = (backend or "cpu").strip().lower()
    gpu = active in {"cuda", "metal"} and bool(gpu_name or active)
    if disk_full or not capable:
        kind = INCAPABLE
        title = INCAPABLE_TITLE
        detail = disk_reason or reason or INCAPABLE_BODY
        body = INCAPABLE_BODY if not detail or detail == INCAPABLE_BODY else f"{INCAPABLE_BODY} {detail}"
        show = True
        gpu = False
        capable_out = False
    elif gpu:
        kind = GPU_READY
        title = GPU_READY_TITLE
        body = GPU_READY_BODY if not gpu_name else f"{GPU_READY_BODY} ({gpu_name})"
        show = False
        capable_out = True
    else:
        kind = CPU_ONLY
        title = CPU_ONLY_TITLE
        body = CPU_ONLY_BODY
        show = True
        capable_out = True
        gpu = False
    return {
        "kind": kind,
        "capable": capable_out,
        "gpu": gpu,
        "backend": active if active in {"cpu", "cuda", "metal"} else "cpu",
        "gpu_name": gpu_name,
        "reason": reason,
        "show_warning": show,
        "blocks_hosting": False,
        "title": title,
        "body": body,
    }


def _gpu_name(active: str) -> str | None:
    try:
        from .engine import gpu as gpu_mod
    except Exception:
        return None
    try:
        if active == "cuda":
            mods = gpu_mod.get_cupy()
            if mods:
                return gpu_mod.device_name(mods[0])
        if active == "metal":
            from .engine import gpu_metal

            mods = gpu_mod.get_metal()
            if mods:
                return gpu_metal.device_name(mods[0])
    except Exception:
        return None
    return None


def probe_stacking_readiness(*, disk_full: bool = False, disk_reason: str | None = None) -> dict[str, Any]:
    """Run the existing CUDA/CuPy/Metal detection and classify the host."""
    try:
        import numpy  # noqa: F401
        from .engine import gpu as gpu_mod
        from .engine.session import StackSession  # noqa: F401
    except Exception as exc:
        return classify_stacking_readiness(
            capable=False,
            backend="cpu",
            reason=f"Stacking engine is not available ({exc.__class__.__name__}).",
            disk_full=disk_full,
            disk_reason=disk_reason,
        )
    try:
        active = gpu_mod.backend_name()
        why = gpu_mod.reason()
    except Exception as exc:
        return classify_stacking_readiness(
            capable=False,
            backend="cpu",
            reason=f"GPU detection failed ({exc.__class__.__name__}).",
            disk_full=disk_full,
            disk_reason=disk_reason,
        )
    name = _gpu_name(active) if active in {"cuda", "metal"} else None
    if active in {"cuda", "metal"} and not name:
        name = "GPU"
    return classify_stacking_readiness(
        capable=True,
        backend=active,
        gpu_name=name,
        reason=why,
        disk_full=disk_full,
        disk_reason=disk_reason,
    )
