"""Parity of STACK_BACKEND=metal on a real Metal device.

Skipped unless MLX imports and ``mx.metal.is_available()`` is true (Justin's M1). The fake shim
is not a Metal device. Run with ``pytest -m metal_real`` from ``backend/`` after ``pip install 'mlx==0.32.5'``.
"""

from __future__ import annotations

import os

import numpy as np
import pytest

from app.engine import gpu
from app.engine.align import warp
from app.engine.debayer import debayer
from app.engine.integrate import IntegrationParams, integrate

def _metal_device() -> bool:
    if os.environ.get("STACK_FAKE_METAL") == "1":
        return False
    try:
        import mlx.core as mx
    except Exception:
        return False
    if getattr(mx, "FAKE", False):
        return False
    try:
        return bool(mx.metal.is_available())
    except Exception:
        return False


pytestmark = [pytest.mark.metal_real, pytest.mark.skipif(not _metal_device(), reason="no Metal device")]


def _rel(got: np.ndarray, ref: np.ndarray) -> tuple[float, float]:
    both = np.isfinite(got) & np.isfinite(ref)
    assert np.array_equal(np.isfinite(got), np.isfinite(ref))
    diff = np.abs(got[both].astype(np.float64) - ref[both].astype(np.float64))
    scale = float(np.ptp(ref[np.isfinite(ref)].astype(np.float64))) or 1.0
    return float(diff.max() / scale), float(diff.mean() / scale)


def test_real_metal_matches_cpu_within_the_documented_tolerance(monkeypatch):
    from app.engine.gpu_metal import TOL_MAX_REL, TOL_MEAN_REL
    from test_metal_backend import _affine

    monkeypatch.delenv("STACK_FAKE_METAL", raising=False)
    monkeypatch.setenv("STACK_GPU_STRICT", "1")
    rng = np.random.default_rng(11)
    raw = rng.uniform(100, 4000, (96, 80)).astype(np.float32)
    monkeypatch.setenv("STACK_BACKEND", "cpu")
    gpu.reset()
    cpu_rgb = debayer(raw, "RGGB")
    transform = _affine(8.0, 1.05, (2.5, -1.5))
    cpu_warp = warp(cpu_rgb, transform, (90, 76))
    frames = [cpu_rgb + rng.normal(0, 20, cpu_rgb.shape).astype(np.float32) for _ in range(4)]
    cpu_int = integrate(frames, [1, 1, 1, 1], IntegrationParams(rejection="sigma", chunk_mb=1))
    monkeypatch.setenv("STACK_BACKEND", "metal")
    gpu.reset()
    assert gpu.startup_check() == "metal"
    assert gpu.backend_name() == "metal"
    max_rel, mean_rel = _rel(debayer(raw, "RGGB"), cpu_rgb)
    assert max_rel <= TOL_MAX_REL and mean_rel <= TOL_MEAN_REL
    max_rel, mean_rel = _rel(warp(cpu_rgb, transform, (90, 76)), cpu_warp)
    assert max_rel <= TOL_MAX_REL and mean_rel <= TOL_MEAN_REL
    got = integrate(frames, [1, 1, 1, 1], IntegrationParams(rejection="sigma", chunk_mb=1))
    max_rel, mean_rel = _rel(got.image, cpu_int.image)
    assert max_rel <= TOL_MAX_REL and mean_rel <= TOL_MEAN_REL
    assert gpu.stats()["fallbacks"] == 0
