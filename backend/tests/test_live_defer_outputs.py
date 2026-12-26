"""A live party folds each sub into the running accumulator and publishes only the preview."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import numpy as np

from app.engine.live_accumulator import accumulated_ids, fold_frame, mean_image
from app.engine.outputs import write_npy_atomic
from app.engine.session import StackSession


def _record(stack, sid, frame, weight=1.0):
    write_npy_atomic(stack.root / "cache" / f"{sid}.npy", frame)
    with stack._locked():
        stack.m["subs"][sid] = {
            "id": sid, "member": "a", "status": "accepted", "rig": "rig",
            "channel": "color", "header": {"exptime": 30}, "weight": weight,
            "noise_ref_units": 2.0, "overlap": 1.0, "star_ratio": 1.0,
        }
        if stack.m["reference"] is None:
            stack.m["reference"] = {"sub": sid, "channel": "color", "shape": list(frame.shape[:2])}


def test_each_sub_publishes_a_preview_and_defers_the_full_master(tmp_path):
    stack = StackSession.create(tmp_path, live={"defer_full_outputs": True, "write_outputs": True})
    stack.join("a")
    rng = np.random.default_rng(4)
    frames = [rng.normal(20, 1, (32, 36, 3)).astype(np.float32) for _ in range(3)]
    for i, frame in enumerate(frames):
        _record(stack, str(i), frame, weight=1.0 + i)
        assert stack.integrate_after(str(i))["mode"] in {"exact", "running-fold", "running-rebuild", "party-accumulator"}
        assert (tmp_path / "outputs" / "preview.png").exists()
        assert not (tmp_path / "outputs" / "master.fits").exists()
        assert not (tmp_path / "outputs" / "master_stretched.tif").exists()
        assert not (tmp_path / "outputs" / "master_stretched_16bit.png").exists()
        assert accumulated_ids(tmp_path / "cache", "color") == [str(n) for n in range(i + 1)]
    assert fold_frame(tmp_path / "cache", "color", "1", frames[1], 2.0) == "kept"
    mean = mean_image(tmp_path / "cache", "color")
    weights = [1.0, 2.0, 3.0]
    expected = sum(frame * weight for frame, weight in zip(frames, weights)) / sum(weights)
    np.testing.assert_allclose(mean, expected, rtol=1e-5, atol=1e-5)
    stack.integrate()
    assert (tmp_path / "outputs" / "master.fits").exists()
    assert (tmp_path / "outputs" / "master_stretched.tif").exists()
    assert (tmp_path / "outputs" / "master_stretched_16bit.png").exists()


def test_cuda_backend_folds_on_the_device(tmp_path, monkeypatch):
    monkeypatch.setenv("STACK_BACKEND", "cuda")
    fake = Path(__file__).resolve().parent / "fake_cupy"
    sys.path.insert(0, str(fake))
    from app.engine import gpu

    gpu.reset()
    try:
        for name in list(sys.modules):
            if name == "cupy" or name.startswith("cupy.") or name.startswith("cupyx"):
                del sys.modules[name]
        frame = np.full((8, 6, 3), 4, dtype=np.float32)
        assert fold_frame(tmp_path, "color", "only", frame, 1.0) == "added"
        import cupy
        assert cupy._fake.calls["asarray"] >= 1  # type: ignore[attr-defined]
        np.testing.assert_allclose(mean_image(tmp_path, "color"), frame)
    finally:
        monkeypatch.delenv("STACK_BACKEND", raising=False)
        gpu.reset()
        os.environ.pop("STACK_BACKEND", None)


def test_end_of_night_matches_independent_restack(tmp_path, monkeypatch):
    from astropy.io import fits
    from app import engine_routes
    from app.engine.live_accumulator import publish_deferred_masters

    monkeypatch.setattr(engine_routes, "stacks_root", lambda: tmp_path)
    live, full = [
        StackSession.create(tmp_path / name, live={"defer_full_outputs": defer, "write_outputs": True})
        for name, defer in [("abcdef", True), ("fedcba", False)]
    ]
    for stack in (live, full):
        stack.join("a")
        with stack._locked():
            stack.m["party_id"] = 17
    rng = np.random.default_rng(42)
    for i in range(5):
        frame = rng.normal(30, 2, (48, 64, 3)).astype(np.float32)
        frame[i, i] += 500
        for stack in (live, full):
            _record(stack, str(i), frame, weight=i + 1)
        live.integrate_after(str(i))
    full.integrate()
    assert publish_deferred_masters(17) == 1
    actual, expected = [fits.getdata(s.root / "outputs/master.fits") for s in (live, full)]
    np.testing.assert_allclose(actual, expected, rtol=1e-5, atol=1e-5)
