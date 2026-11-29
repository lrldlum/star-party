"""STACK_BACKEND=metal on the numpy MLX shim (tests/fake_metal). No Apple GPU required.

Parity is float32 against the CPU path. Tolerances are max |diff| / data range <= 1e-3 and
mean |diff| / range <= 1e-5 (gpu_metal.TOL_*). The shim runs the same math as MLX, so these
numbers are the parity cost of the cubic B-spline resample, not a looser fake.
"""

from __future__ import annotations

import json
import logging
import os
import sys

import numpy as np
import pytest

from app.engine import gpu, synth
from app.engine.align import Transform, warp
from app.engine.debayer import debayer
from app.engine.gpu_metal import TOL_MAX_REL, TOL_MEAN_REL, recommended_max_concurrent_stacks
from app.engine.integrate import IntegrationParams, integrate
from app.engine.preempt import Preempted, preemptible
from app.engine.session import StackSession

SHIM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_metal")
CUPY_SHIM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_cupy")


def _rel(got: np.ndarray, ref: np.ndarray) -> dict:
    finite_got = np.isfinite(got)
    finite_ref = np.isfinite(ref)
    assert np.array_equal(finite_got, finite_ref), "coverage (NaN mask) disagrees"
    both = finite_got & finite_ref
    if not both.any():
        return {"max": 0.0, "mean": 0.0, "max_rel": 0.0, "mean_rel": 0.0, "scale": 1.0}
    diff = np.abs(got[both].astype(np.float64) - ref[both].astype(np.float64))
    scale = float(np.ptp(ref[finite_ref].astype(np.float64))) or 1.0
    return {"max": float(diff.max()), "mean": float(diff.mean()), "max_rel": float(diff.max() / scale),
            "mean_rel": float(diff.mean() / scale), "scale": scale}


def _assert_close(got: np.ndarray, ref: np.ndarray, label: str) -> dict:
    stats = _rel(got, ref)
    assert stats["max_rel"] <= TOL_MAX_REL, (label, stats)
    assert stats["mean_rel"] <= TOL_MEAN_REL, (label, stats)
    return stats


@pytest.fixture
def backend(monkeypatch):
    """Put the fake MLX (and optionally fake CuPy) on sys.path for one test, then restore."""
    saved_mods = {k: v for k, v in sys.modules.items()
                  if k == "mlx" or k.startswith("mlx.") or k == "cupy" or k.startswith(("cupy.", "cupyx"))}
    saved_path = list(sys.path)

    def use(mode: str, *, metal: bool = True, cupy: bool = False):
        for key in [k for k in sys.modules if k == "mlx" or k.startswith("mlx.") or k == "cupy"
                    or k.startswith(("cupy.", "cupyx"))]:
            del sys.modules[key]
        sys.path[:] = [p for p in sys.path if os.path.abspath(p) not in (os.path.abspath(SHIM), os.path.abspath(CUPY_SHIM))]
        if metal:
            sys.path.insert(0, SHIM)
            monkeypatch.setenv("STACK_FAKE_METAL", "1")
        else:
            monkeypatch.delenv("STACK_FAKE_METAL", raising=False)
        if cupy:
            sys.path.insert(0, CUPY_SHIM)
        monkeypatch.setenv("STACK_BACKEND", mode)
        monkeypatch.delenv("STACK_GPU_STRICT", raising=False)
        monkeypatch.delenv("FAKE_METAL_DEVICES", raising=False)
        monkeypatch.delenv("FAKE_METAL_MEM_LIMIT_MB", raising=False)
        monkeypatch.delenv("FAKE_CUPY_DEVICES", raising=False)
        gpu.reset()
        if metal:
            import mlx.core as mx
            mx._fake.reset()
        return gpu

    yield use
    for key in [k for k in sys.modules if k == "mlx" or k.startswith("mlx.") or k == "cupy"
                or k.startswith(("cupy.", "cupyx"))]:
        del sys.modules[key]
    sys.modules.update(saved_mods)
    sys.path[:] = saved_path
    gpu.reset()


def _affine(deg: float, scale: float, shift: tuple[float, float]) -> Transform:
    th = np.radians(deg)
    rot = scale * np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
    return Transform(np.column_stack([rot, shift]), 8, 0.1)


# ---------------------------------------------------------------------------------------------------------------
# selection: cuda, then metal, then cpu
# ---------------------------------------------------------------------------------------------------------------
def test_metal_without_mlx_fails_at_startup(backend, caplog):
    backend("metal", metal=False)
    with caplog.at_level(logging.WARNING, logger="starparty.engine.gpu"):
        with pytest.raises(gpu.GpuUnavailable, match="STACK_BACKEND=metal but MLX not available"):
            gpu.startup_check()
    assert gpu.backend_name() == "cpu"
    assert gpu.reason().startswith("MLX not available")
    assert any("STACK_BACKEND=metal" in rec.message for rec in caplog.records)


def test_metal_without_a_device_fails_at_startup(backend):
    backend("metal")
    os.environ["FAKE_METAL_DEVICES"] = "0"
    gpu.reset()
    with pytest.raises(gpu.GpuUnavailable, match="no Metal device"):
        gpu.startup_check()
    assert gpu.backend_name() == "cpu" and gpu.reason() == "no Metal device"


def test_startup_log_names_metal_mlx_and_the_device(backend, caplog):
    backend("metal")
    with caplog.at_level(logging.INFO, logger="starparty.engine.gpu"):
        gpu.reset()
        assert gpu.startup_check() == "metal"
    assert any("metal" in rec.message and "mlx" in rec.message and "FakeMetal" in rec.message
               for rec in caplog.records)


def test_cpu_mode_never_imports_mlx(backend):
    backend("cpu", metal=True)
    assert gpu.get_metal() is None and gpu.backend_name() == "cpu" and gpu.startup_check() == "cpu"
    raw = np.arange(40 * 30, dtype=np.float32).reshape(40, 30)
    debayer(raw, "RGGB")
    assert gpu.stats()["gpu_calls"] == 0


def test_auto_without_cuda_or_metal_keeps_the_cuda_reason(backend):
    backend("auto", metal=False, cupy=False)
    assert gpu.backend_name() == "cpu" and gpu.startup_check() == "cpu"
    assert "CuPy not available" in gpu.reason()
    assert "MLX" not in gpu.reason()


def test_auto_prefers_cuda_over_metal(backend):
    backend("auto", metal=True, cupy=True)
    assert gpu.backend_name() == "cuda" and gpu.startup_check() == "cuda"
    assert gpu.get_cupy() is not None and gpu.get_metal() is None


def test_auto_uses_metal_when_cuda_is_missing(backend):
    backend("auto", metal=True, cupy=False)
    assert gpu.requested_mode() == "auto"
    assert gpu.get_cupy() is None
    assert gpu.backend_name() == "metal" and gpu.startup_check() == "metal"
    assert gpu.reason() == "ok"


def test_auto_uses_metal_when_cuda_has_no_device(backend, monkeypatch):
    backend("auto", metal=True, cupy=True)
    monkeypatch.setenv("FAKE_CUPY_DEVICES", "0")
    gpu.reset()
    assert gpu.backend_name() == "metal"
    assert "no CUDA device" not in gpu.reason() or gpu.reason() == "ok"
    assert gpu.reason() == "ok"


def test_explicit_band_rows_stay_on_the_cpu(backend):
    backend("metal")
    raw = np.random.default_rng(1).uniform(100, 4000, (80, 70)).astype(np.float32)
    got = debayer(raw, "RGGB", band_rows=16)
    assert gpu.stats()["gpu_calls"] == 0
    cpu = debayer(raw, "BGGR", band_rows=16)
    assert cpu.shape == got.shape


def test_sixteen_gigabytes_runs_one_stack():
    assert recommended_max_concurrent_stacks(None) == 1
    assert recommended_max_concurrent_stacks(16 * 1024 ** 3) == 1
    assert recommended_max_concurrent_stacks(16 * 1000 ** 3) == 1
    assert recommended_max_concurrent_stacks(32 * 1024 ** 3) == 2


# ---------------------------------------------------------------------------------------------------------------
# float32 parity vs CPU
# ---------------------------------------------------------------------------------------------------------------
def test_debayer_warp_and_integrate_match_cpu(backend):
    backend("cpu", metal=False)
    rng = np.random.default_rng(7)
    raw = rng.uniform(100, 4000, (96, 80)).astype(np.float32)
    raw[4, 6] = np.nan
    cpu_debayer = {pat: debayer(raw, pat) for pat in ("RGGB", "BGGR", "GRBG", "GBRG")}
    color = cpu_debayer["RGGB"]
    transforms = {
        "translation": _affine(0.0, 1.0, (3.25, -2.5)),
        "rotation": _affine(12.0, 1.0, (4.0, -6.0)),
        "scale": _affine(8.0, 1.15, (-3.2, 2.4)),
    }
    cpu_warp = {}
    for name, transform in transforms.items():
        cpu_warp[f"{name}-3"] = warp(color, transform, (90, 76), order=3)
        cpu_warp[f"{name}-1"] = warp(color[..., 1], transform, (90, 76), order=1)
    frames = [color + rng.normal(0, 25, color.shape).astype(np.float32) for _ in range(6)]
    frames[2][30:40, 10:50] += 8000.0
    frames[4][:, :8] = np.nan
    weights = [1.0, 2.0, 0.5, 1.0, 1.5, 1.0]
    cpu_int = {}
    for rejection in ("sigma", "winsorized", "none"):
        cpu_int[rejection] = integrate(frames, weights, IntegrationParams(rejection=rejection, chunk_mb=1))

    backend("metal")
    import mlx.core as mx
    report = {}
    for pat, ref in cpu_debayer.items():
        report[f"debayer-{pat}"] = _assert_close(debayer(raw, pat), ref, pat)
    for name, ref in cpu_warp.items():
        order = int(name.rsplit("-", 1)[1])
        image = color if order == 3 else color[..., 1]
        transform = transforms[name.rsplit("-", 1)[0]]
        got = warp(image, transform, ref.shape[:2], order=order)
        report[f"warp-{name}"] = _assert_close(got, ref, name)
        assert np.array_equal(np.isnan(got), np.isnan(ref)), name
    for rejection, ref in cpu_int.items():
        got = integrate(frames, weights, IntegrationParams(rejection=rejection, chunk_mb=1))
        report[f"integrate-{rejection}"] = _assert_close(got.image, ref.image, rejection)
        assert np.array_equal(got.coverage, ref.coverage), rejection
        assert np.max(np.abs(np.asarray(got.rejected_fraction) - np.asarray(ref.rejected_fraction))) <= 0.02
    assert gpu.stats()["fallbacks"] == 0
    assert mx._fake.calls.get("debayer", 0) > 0
    assert mx._fake.calls.get("warp", 0) > 0
    assert mx._fake.calls.get("integrate", 0) > 0
    assert mx._fake.calls.get("sort", 0) > 0
    print("METAL_PARITY " + json.dumps(report))


def test_session_stack_matches_cpu(backend, tmp_path, monkeypatch):
    """A full StackSession (debayer, stars, warp, integrate) under STACK_BACKEND=metal."""
    rig = synth.Rig(name="metal-smoke", width=160, height=120, seed=4, hot_fraction=0.0, vignetting=0.0,
                    amp_glow=0.0)
    sky = synth.make_sky(seed=4, n_stars=80, extent_arcsec=400)
    paths = []
    rng = np.random.default_rng(4)
    for i in range(3):
        dither = tuple(rng.uniform(-6, 6, 2))
        data = synth.make_light(sky, rig, exptime=30.0, dither=dither, index=i)
        paths.append(synth.write_asiair_fits(tmp_path / f"light_{i}.fits", data, rig, exptime=30.0, sky=sky, index=i))

    def run(mode: str) -> np.ndarray:
        backend(mode, metal=(mode == "metal"))
        if mode == "metal":
            monkeypatch.setenv("STACK_GPU_STRICT", "1")
        root = tmp_path / mode
        session = StackSession.create(root, name=f"metal parity {mode}")
        session.join("tester", "Tester", host=True)
        for path in paths:
            rec = session.add_sub("tester", path)
            assert rec["status"] == "accepted", rec.get("reason")
        return np.load(root / "outputs" / "master_linear.npy")

    cpu = run("cpu")
    metal = run("metal")
    _assert_close(metal, cpu, "session")
    assert gpu.stats()["fallbacks"] == 0 and gpu.stats()["gpu_calls"] > 0


# ---------------------------------------------------------------------------------------------------------------
# fallback, strict, OOM, preemption, band memory
# ---------------------------------------------------------------------------------------------------------------
def test_metal_error_falls_back_to_cpu(backend, caplog):
    backend("metal")
    import mlx.core as mx
    raw = np.random.default_rng(2).uniform(0, 1000, (48, 40)).astype(np.float32)
    rgb = debayer(raw, "RGGB")
    transform = _affine(3.0, 1.02, (1.5, -1.0))
    # band_rows forces the CPU warp of this same (Metal-debayered) frame. 48 rows is one 256-row band.
    cpu = warp(rgb, transform, (48, 40), band_rows=256)
    assert gpu.stats()["gpu_calls"] == 1  # debayer only
    mx._fake.fail_on = "warp"
    with caplog.at_level(logging.WARNING, logger="starparty.engine.gpu"):
        got = warp(rgb, transform, (48, 40))
    np.testing.assert_array_equal(np.nan_to_num(got, nan=0.0), np.nan_to_num(cpu, nan=0.0))
    assert gpu.stats()["fallbacks"] >= 1
    assert any("GPU warp failed" in rec.message and "redoing it on the CPU" in rec.message for rec in caplog.records)


def test_strict_metal_raises(backend, monkeypatch):
    backend("metal")
    monkeypatch.setenv("STACK_GPU_STRICT", "1")
    import mlx.core as mx
    mx._fake.fail_on = "debayer"
    with pytest.raises(RuntimeError, match="fake Metal failure in debayer"):
        debayer(np.ones((32, 32), np.float32), "RGGB")
    assert gpu.stats()["fallbacks"] == 0


def test_nonfinite_metal_output_is_redone_on_the_cpu(backend, caplog):
    backend("metal")
    import mlx.core as mx
    mx._fake.nan_on = "integrate"
    frames = [np.full((24, 20, 3), float(i + 1), np.float32) for i in range(4)]
    with caplog.at_level(logging.WARNING, logger="starparty.engine.gpu"):
        got = integrate(frames, [1, 1, 1, 1], IntegrationParams(rejection="sigma", chunk_mb=1))
    assert np.allclose(got.image, 2.5)
    assert gpu.stats()["fallbacks"] >= 1 and "GpuResultError" in gpu.stats()["last_error"]
    assert any("GPU integrate failed" in rec.message for rec in caplog.records)


def test_out_of_memory_falls_back_and_is_recognised(backend, monkeypatch):
    backend("metal")
    monkeypatch.setenv("FAKE_METAL_MEM_LIMIT_MB", "0.02")
    gpu.reset()
    import mlx.core as mx
    mx._fake.reset()
    frames = [np.full((64, 48, 3), float(i), np.float32) for i in range(5)]
    got = integrate(frames, [1] * 5, IntegrationParams(rejection="none"))
    assert gpu.stats()["fallbacks"] == 1 and "out of memory" in gpu.stats()["last_error"].lower()
    assert np.allclose(got.image, 2.0)
    monkeypatch.setenv("STACK_GPU_STRICT", "1")
    gpu.reset()
    mx._fake.reset()
    with pytest.raises(MemoryError) as exc:
        integrate(frames, [1] * 5, IntegrationParams(rejection="none"))
    assert gpu.is_oom(exc.value) and gpu_metal_is_oom(exc.value)


def gpu_metal_is_oom(exc):
    from app.engine.gpu_metal import is_oom
    return is_oom(exc)


def test_preempted_is_not_swallowed(backend):
    backend("metal")
    frames = [np.zeros((600, 32, 3), np.float32) for _ in range(4)]
    with preemptible(lambda: True), pytest.raises(Preempted):
        integrate(frames, [1] * 4, IntegrationParams(chunk_mb=1, rejection="none"))
    assert gpu.stats()["fallbacks"] == 0


def test_warp_and_integrate_stay_band_bounded(backend):
    """Peak shim bytes stay under a full-frame float64 coefficient buffer and a full integrate cube."""
    backend("metal")
    import mlx.core as mx
    rng = np.random.default_rng(0)
    height, width = 1024, 256
    image = rng.normal(100, 5, (height, width, 3)).astype(np.float32)
    mx._fake.reset()
    warp(image, _affine(1.5, 1.01, (2.0, -1.0)), (height, width))
    peak = mx.metal.get_peak_memory()
    float64_rgb = 3 * height * width * 8
    assert height * width * 4 <= peak < float64_rgb, peak
    mx._fake.reset()
    frames_h, frames_w, n = 480, 64, 4
    frames = [rng.normal(0, 1, (frames_h, frames_w, 3)).astype(np.float32) for _ in range(n)]
    integrate(frames, [1] * n, IntegrationParams(rejection="none", chunk_mb=1))
    peak_i = mx.metal.get_peak_memory()
    full_cube = n * frames_h * frames_w * 3 * 4
    assert 0 < peak_i < full_cube, (peak_i, full_cube)
