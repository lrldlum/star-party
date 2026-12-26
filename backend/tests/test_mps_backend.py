"""STACK_BACKEND=mps detection, stacking on the fake MPS runtime, and CPU fallback."""

from __future__ import annotations

import logging
import os
import sys

import numpy as np
import pytest

from app.engine import gpu
from app.engine.align import Transform, warp
from app.engine.debayer import debayer
from app.engine.gpu_mps import fake_runtime, stretch_device
from app.engine.integrate import IntegrationParams, integrate
from app.engine.stretch import StretchParams, apply_stretch


SHIM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_metal")
CUPY_SHIM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_cupy")


@pytest.fixture
def backend(monkeypatch):
    saved_mods = {k: v for k, v in sys.modules.items()
                  if k == "mlx" or k.startswith("mlx.") or k == "cupy" or k.startswith(("cupy.", "cupyx"))}
    saved_path = list(sys.path)

    def use(mode: str, *, mps: bool = True, metal: bool = False):
        for key in [k for k in sys.modules if k == "mlx" or k.startswith("mlx.") or k == "cupy"
                    or k.startswith(("cupy.", "cupyx"))]:
            del sys.modules[key]
        sys.path[:] = [p for p in sys.path if os.path.abspath(p) not in (os.path.abspath(SHIM), os.path.abspath(CUPY_SHIM))]
        monkeypatch.setenv("STACK_BACKEND", mode)
        if mps:
            monkeypatch.setenv("STACK_FAKE_MPS", "1")
        else:
            monkeypatch.delenv("STACK_FAKE_MPS", raising=False)
        if metal:
            sys.path.insert(0, SHIM)
            monkeypatch.setenv("STACK_FAKE_METAL", "1")
        else:
            monkeypatch.delenv("STACK_FAKE_METAL", raising=False)
        monkeypatch.delenv("STACK_GPU_STRICT", raising=False)
        monkeypatch.delenv("FAKE_MPS_DEVICES", raising=False)
        monkeypatch.delenv("FAKE_METAL_DEVICES", raising=False)
        gpu.reset()
        if mps:
            fake_runtime().reset()
        return gpu

    yield use
    for key in [k for k in sys.modules if k == "mlx" or k.startswith("mlx.") or k == "cupy"
                or k.startswith(("cupy.", "cupyx"))]:
        del sys.modules[key]
    sys.modules.update(saved_mods)
    sys.path[:] = saved_path
    gpu.reset()


def test_mps_without_pytorch_fails_at_startup(backend):
    backend("mps", mps=False)
    with pytest.raises(gpu.GpuUnavailable, match="STACK_BACKEND=mps but"):
        gpu.startup_check()
    assert gpu.backend_name() == "cpu"


def test_mps_without_a_device_fails_at_startup(backend, monkeypatch):
    backend("mps")
    monkeypatch.setenv("FAKE_MPS_DEVICES", "0")
    gpu.reset()
    with pytest.raises(gpu.GpuUnavailable, match="no MPS device"):
        gpu.startup_check()
    assert gpu.backend_name() == "cpu"
    assert gpu.reason() == "no MPS device"


def test_startup_log_names_mps_and_apple_metal(backend, caplog):
    backend("mps")
    with caplog.at_level(logging.INFO, logger="starparty.engine.gpu"):
        gpu.reset()
        assert gpu.startup_check() == "mps"
    assert any("mps" in rec.message and "Apple Metal GPU" in rec.message for rec in caplog.records)
    assert gpu.backend_name() == "mps"


def test_cpu_mode_never_uses_mps(backend):
    backend("cpu", mps=True)
    assert gpu.get_mps() is None and gpu.backend_name() == "cpu"
    raw = np.arange(40 * 30, dtype=np.float32).reshape(40, 30)
    debayer(raw, "RGGB")
    assert gpu.stats()["gpu_calls"] == 0


def test_auto_prefers_mlx_when_mlx_is_available(backend):
    backend("auto", mps=True, metal=True)
    assert gpu.backend_name() == "metal"
    assert gpu.startup_check() == "metal"
    assert gpu.get_mps() is None
    assert gpu.get_metal() is not None


def test_auto_uses_mps_when_mlx_is_missing(backend):
    backend("auto", mps=True, metal=False)
    assert gpu.backend_name() == "mps"
    assert gpu.startup_check() == "mps"
    assert gpu.get_metal() is None


def test_auto_falls_back_to_mps_when_mlx_has_no_device(backend, monkeypatch):
    backend("auto", mps=True, metal=True)
    monkeypatch.setenv("FAKE_METAL_DEVICES", "0")
    gpu.reset()
    assert gpu.backend_name() == "mps"
    assert gpu.get_metal() is None


def test_auto_without_cuda_mps_or_metal_keeps_the_cuda_reason(backend):
    backend("auto", mps=False, metal=False)
    assert gpu.backend_name() == "cpu"
    assert "CuPy not available" in gpu.reason()
    assert "MLX" not in gpu.reason()


def test_mps_debayer_warp_integrate_and_stretch_match_cpu(backend):
    raw = (np.arange(48 * 40, dtype=np.float32).reshape(48, 40) % 97) + 10
    backend("cpu", mps=False)
    cpu_rgb = debayer(raw, "RGGB")
    backend("mps")
    mps_rgb = debayer(raw, "RGGB")
    assert gpu.stats()["gpu_calls"] >= 1
    np.testing.assert_allclose(mps_rgb, cpu_rgb, rtol=1e-5, atol=1e-4)

    image = cpu_rgb
    transform = Transform(np.array([[1.0, 0.0, 1.5], [0.0, 1.0, -0.5]], dtype=np.float64), 8, 0.1)
    assert transform.inliers == 8
    backend("cpu", mps=False)
    cpu_warp = warp(image, transform, image.shape[:2])
    backend("mps")
    mps_warp = warp(image, transform, image.shape[:2])
    finite = np.isfinite(cpu_warp) & np.isfinite(mps_warp)
    np.testing.assert_allclose(mps_warp[finite], cpu_warp[finite], rtol=1e-4, atol=1e-3)

    frames = [cpu_rgb + i for i in range(4)]
    weights = [1.0, 1.0, 0.8, 1.2]
    params = IntegrationParams(rejection="sigma", min_frames_for_rejection=3)
    backend("cpu", mps=False)
    cpu_stack = integrate(frames, weights, params)
    backend("mps")
    mps_stack = integrate(frames, weights, params)
    finite = np.isfinite(cpu_stack.image) & np.isfinite(mps_stack.image)
    np.testing.assert_allclose(mps_stack.image[finite], cpu_stack.image[finite], rtol=1e-4, atol=1e-3)

    backend("cpu", mps=False)
    cpu_stretch, _ = apply_stretch(cpu_rgb, StretchParams(mode="arcsinh", color_calibration="none"))
    backend("mps")
    mps_stretch, _ = apply_stretch(cpu_rgb, StretchParams(mode="arcsinh", color_calibration="none"))
    np.testing.assert_allclose(mps_stretch, cpu_stretch, rtol=1e-5, atol=1e-5)
    stretched = stretch_device(fake_runtime(), cpu_rgb)
    assert stretched.shape == cpu_rgb.shape
    assert float(np.nanmin(stretched)) >= 0.0 and float(np.nanmax(stretched)) <= 1.0


def test_mps_error_falls_back_to_cpu(backend, caplog):
    backend("mps")
    fake_runtime()._fail_on = "debayer"
    raw = np.arange(32 * 24, dtype=np.float32).reshape(32, 24)
    with caplog.at_level(logging.WARNING, logger="starparty.engine.gpu"):
        out = debayer(raw, "RGGB")
    fallbacks = gpu.stats()["fallbacks"]
    backend("cpu", mps=False)
    ref = debayer(raw, "RGGB")
    np.testing.assert_allclose(out, ref, rtol=0, atol=0)
    assert fallbacks >= 1
    assert any("redoing it on the CPU" in rec.message for rec in caplog.records)


def test_nonfinite_mps_output_is_redone_on_the_cpu(backend):
    backend("mps")
    fake_runtime()._nan_on = "debayer"
    raw = np.arange(32 * 24, dtype=np.float32).reshape(32, 24) + 5
    out = debayer(raw, "RGGB")
    fallbacks = gpu.stats()["fallbacks"]
    backend("cpu", mps=False)
    ref = debayer(raw, "RGGB")
    np.testing.assert_allclose(out, ref, rtol=0, atol=0)
    assert fallbacks >= 1


def test_real_mps_probe_never_raises():
    os.environ.pop("STACK_FAKE_MPS", None)
    from app.engine.gpu_mps import probe

    runtime, reason = probe()
    assert reason
    if runtime is None:
        assert "MPS" in reason or "PyTorch" in reason
