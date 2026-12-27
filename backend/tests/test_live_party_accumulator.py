import numpy as np
import pytest

from app.engine import session
from app.engine.background import subtract_spatial_background
from app.engine.channels import COLOR
from app.engine.integrate import IntegrationParams, RunningStack, integrate
from app.engine.outputs import write_npy_atomic
from app.engine.quality_weights import FrameMetrics, quality_weight
from app.engine.session import StackSession


def record_sub(stack, sid, member, frame, weight, *, channel=COLOR, noise=2.0, overlap=1.0):
    write_npy_atomic(stack.root / "cache" / f"{sid}.npy", frame)
    with stack._locked():
        stack.m["subs"][sid] = {
            "id": sid, "member": member, "status": "accepted", "rig": f"rig-{sid}",
            "channel": channel, "header": {"exptime": weight}, "weight": weight,
            "noise_ref_units": noise, "overlap": overlap, "star_ratio": 1.0, "stars": [],
        }
        if stack.m["reference"] is None:
            stack.m["reference"] = {"sub": sid, "channel": channel, "shape": list(frame.shape[:2])}


@pytest.mark.parametrize("flag", [None, "false"])
def test_disabled_preserves_legacy_live_and_full_stack(tmp_path, monkeypatch, flag):
    if flag is None:
        monkeypatch.delenv("PARTY_ACCUMULATOR_ENABLED", raising=False)
    else:
        monkeypatch.setenv("PARTY_ACCUMULATOR_ENABLED", flag)
    stack = StackSession.create(tmp_path, live={"write_outputs": False})
    stack.join("a")
    stack.join("b")
    rng = np.random.default_rng(13)
    frames = [rng.normal(50, 1, (32, 36, 3)).astype(np.float32) for _ in range(5)]
    frames[-1][12, 12] = 500
    frames[1][:2] = np.nan
    weights = [1.0, 0.7, 0.25, 1.0, 0.8]
    for i, (frame, weight) in enumerate(zip(frames, weights)):
        record_sub(stack, str(i), ("a", "b")[i % 2], frame, weight)

    expected = integrate(frames, weights, IntegrationParams()).image
    previews = []
    monkeypatch.setattr(StackSession, "write_preview", lambda self, image: previews.append(image))

    assert stack.integrate()["mode"] == "full"
    np.testing.assert_array_equal(stack.linear_master(), expected)
    monkeypatch.setattr(session, "LIVE_EXACT_MAX", len(frames))
    assert stack.live_preview()["mode"] == "exact"
    np.testing.assert_array_equal(previews[-1], expected)
    monkeypatch.setattr(session, "LIVE_EXACT_MAX", 1)
    running = RunningStack(frames[0].shape)
    for frame, weight in zip(frames, weights):
        running.add(frame.astype(np.float64), weight)
    assert stack.live_preview()["mode"] in {"running-fold", "running-rebuild"}
    np.testing.assert_array_equal(previews[-1], running.mean())
    assert not list((tmp_path / "cache").glob("party-v1-*.npy"))


def test_enabled_reuses_contributions_across_live_updates_and_withdrawal(tmp_path, monkeypatch):
    monkeypatch.setenv("PARTY_ACCUMULATOR_ENABLED", "true")
    stack = StackSession.create(tmp_path, live={"write_outputs": False, "full_restack_limit": 0})
    stack.join("a")
    stack.join("b")
    rng = np.random.default_rng(19)
    y, x = np.mgrid[:32, :36]
    frames = [
        (level + (x + y * slope)[..., None] + rng.normal(size=(32, 36, 3))).astype(np.float32)
        for level, slope in [(20, 1), (28, -1), (32, 0.4), (24, -0.2)]
    ]
    frames[0][:, :3] = np.nan
    frames[1][:, -3:] = np.nan
    for frame in frames:
        frame[0, 0] = np.nan
    noises, overlaps = [2.0, 3.0, 4.0, 1.5], [1.0, 0.8, 0.75, 0.6]
    previews, fitted = [], []

    def fit(frame):
        fitted.append(float(np.nanmean(frame)))
        return subtract_spatial_background(frame)

    monkeypatch.setattr("app.engine.party_stack.subtract_spatial_background", fit)
    monkeypatch.setattr(StackSession, "write_preview", lambda self, image: previews.append(image))

    def add(i, member):
        record_sub(stack, str(i), member, frames[i], 1.0, noise=noises[i], overlap=overlaps[i])
        assert stack.integrate_after(str(i))["mode"] == "party-accumulator"

    def check(indices, expected_fits):
        # Live workers open a fresh session. Compare against a stack that flattens
        # and weights each accepted sub directly, without any member caches.
        reopened = StackSession(tmp_path)
        assert reopened.live_preview()["mode"] == "party-accumulator"
        values = [subtract_spatial_background(frames[i])[0].astype(np.float64) for i in indices]
        ref = FrameMetrics(noises[0], None, None, None)
        weights = [quality_weight(FrameMetrics(noises[i], None, None, None), ref, coverage=overlaps[i])
                   for i in indices]
        sums = sum(np.nan_to_num(frame) * weight for frame, weight in zip(values, weights))
        total = sum(np.isfinite(frame) * weight for frame, weight in zip(values, weights))
        expected = np.divide(sums, total, out=np.zeros_like(sums), where=total > 0)
        for result in (reopened.linear_master(), previews[-1]):
            assert result.dtype == np.float32
            np.testing.assert_allclose(result, expected, rtol=5e-7, atol=5e-7)
        assert len(fitted) == expected_fits

    add(0, "a")
    check([0], 2)
    add(1, "b")
    check([0, 1], 4)
    add(2, "a")
    check([0, 1, 2], 6)  # the older lights of both members were reused

    # Recalibration replaces a registered frame. Only its member's old sum is stale.
    frames[0] = frames[3]
    write_npy_atomic(tmp_path / "cache" / "0.npy", frames[0])
    stack = StackSession(tmp_path)
    stack.integrate(channel=COLOR)
    check([0, 1, 2], 10)
    stack.leave("a", remove_subs=True)
    check([1], 10)  # no remaining frames were reprocessed
    stack.leave("b", remove_subs=True)
    assert not list((tmp_path / "cache").glob("party-v1-*.npy"))
    assert not (tmp_path / "outputs" / "master_linear.npy").exists()


def test_exclusion_updates_primary_and_leaves_other_filters_independent(tmp_path, monkeypatch):
    monkeypatch.setenv("PARTY_ACCUMULATOR_ENABLED", "1")
    stack = StackSession.create(tmp_path, live={"write_outputs": False})
    stack.join("a")
    stack.join("b")
    frame = np.full((10, 12, 3), 5, dtype=np.float32)
    record_sub(stack, "color", "a", frame, 1.0)
    record_sub(stack, "Ha", "a", frame * 2, 1.0, channel="Ha")
    record_sub(stack, "L", "b", frame * 3, 1.0, channel="L")
    stack.integrate()
    assert stack.primary_channel() == COLOR
    stack.set_excluded("a", True)
    stack.integrate()
    assert stack.primary_channel() == "L"
    assert set(stack.m["channel_masters"]) == {"L"}
    np.testing.assert_array_equal(stack.linear_master(), frame[..., 0] * 3)
    stack.set_excluded("a", False)
    stack.integrate()
    np.testing.assert_array_equal(stack.linear_master(), frame)
    np.testing.assert_array_equal(stack.channel_master("Ha"), frame[..., 0] * 2)
