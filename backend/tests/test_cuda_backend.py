"""Optional CUDA backend (engine/gpu.py): selection, CPU byte-identity, GPU-vs-CPU parity, fallback.

The box has no GPU: the CUDA branches run on tests/fake_cupy (a strict numpy-backed CuPy). When a real CuPy with a
CUDA device is importable, the parity test uses it instead and checks the stated tolerance for real.
"""

from __future__ import annotations

import hashlib
import importlib
import logging
import math
import os
import sys

import numpy as np
import pytest

from app.engine import gpu, synth
from app.engine.align import Transform, find_transform, warp
from app.engine.debayer import debayer
from app.engine.integrate import IntegrationParams, compute_normalization, integrate, robust_stats
from app.engine.preempt import Preempted, preemptible
from app.engine.stars import detect_stars, luminance

SHIM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_cupy")

# Parity tolerance for a real GPU (float32 spline prefilter and reduction order differ from scipy/numpy).
TOL_TRANSFORM_PX = 0.05  # frame corners land within this many pixels
TOL_PSNR_DB = 60.0  # over the CPU stack's data range
TOL_MAX_ABS_REL = 0.01  # max |GPU - CPU| / range
TOL_CLOSE_REL, TOL_CLOSE_FRAC = 1e-4, 0.999  # >= 99.9 % of pixels within 1e-4 of the range

# sha256 of the CPU outputs of _golden_outputs() computed on the live engine 0cede70 (before this change). The CPU
# path must stay byte-identical: STACK_BACKEND=cpu, and auto without CuPy (the live server).
GOLDEN = {}  # filled in below


def _real_cupy_available() -> bool:
    saved = {k: v for k, v in sys.modules.items() if k == "cupy" or k.startswith(("cupy.", "cupyx"))}
    try:
        import cupy  # noqa: F401
        return not getattr(cupy, "FAKE", False) and cupy.cuda.runtime.getDeviceCount() > 0
    except Exception:
        return False
    finally:
        for k in [k for k in sys.modules if k == "cupy" or k.startswith(("cupy.", "cupyx"))]:
            if k not in saved:
                del sys.modules[k]


@pytest.fixture(autouse=True)
def _no_env_leak():
    """QA 90334e1 P3-7: tests used to set STACK_GPU_STRICT straight into os.environ, leaking into later test files."""
    before = {k: os.environ.get(k) for k in ("STACK_BACKEND", "STACK_GPU_STRICT")}
    yield
    after = {k: os.environ.get(k) for k in before}
    assert after == before, f"test leaked env: {before} -> {after}"


@pytest.fixture
def backend(monkeypatch):
    """Select a backend for one test, then restore sys.modules / sys.path / the probe cache."""
    saved_mods = {k: v for k, v in sys.modules.items() if k == "cupy" or k.startswith(("cupy.", "cupyx"))}
    saved_path = list(sys.path)

    def use(mode: str, fake: bool | None = None):
        for k in [k for k in sys.modules if k == "cupy" or k.startswith(("cupy.", "cupyx"))]:
            del sys.modules[k]
        if fake is None:
            fake = not _real_cupy_available()
        if fake:
            sys.path.insert(0, SHIM)
        else:
            sys.path[:] = [p for p in sys.path if os.path.abspath(p) != SHIM]
        monkeypatch.setenv("STACK_BACKEND", mode)
        monkeypatch.delenv("STACK_GPU_STRICT", raising=False)
        gpu.reset()
        if mode != "cpu" and fake:
            import cupy
            cupy._fake.reset()
        return gpu

    yield use
    for k in [k for k in sys.modules if k == "cupy" or k.startswith(("cupy.", "cupyx"))]:
        del sys.modules[k]
    sys.modules.update(saved_mods)
    sys.path[:] = saved_path
    gpu.reset()


def _no_cupy(monkeypatch):
    """CuPy not installed (the live server)."""
    for k in [k for k in sys.modules if k == "cupy" or k.startswith(("cupy.", "cupyx"))]:
        monkeypatch.delitem(sys.modules, k)
    monkeypatch.setitem(sys.modules, "cupy", None)  # import cupy -> ImportError
    gpu.reset()


# ---------------------------------------------------------------------------------------------------------------
# golden CPU outputs (byte identity with 0cede70)
# ---------------------------------------------------------------------------------------------------------------
def _golden_outputs() -> dict:
    rng = np.random.default_rng(20261127)
    raw = rng.uniform(100, 4000, (203, 157)).astype(np.float32)
    raw[17, 33] = np.nan
    out = {"debayer": debayer(raw, "RGGB"), "debayer_gbrg_banded": debayer(raw, "GBRG", band_rows=40)}
    rgb = out["debayer"]
    t = Transform(np.array([[0.9993, -0.0371, 4.37], [0.0371, 0.9993, -3.11]]), 0, 0.0)
    out["warp3"] = warp(rgb, t, (190, 150))
    out["warp1_mono"] = warp(rgb[..., 1], t, (190, 150), order=1)
    frames = [rgb + rng.normal(0, 30, rgb.shape).astype(np.float32) for _ in range(7)]
    frames[3][50:60, 20:90] += 9000.0
    frames[5][:, :12] = np.nan
    for rej in ("winsorized", "sigma", "none"):
        res = integrate(frames, [1.0, 2.0, 0.5, 1.0, 1.0, 1.5, 1.0], IntegrationParams(rejection=rej, chunk_mb=1))
        out[f"integrate_{rej}"] = res.image
        out[f"coverage_{rej}"] = res.coverage
        out[f"rejected_{rej}"] = np.asarray(res.rejected_fraction)
    return {k: hashlib.sha256(np.ascontiguousarray(v).tobytes()).hexdigest() for k, v in out.items()}


GOLDEN.update({
    "debayer": "7e17091e569492cc6663f3203c5662db4ad8f99182f3dd8e652e175571eb8951",
    "debayer_gbrg_banded": "f7c5d2c9a0dabc2cf07341fd2f6437cf8e41c0f441f46d76108cb62d26fa780b",
    "warp3": "5d9890539c23d2a2109d0978be296aa09e5a389cc68584c5cb087e1c7bde4ef0",
    "warp1_mono": "6e0423403ad2103e1ca16275309b90742119cc6e413d911979cbdd27d768ff81",
    "integrate_winsorized": "6d89c82c2d87e94084523e912ffa730d735cdcdf35a4c2a14afb441cba93da29",
    "coverage_winsorized": "45a8e261b513fa3ca1a585ca958b08d83c9880490c98a1c54ab359d1cc02cbc5",
    "rejected_winsorized": "df2be5cbf17b8a4996e759905d0335fc0f5d7d7f9184ba5b3afbc4a05066df78",
    "integrate_sigma": "235b011fdb0cb439e4d2239cc7d83926f6ce91051d3f5165cb2301f6355809da",
    "coverage_sigma": "45a8e261b513fa3ca1a585ca958b08d83c9880490c98a1c54ab359d1cc02cbc5",
    "rejected_sigma": "a0b7cc83a0354df1e6b39903d8e31c80af47a50ff19cc4fe7af1fdc7cd1daf7d",
    "integrate_none": "2b5fcc7a56bc4a0563515cb2961e07e9efb8eb310f9e946d8f2ab3d1e7e012f5",
    "coverage_none": "45a8e261b513fa3ca1a585ca958b08d83c9880490c98a1c54ab359d1cc02cbc5",
    "rejected_none": "d4817aa5497628e7c77e6b606107042bbba3130888c5f47a375e6179be789fbb",
})


def test_cpu_backend_is_byte_identical_to_0cede70(backend):
    backend("cpu")
    assert _golden_outputs() == GOLDEN


def test_default_is_cpu_even_with_cupy_and_a_device(backend, monkeypatch):
    """QA P2-5: the GPU path is opt-in until it is verified on real hardware."""
    backend("cpu", fake=True)  # shim importable, a "device" present
    monkeypatch.delenv("STACK_BACKEND")
    assert gpu.requested_mode() == "cpu"
    assert gpu.get_cupy() is None and gpu.backend_name() == "cpu" and gpu.startup_check() == "cpu"
    assert _golden_outputs() == GOLDEN
    assert gpu.stats()["gpu_calls"] == 0
    assert "cupy" not in sys.modules or sys.modules["cupy"] is None


def test_auto_without_cupy_is_cpu_and_byte_identical(monkeypatch):
    monkeypatch.setenv("STACK_BACKEND", "auto")
    _no_cupy(monkeypatch)
    try:
        assert gpu.requested_mode() == "auto"
        assert gpu.get_cupy() is None and gpu.backend_name() == "cpu"
        assert "CuPy not available" in gpu.reason()
        assert _golden_outputs() == GOLDEN
        assert gpu.stats()["gpu_calls"] == 0
    finally:
        gpu.reset()


def test_cuda_requested_without_cupy_fails_at_startup(monkeypatch, caplog):
    """QA P3-3: STACK_BACKEND=cuda on a machine without CUDA must not quietly stack on the CPU."""
    monkeypatch.setenv("STACK_BACKEND", "cuda")
    _no_cupy(monkeypatch)
    try:
        with caplog.at_level(logging.WARNING, logger="starparty.engine.gpu"):
            with pytest.raises(gpu.GpuUnavailable, match="STACK_BACKEND=cuda but CuPy not available"):
                gpu.startup_check()
        assert any("STACK_BACKEND=cuda" in r.message for r in caplog.records)
        with pytest.raises(gpu.GpuUnavailable):
            debayer(np.ones((40, 40), np.float32), "RGGB")
        assert gpu.backend_name() == "cpu" and "CuPy not available" in gpu.reason()  # status calls don't raise
    finally:
        gpu.reset()


def test_cuda_without_a_device_fails_at_startup(backend, monkeypatch):
    backend("cuda", fake=True)
    monkeypatch.setenv("FAKE_CUPY_DEVICES", "0")
    gpu.reset()
    with pytest.raises(gpu.GpuUnavailable, match="no CUDA device"):
        gpu.startup_check()


def test_api_and_worker_startup_call_the_check():
    # parsed, not imported: importing app.main here would set up app logging early and disturb later tests
    import ast
    from pathlib import Path
    app_dir = Path(__file__).resolve().parent.parent / "app"
    for fname, func in (("main.py", "startup"), ("worker.py", "main")):
        src = (app_dir / fname).read_text()
        fn = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                  and n.name == func)
        assert "gpu.startup_check()" in ast.get_source_segment(src, fn), fname


def test_cpu_mode_never_touches_cupy(backend):
    backend("cpu", fake=True)
    assert gpu.get_cupy() is None
    _golden_outputs()
    assert "cupy" not in sys.modules or sys.modules["cupy"] is None


def test_bad_mode_means_cpu(backend, monkeypatch, caplog):
    backend("auto", fake=True)
    monkeypatch.setenv("STACK_BACKEND", "gpu-please")
    with caplog.at_level(logging.WARNING, logger="starparty.engine.gpu"):
        assert gpu.requested_mode() == "cpu"
    assert any("gpu-please" in r.message for r in caplog.records)


def test_no_device_means_cpu(backend, monkeypatch):
    backend("auto", fake=True)
    monkeypatch.setenv("FAKE_CUPY_DEVICES", "0")
    gpu.reset()
    assert gpu.get_cupy() is None and gpu.reason() == "no CUDA device"


# ---------------------------------------------------------------------------------------------------------------
# GPU branch on the shim (or a real GPU)
# ---------------------------------------------------------------------------------------------------------------
def test_gpu_branch_runs_each_heavy_step_on_the_device(backend, monkeypatch):
    backend("cuda", fake=True)
    monkeypatch.setenv("STACK_GPU_STRICT", "1")  # a host/device mix-up raises instead of silently falling back
    import cupy
    got = _golden_outputs()
    calls = cupy._fake.calls
    assert calls["convolve"] > 0 and calls["affine_transform"] > 0 and calls["spline_filter1d"] > 0
    assert calls["sort"] > 0 and calls["nanstd"] > 0  # integration (winsorized clip) ran on the device
    assert gpu.stats()["fallbacks"] == 0
    # on the numpy shim the GPU branch is exact; band_rows given explicitly stays on the CPU path
    assert got == GOLDEN


def _psnr(a, b):
    both = np.isfinite(a) & np.isfinite(b)
    av, bv = a[both].astype(np.float64), b[both].astype(np.float64)
    rng = float(av.max() - av.min()) or 1.0
    d = np.abs(av - bv)
    rmse = float(np.sqrt(np.mean(d ** 2)))
    return (math.inf if rmse == 0 else 20 * math.log10(rng / rmse)), float(d.max() / rng), \
        float((d <= TOL_CLOSE_REL * rng).mean()), float((np.isfinite(a) == np.isfinite(b)).mean())


def _stack_party(n=6):
    """A small but complete stack: synthetic RGGB lights -> debayer -> stars -> align -> warp -> normalize -> integrate."""
    sky = synth.make_sky(seed=5, n_stars=500, extent_arcsec=1100)
    rig = synth.Rig(width=420, height=320, seed=9)
    rng = np.random.default_rng(4)
    ref = None
    aligned, weights, transforms = [], [], []
    for i in range(n):
        raw = synth.make_light(sky, rig, dither=tuple(rng.uniform(-14, 14, 2)), index=i, satellite=(i == 2))
        rgb = debayer(raw, "RGGB")
        st = detect_stars(luminance(rgb))
        if ref is None:
            ref = {"xy": st.xy(), "shape": rgb.shape[:2]}
            ref["loc"], ref["scale"] = robust_stats(rgb)
            t = Transform.identity()
            al = rgb
        else:
            t = find_transform(st.xy(), ref["xy"])
            al = warp(rgb, t, ref["shape"])
        norm = compute_normalization(al, ref["loc"], ref["scale"])
        aligned.append(norm.apply(al))
        weights.append(1.0 / norm.noise ** 2)
        transforms.append(t.matrix.copy())
    res = integrate(aligned, weights, IntegrationParams())
    return res, transforms, ref["shape"]


def _corners(m, h, w):
    pts = np.array([[0, 0], [w - 1, 0], [0, h - 1], [w - 1, h - 1]], float)
    return pts @ m[:, :2].T + m[:, 2]


def test_gpu_stack_matches_cpu_within_tolerance(backend, monkeypatch):
    backend("cpu")
    cpu_res, cpu_t, shape = _stack_party()
    g = backend("cuda")  # real CuPy when a CUDA device is present, else the shim
    monkeypatch.setenv("STACK_GPU_STRICT", "1")
    assert g.get_cupy() is not None
    gpu_res, gpu_t, _ = _stack_party()
    assert g.stats()["fallbacks"] == 0 and g.stats()["gpu_calls"] == 6 + 5 + 1  # debayer x6, warp x5, integrate
    h, w = shape
    tmax = max(float(np.max(np.hypot(*(_corners(a, h, w) - _corners(b, h, w)).T))) for a, b in zip(cpu_t, gpu_t))
    psnr, max_rel, close, nan_agree = _psnr(cpu_res.image, gpu_res.image)
    assert tmax <= TOL_TRANSFORM_PX
    assert psnr >= TOL_PSNR_DB and max_rel <= TOL_MAX_ABS_REL and close >= TOL_CLOSE_FRAC and nan_agree >= 0.9999
    assert np.abs(np.asarray(cpu_res.rejected_fraction) - np.asarray(gpu_res.rejected_fraction)).max() <= 0.01
    if getattr(sys.modules.get("cupy"), "FAKE", False):  # numpy shim: exactly the CPU result
        assert tmax == 0.0 and np.array_equal(cpu_res.image, gpu_res.image, equal_nan=True)
        assert np.array_equal(cpu_res.coverage, gpu_res.coverage)


# ---------------------------------------------------------------------------------------------------------------
# fallback, strict mode, out of memory, preemption
# ---------------------------------------------------------------------------------------------------------------
def test_gpu_error_falls_back_to_cpu_with_a_log(backend, caplog):
    backend("cuda", fake=True)
    import cupy
    cupy._fake.fail_on = "affine_transform"
    with caplog.at_level(logging.WARNING, logger="starparty.engine.gpu"):
        got = _golden_outputs()
    assert got == GOLDEN  # the CPU redo gives the CPU bytes
    assert gpu.stats()["fallbacks"] == 2  # warp3 + warp1_mono
    assert any("GPU warp failed" in r.message and "redoing it on the CPU" in r.message for r in caplog.records)


def test_strict_mode_raises_instead(backend, monkeypatch):
    backend("cuda", fake=True)
    monkeypatch.setenv("STACK_GPU_STRICT", "1")
    import cupy
    cupy._fake.fail_on = "convolve"
    with pytest.raises(RuntimeError, match="fake CUDA failure"):
        debayer(np.ones((40, 40), np.float32), "RGGB")


def test_out_of_memory_falls_back_and_is_recognised(backend, monkeypatch):
    backend("cuda", fake=True)
    monkeypatch.setenv("FAKE_CUPY_MEM_LIMIT_MB", "0.05")
    frames = [np.full((64, 48, 3), float(i), np.float32) for i in range(5)]
    res = integrate(frames, [1] * 5)  # OOM on the device -> CPU
    assert gpu.stats()["fallbacks"] == 1 and "Out of memory" in gpu.stats()["last_error"]
    assert np.allclose(res.image, 2.0)
    monkeypatch.setenv("STACK_GPU_STRICT", "1")
    with pytest.raises(MemoryError) as ei:
        integrate(frames, [1] * 5)
    assert gpu.is_oom(ei.value)


def test_preempted_is_not_swallowed_by_the_fallback(backend):
    backend("cuda", fake=True)
    frames = [np.zeros((600, 40, 3), np.float32) for _ in range(4)]
    with preemptible(lambda: True), pytest.raises(Preempted):
        integrate(frames, [1] * 4, IntegrationParams(chunk_mb=1))
    assert gpu.stats()["fallbacks"] == 0


# ---------------------------------------------------------------------------------------------------------------
# QA 90334e1 P3-1 / P3-2 / P3-7: bad GPU output, float64 prefilter, stats lock
# ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("poison, step, n", [("convolve", "debayer", 2),
                                             ("affine_transform", "warp", 2),
                                             ("ndarray.sum", "integrate", 3),
                                             ("sort", "integrate", 3),  # QA e6ff72b N4: median / center
                                             ("nanstd", "integrate", 3)])  # winsorized sigma
def test_non_finite_gpu_output_is_rejected_and_redone_on_the_cpu(backend, caplog, poison, step, n):
    """NaNs where the coverage says there is data (a silent GPU / driver fault) must not reach the stack."""
    backend("cuda", fake=True)
    import cupy
    cupy._fake.nan_on = poison
    with caplog.at_level(logging.WARNING, logger="starparty.engine.gpu"):
        got = _golden_outputs()
    assert got == GOLDEN  # the CPU redo gives the CPU bytes
    assert gpu.stats()["fallbacks"] >= 1 and "GpuResultError" in gpu.stats()["last_error"]
    assert any(f"GPU {step} failed (GpuResultError" in r.message for r in caplog.records)


def test_expected_nans_are_not_flagged(backend):
    """NaN inputs (and pixels nobody covers) give NaN outputs on purpose; that is not a GPU fault."""
    backend("cuda", fake=True)
    got = _golden_outputs()  # contains a NaN input pixel, a NaN column and uncovered warp borders
    assert got == GOLDEN and gpu.stats()["fallbacks"] == 0


def test_spline_prefilter_runs_in_float64_on_the_gpu(backend, monkeypatch):
    backend("cuda", fake=True)
    import cupyx.scipy.ndimage as cnd
    seen = []
    orig = cnd.spline_filter1d

    def spy(x, order=3, axis=-1, output=None, mode="mirror"):
        seen.append(output)
        return orig(x, order, axis=axis, output=output, mode=mode)
    monkeypatch.setattr(cnd, "spline_filter1d", spy)
    monkeypatch.setattr(cnd, "spline_filter", lambda *a, **k: pytest.fail("float32 spline_filter used"))
    rgb = np.random.default_rng(1).uniform(0, 1000, (60, 50, 3)).astype(np.float32)
    t = Transform(np.array([[0.9993, -0.0371, 4.37], [0.0371, 0.9993, -3.11]]), 0, 0.0)
    out = warp(rgb, t, (60, 50))
    assert seen and all(np.dtype(o) == np.float64 for o in seen)
    assert gpu.stats()["fallbacks"] == 0 and out.dtype == np.float32


def test_stats_counter_is_locked(backend, monkeypatch):
    backend("cuda", fake=True)
    held = []

    class SpyLock:
        def __init__(self):
            self.inner, self.depth = __import__("threading").Lock(), 0

        def __enter__(self):
            self.inner.acquire()
            self.depth += 1

        def __exit__(self, *a):
            self.depth -= 1
            self.inner.release()
    lock = SpyLock()
    monkeypatch.setattr(gpu, "_stats_lock", lock)
    real_stats = gpu._stats

    class Watched(dict):
        def __setitem__(self, k, v):
            held.append(lock.depth > 0)
            super().__setitem__(k, v)
    monkeypatch.setattr(gpu, "_stats", Watched(real_stats))
    gpu.run("x", lambda cp, cnd: 1, lambda: 2)
    gpu.run("y", lambda cp, cnd: 1 / 0, lambda: 2)
    assert held and all(held)
    assert gpu.stats()["gpu_calls"] == 2 and gpu.stats()["fallbacks"] == 1


if __name__ == "__main__":  # print the golden hashes (run on the commit whose CPU bytes are the reference)
    for k, v in _golden_outputs().items():
        print(f'    "{k}": "{v}",')
