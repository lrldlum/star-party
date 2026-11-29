"""Decide STACK_BACKEND=auto for the Mac build.

MLX is bundled (mlx==0.32.5). A machine with no Metal device, including the
GitHub macOS runner, falls back to the CPU. This never raises: a missing
library or a failed device probe is a reason string, and the stack still runs.
"""

from __future__ import annotations

import os


def short_exc(exc: BaseException) -> str:
    text = " ".join(str(exc).split())
    if len(text) > 180:
        text = text[:180]
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__


def classify_probe(imported: bool, available: bool, kernel_ok: bool, detail: str) -> tuple[str, str]:
    """Return (active backend, reason). active is 'metal' only when the probe kernel works."""
    if not imported:
        extra = f" ({detail})" if detail else ""
        return "cpu", f"MLX not available{extra}"
    if not available or not kernel_ok:
        return "cpu", "metal unavailable, CPU"
    return "metal", "ok"


def probe_auto() -> dict[str, object]:
    """Probe MLX. ``auto`` uses Metal only when the device answers a tiny kernel."""
    requested = (os.environ.get("STACK_BACKEND") or "auto").strip().lower() or "auto"
    version = ""
    try:
        import mlx.core as mx
    except Exception as exc:  # noqa: BLE001 — a missing wheel is a fallback, not a crash
        detail = short_exc(exc)
        active, reason = classify_probe(False, False, False, detail)
        return _result(requested, active, reason, False, False, version)
    version = str(getattr(mx, "__version__", "") or "")
    # The CI runner is not the M1. Import must succeed, then stacking stays on the CPU.
    # A local M1 smoke sets STARPARTY_REAL_PROBE=1 and runs the kernel instead.
    if os.environ.get("STARPARTY_CI_SMOKE") == "1" and os.environ.get("STARPARTY_REAL_PROBE") != "1":
        return _result(requested, "cpu", "metal unavailable, CPU", True, False, version)
    available = False
    kernel_ok = False
    try:
        available = bool(mx.metal.is_available())
    except Exception:
        available = False
    if available:
        try:
            sample = mx.arange(8, dtype=mx.float32)
            total = mx.sum(sample * 2)
            mx.eval(total)
            kernel_ok = float(total) == 56.0
        except Exception:
            kernel_ok = False
    active, reason = classify_probe(True, available, kernel_ok, "")
    if requested == "cpu":
        active = "cpu"
        reason = "STACK_BACKEND=cpu"
    return _result(requested, active, reason, True, active == "metal", version)


def _result(
    requested: str, active: str, reason: str, imported: bool, metal_ok: bool, version: str = ""
) -> dict[str, object]:
    return {
        "requested": requested,
        "active": active,
        "reason": reason,
        "mlx_imported": imported,
        "metal_available": metal_ok,
        "mlx_version": version,
    }


def probe_log_line(result: dict[str, object]) -> str:
    imported = "yes" if result["mlx_imported"] else "no"
    metal = "yes" if result["metal_available"] else "no"
    return (
        f"auto probe: active={result['active']} mlx={result.get('mlx_version') or 'missing'} "
        f"mlx_imported={imported} metal_available={metal} reason={result['reason']}"
    )
