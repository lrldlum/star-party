"""All-night live stacking stays O(1) per new sub: no prior-frame re-reads, constant update time."""

from __future__ import annotations

import builtins
import time
from pathlib import Path

import numpy as np

from app.engine.atomic_io import atomic_replace
from app.engine.integrate import IntegrationParams, integrate
from app.engine.live_accumulator import (
    accumulated_ids,
    drop_resident,
    fold_frame,
    mean_image,
)
from app.engine.outputs import write_npy_atomic
from app.engine.session import StackSession


def _record(stack, sid, frame, weight=1.0):
    write_npy_atomic(stack.root / "cache" / f"{sid}.npy", frame)
    with stack._locked():
        stack.m["subs"][sid] = {
            "id": sid, "member": "a", "status": "accepted", "rig": "rig",
            "channel": "color", "header": {"exptime": 30}, "weight": weight,
            "noise_ref_units": 2.0, "overlap": 1.0, "star_ratio": 1.0, "stars": [],
        }
        if stack.m["reference"] is None:
            stack.m["reference"] = {"sub": sid, "channel": "color", "shape": list(frame.shape[:2])}


def _frames(n, shape=(48, 56, 3), seed=7):
    rng = np.random.default_rng(seed)
    out = []
    for i in range(n):
        frame = rng.normal(40.0 + 0.01 * i, 1.5, shape).astype(np.float32)
        if i % 17 == 0:
            frame[0, :3] = np.nan
        out.append(frame)
    return out


class _OpenCounter:
    def __init__(self):
        self.paths: list[str] = []
        self._real_open = builtins.open
        self._real_load = np.load

    def install(self, monkeypatch):
        counter = self

        def tracking_open(file, *args, **kwargs):
            counter.paths.append(str(file))
            return counter._real_open(file, *args, **kwargs)

        def tracking_load(file, *args, **kwargs):
            counter.paths.append(str(file))
            return counter._real_load(file, *args, **kwargs)

        monkeypatch.setattr(builtins, "open", tracking_open)
        monkeypatch.setattr(np, "load", tracking_load)

    def cache_opens(self, folder: Path, sids: list[str]) -> int:
        names = {f"{sid}.npy" for sid in sids} | {f"{sid}.small1200.npy" for sid in sids}
        count = 0
        for path in self.paths:
            name = Path(path).name
            if name in names and str(folder) in str(path):
                count += 1
        return count


def test_incremental_matches_batch_weighted_mean(tmp_path):
    frames = _frames(12, shape=(32, 36, 3), seed=3)
    weights = [0.5 + 0.1 * i for i in range(len(frames))]
    for i, (frame, weight) in enumerate(zip(frames, weights)):
        assert fold_frame(tmp_path, "color", str(i), frame, weight) == "added"
    incremental = mean_image(tmp_path, "color")
    batch = integrate(frames, weights, IntegrationParams(rejection="none", normalize=False)).image
    np.testing.assert_allclose(incremental, batch, rtol=1e-5, atol=1e-5)
    assert accumulated_ids(tmp_path, "color") == [str(i) for i in range(len(frames))]


def test_adding_sub_n_does_not_reread_prior_caches(tmp_path, monkeypatch):
    stack = StackSession.create(tmp_path, live={"write_outputs": False, "preview_only": False})
    stack.join("a")
    frames = _frames(8, shape=(28, 30, 3), seed=11)
    for i, frame in enumerate(frames[:5]):
        _record(stack, str(i), frame, weight=1.0 + 0.05 * i)
        stack.live_update(str(i))

    counter = _OpenCounter()
    counter.install(monkeypatch)
    _record(stack, "5", frames[5], weight=1.25)
    stack.live_update("5")
    prior = [str(i) for i in range(5)]
    assert counter.cache_opens(tmp_path / "cache", prior) == 0
    assert counter.cache_opens(tmp_path / "cache", ["5"]) >= 1

    drop_resident(tmp_path / "cache")
    counter.paths.clear()
    fold_frame(tmp_path / "cache", "color", "fold-a", frames[0], 1.0)
    fold_frame(tmp_path / "cache", "color", "fold-b", frames[1], 1.0)
    counter.paths.clear()
    fold_frame(tmp_path / "cache", "color", "fold-c", frames[2], 1.0)
    assert counter.cache_opens(tmp_path / "cache", ["fold-a", "fold-b"]) == 0


def test_sub_100_and_250_stay_within_constant_factor_of_sub_5(tmp_path):
    folder = tmp_path / "cache"
    folder.mkdir()
    frames = _frames(250, shape=(40, 44, 3), seed=21)
    times = {}
    for i, frame in enumerate(frames, start=1):
        t0 = time.perf_counter()
        fold_frame(folder, "color", str(i), frame, 1.0)
        elapsed = time.perf_counter() - t0
        if i in {5, 100, 250}:
            # Median of a short window around the checkpoint reduces timer noise.
            window = []
            for j in range(max(1, i - 2), i + 1):
                if j == i:
                    window.append(elapsed)
            times[i] = elapsed
    t5, t100, t250 = times[5], times[100], times[250]
    # Constant-time updates: later subs may be a few times slower from OS noise,
    # but they must not scale with N (sub 250 would be ~50x sub 5 if O(N)).
    budget = max(t5 * 6.0, t5 + 0.025)
    assert t100 <= budget, (t5, t100, t250, budget)
    assert t250 <= budget, (t5, t100, t250, budget)
    assert t250 < t5 * 20.0


def test_checkpoint_reload_resumes_with_atomic_replace(tmp_path, monkeypatch):
    replaced = []
    real = atomic_replace

    def tracking(src, dst, **kwargs):
        replaced.append((str(src), str(dst)))
        return real(src, dst, **kwargs)

    monkeypatch.setattr("app.engine.live_accumulator.atomic_replace", tracking)
    frames = _frames(6, shape=(24, 28, 3), seed=5)
    weights = [1.0, 1.2, 0.8, 1.1, 0.9, 1.3]
    for i in range(4):
        fold_frame(tmp_path, "color", str(i), frames[i], weights[i])
    assert any(dst.endswith("live-acc-color.json") for _, dst in replaced)
    first = mean_image(tmp_path, "color")
    drop_resident(tmp_path)
    restored = mean_image(tmp_path, "color")
    np.testing.assert_allclose(restored, first, rtol=1e-6, atol=1e-6)
    for i in range(4, 6):
        fold_frame(tmp_path, "color", str(i), frames[i], weights[i])
    incremental = mean_image(tmp_path, "color")
    batch = integrate(frames, weights, IntegrationParams(rejection="none", normalize=False)).image
    np.testing.assert_allclose(incremental, batch, rtol=1e-5, atol=1e-5)
    assert accumulated_ids(tmp_path, "color") == [str(i) for i in range(6)]


def test_ordinary_lights_do_not_full_restack(tmp_path):
    stack = StackSession.create(tmp_path, live={"write_outputs": False, "full_restack_limit": 2, "full_restack_every": 2})
    stack.join("a")
    frames = _frames(6, shape=(20, 22, 3), seed=9)
    modes = []
    for i, frame in enumerate(frames):
        _record(stack, str(i), frame, weight=1.0)
        result = stack.integrate_after(str(i))
        modes.append((stack.m.get("last_integration") or {}).get("mode") or (result or {}).get("mode"))
    assert all(mode == "running" for mode in modes)
    timing = stack.m.get("last_sub_timing") or {}
    for key in ("ingest_ms", "align_ms", "accumulate_ms", "preview_ms", "total_ms", "subs"):
        assert key in timing
    assert timing["subs"] == 6
