"""Phase 1: dither detector, per-member/per-rig toggle, and calibration_state on the party API.

Synthetic files are named master_synth_* and are never adopted as real masters. The toggle defaults on
when a member/rig has no real bias, dark, or flat. These tests fail before the feature (no autocal module,
no toggle route, no calibration_state["autocal"]) and pass after.
"""

from __future__ import annotations

import json

import numpy as np
import pytest
from astropy.io import fits
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.engine.autocal import (
    DITHER_CLUSTER_PX,
    DITHER_MEDIAN_SHIFT_PX,
    DITHER_MIN_FRAMES,
    DITHER_MIN_POSITIONS,
    detect_dither,
    is_synthetic_master,
    offsets_from_subs,
    sensor_shift,
)
from app.engine.master_library import find_masters
from app.engine.session import StackSession
from app import engine_routes


def _shift(dx, dy):
    """A registration matrix whose translation is (dx, dy): source origin lands there in the reference."""
    return [[1.0, 0.0, dx], [0.0, 1.0, dy]]


def test_dithered_offsets_are_dithering_and_a_still_sequence_is_not():
    assert DITHER_MIN_FRAMES >= 3
    assert DITHER_MEDIAN_SHIFT_PX > 0
    assert DITHER_MIN_POSITIONS >= 3
    assert DITHER_CLUSTER_PX > 0
    dithered = [(0.0, 0.0), (10.0, 0.0), (0.0, 10.0), (10.0, 10.0), (-8.0, 4.0)]
    got = detect_dither(dithered)
    assert got["status"] == "dithering"
    assert got["frames"] == 5
    assert got["positions"] >= DITHER_MIN_POSITIONS
    assert got["median_shift_px"] >= DITHER_MEDIAN_SHIFT_PX

    still = [(0.1, -0.2), (0.0, 0.1), (0.3, 0.0), (-0.1, 0.2), (0.2, -0.1)]
    quiet = detect_dither(still)
    assert quiet["status"] == "not_dithering"
    assert quiet["median_shift_px"] < DITHER_MEDIAN_SHIFT_PX
    assert quiet["positions"] < DITHER_MIN_POSITIONS


def test_too_few_frames_is_unknown_even_when_the_shift_is_large():
    got = detect_dither([(0.0, 0.0), (30.0, 0.0), (0.0, 30.0)])
    assert got["status"] == "unknown"
    assert got["frames"] == 3
    assert got["frames"] < DITHER_MIN_FRAMES


def test_a_dither_that_sits_for_several_frames_is_still_dithering():
    """ASIAIR often moves a few pixels, then stays there for N frames. The median step is ~0."""
    offsets = []
    for k in range(4):
        offsets += [(k * 5.0, (k % 2) * 3.0)] * 3
    got = detect_dither(offsets)
    assert got["median_shift_px"] < DITHER_MEDIAN_SHIFT_PX
    assert got["positions"] >= DITHER_MIN_POSITIONS
    assert got["status"] == "dithering"


def test_a_steady_two_pixel_walk_is_not_dithering():
    """A uniform walk of 2 px per frame has many places and a large median step, but it never turns."""
    walk = [(i * 2.0, 0.0) for i in range(12)]
    got = detect_dither(walk)
    assert got["median_shift_px"] >= DITHER_MEDIAN_SHIFT_PX
    assert got["positions"] >= DITHER_MIN_POSITIONS
    assert got["status"] == "not_dithering"


def test_two_places_are_not_enough_for_a_dither():
    """IC 342's 10-frame subset: two places is under the minimum, so no hot-pixel map."""
    parked = [(0.0, 0.0)] * 5 + [(6.0, 1.0)] * 5
    got = detect_dither(parked)
    assert got["positions"] == 2
    assert got["positions"] < DITHER_MIN_POSITIONS
    assert got["status"] == "not_dithering"


def test_guiding_drift_is_not_a_dither():
    """A steady sub-pixel walk crosses the frame but never jumps to a new place."""
    drift = [(i * 0.5, i * 0.1) for i in range(40)]
    got = detect_dither(drift)
    assert got["median_shift_px"] < DITHER_MEDIAN_SHIFT_PX
    assert got["status"] == "not_dithering"


def test_rotation_about_a_full_frame_center_is_not_a_dither():
    """On 6248×4176, a fraction of a degree swings the origin by tens of pixels. The center does not move."""
    width, height = 6248, 4176
    cx, cy = (width - 1) / 2.0, (height - 1) / 2.0
    rng = np.random.default_rng(2)
    centers, origins = [], []
    for _ in range(8):
        theta = np.radians(float(rng.uniform(-0.25, 0.25)))
        cos, sin = np.cos(theta), np.sin(theta)
        # p' = R (p - center) + center  →  origin translation is center - R @ center
        rcx, rcy = cos * cx - sin * cy, sin * cx + cos * cy
        matrix = [[cos, -sin, cx - rcx], [sin, cos, cy - rcy]]
        centers.append(sensor_shift(matrix, width, height))
        origins.append((matrix[0][2], matrix[1][2]))
    assert detect_dither(centers)["status"] == "not_dithering"
    assert max(np.hypot(a[0] - b[0], a[1] - b[1]) for a in origins for b in origins) > 20


def test_one_recenter_is_not_dithering():
    """A single jump (meridian flip, recentering) is not a dither pattern."""
    parked = [(0.0, 0.0), (0.2, 0.0), (0.1, -0.1), (40.0, 2.0), (40.1, 1.8), (39.9, 2.1)]
    got = detect_dither(parked)
    assert got["status"] == "not_dithering"
    assert got["positions"] < DITHER_MIN_POSITIONS


def test_offsets_come_from_registration_translations_in_time_order():
    subs = {
        "b": {"member": "1", "rig": "asiair", "status": "accepted", "received_at": "2026-12-06T02:00:00",
              "transform": {"matrix": _shift(10, 0)}},
        "a": {"member": "1", "rig": "asiair", "status": "accepted", "received_at": "2026-12-06T01:00:00",
              "transform": {"matrix": _shift(0, 0)}},
        "other": {"member": "2", "rig": "asiair", "status": "accepted", "received_at": "2026-12-06T01:30:00",
                  "transform": {"matrix": _shift(99, 99)}},
        "rejected": {"member": "1", "rig": "asiair", "status": "rejected", "received_at": "2026-12-06T01:10:00",
                     "transform": {"matrix": _shift(50, 50)}},
        "norot": {"member": "1", "rig": "other", "status": "accepted", "received_at": "2026-12-06T01:20:00",
                  "transform": {"matrix": _shift(3, 3)}},
    }
    assert offsets_from_subs(subs, "1", "asiair") == [(0.0, 0.0), (10.0, 0.0)]


def _session(tmp_path, sid="abc123abc123") -> StackSession:
    s = StackSession.create(tmp_path / sid, name="IC 342", session_id=sid, party_id=9)
    s.join("1", "Justin", host=True)
    s.join("2", "Amy")
    return s


def _plant(s: StackSession, member: str, rig: str, offsets):
    """Accepted subs with registration translations, no pixels."""
    subs = {}
    for i, (dx, dy) in enumerate(offsets):
        subs[f"{member}{rig}{i:02d}"] = {
            "id": f"{member}{rig}{i:02d}", "member": member, "rig": rig, "status": "accepted",
            "received_at": f"2026-12-06T01:{i:02d}:00", "filename": f"L_{i:04d}.fits",
            "transform": {"matrix": _shift(dx, dy), "inliers": 20, "rms_px": 0.2},
            "calibrated": [], "weight": 1.0, "header": {"exptime": 60},
        }
    with s._locked():
        s.m["subs"].update(subs)


DITHERED = [(0.0, 0.0), (12.0, 1.0), (1.0, 11.0), (11.0, 12.0), (-9.0, 5.0), (6.0, -8.0)]
STILL = [(0.0, 0.0), (0.2, 0.1), (0.1, -0.2), (-0.1, 0.0), (0.3, 0.2), (0.0, 0.2)]


def test_toggle_defaults_on_without_real_calibration_and_off_does_not_activate(tmp_path):
    s = _session(tmp_path)
    _plant(s, "1", "asiair", DITHERED)
    state = s.calibration_state()
    block = state["autocal"]["1"]["asiair"]
    assert block["toggle"] == "auto"
    assert block["active"] is True
    assert block["reason"] == "no_real_calibration"
    assert block["has_real"] is False
    assert block["dither"]["status"] == "dithering"
    assert state["before_after"]["available"] is False

    off = s.set_autocal("1", "asiair", False)
    assert off["toggle"] == "off" and off["active"] is False and off["reason"] == "toggled_off"
    assert s.calibration_state()["autocal"]["1"]["asiair"]["active"] is False

    back = s.set_autocal("1", "asiair", None)
    assert back["toggle"] == "auto" and back["active"] is True


def test_applied_rig_picks_count_as_real_calibration(tmp_path):
    s = _session(tmp_path)
    _plant(s, "1", "asiair", DITHERED)
    with s._locked():
        for rec in s.m["subs"].values():
            if rec["member"] == "1" and rec["rig"] == "asiair":
                rec["calibrated"] = ["bias", "flat"]
                break
    block = s.calibration_state()["autocal"]["1"]["asiair"]
    assert block["has_real"] is True
    assert block["reason"] == "real_calibration"
    assert block["active"] is False


def test_real_masters_win_even_when_the_toggle_is_forced_on(tmp_path):
    s = _session(tmp_path)
    _plant(s, "1", "asiair", DITHERED)
    folder = s.root / "calib" / "1" / "asiair"
    folder.mkdir(parents=True)
    fits.writeto(folder / "master_flat.fits", np.ones((4, 4), np.float32), overwrite=True)
    with s._locked():
        s.m["calibration"].setdefault("1", {})["asiair"] = {
            "bias": False, "dark": False, "flat": True, "darkflat": False, "generation": 1, "notes": ["real flat"]}
    forced = s.set_autocal("1", "asiair", True)
    assert forced["toggle"] == "on"
    assert forced["active"] is False
    assert forced["has_real"] is True
    assert forced["reason"] == "real_calibration"
    assert is_synthetic_master("master_synth_flat.fits")
    assert not is_synthetic_master("master_flat.fits")


def test_synthetic_files_are_not_adopted_as_library_masters(tmp_path):
    """A folder that only holds master_synth_* is invisible to library reuse."""
    stack = tmp_path / "stacks" / "aabbccddeeff"
    folder = stack / "calib" / "1" / "asiair"
    folder.mkdir(parents=True)
    fits.writeto(folder / "master_synth_bias.fits", np.full((4, 4), 500.0, np.float32), overwrite=True)
    fits.writeto(folder / "master_synth_flat.fits", np.ones((4, 4), np.float32), overwrite=True)
    light = {"camera": "ZWO ASI2600MC PRO", "gain": 100.0, "offset": 50.0, "xbin": 1, "shape": [4, 4],
             "bayer": "RGGB", "exptime": 60.0, "temp": -10.0, "filter": None, "date_obs": "2026-12-06T01:00:00"}
    found, _why = find_masters(tmp_path / "stacks", "1", light, ["bias", "dark", "flat", "darkflat"])
    assert found == {}


def test_two_rigs_are_judged_separately(tmp_path):
    s = _session(tmp_path)
    _plant(s, "1", "asiair", DITHERED)
    _plant(s, "1", "refractor", STILL)
    _plant(s, "2", "asiair", STILL[:2])  # too few -> unknown
    cal = s.calibration_state()["autocal"]
    assert cal["1"]["asiair"]["dither"]["status"] == "dithering"
    assert cal["1"]["refractor"]["dither"]["status"] == "not_dithering"
    assert cal["2"]["asiair"]["dither"]["status"] == "unknown"
    assert cal["1"]["asiair"]["active"] is True and cal["1"]["refractor"]["active"] is True


def test_status_and_party_payload_expose_autocal(tmp_path, monkeypatch):
    s = _session(tmp_path / "stacks", sid="abc123abc123")
    _plant(s, "1", "asiair", DITHERED)
    status = s.status()
    assert status["calibration_state"]["autocal"]["1"]["asiair"]["dither"]["status"] == "dithering"
    assert "before_after" in status["calibration_state"]

    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    from app.party_logic import _engine_stack_payload, engine_member_activity

    payload = _engine_stack_payload(9)
    assert payload is not None
    assert payload["autocal"]["1"]["asiair"]["dither"]["status"] == "dithering"
    assert payload["before_after"]["available"] is False

    activity = engine_member_activity(9)
    assert activity["1"]["autocal"]["dither"] == "dithering"
    assert activity["1"]["autocal"]["active"] is True


def _who(request: Request) -> dict:
    uid = request.headers.get("x-test-user")
    if not uid:
        from fastapi import HTTPException
        raise HTTPException(401, "Sign in first.")
    return {"id": uid, "name": uid.title()}


def test_toggle_route_stores_the_choice_on_the_manifest(tmp_path, monkeypatch):
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    s = _session(tmp_path / "stacks")
    _plant(s, "1", "asiair", DITHERED)
    app = FastAPI()
    app.include_router(engine_routes.router)
    app.dependency_overrides[engine_routes.current_member] = _who
    client = TestClient(app)
    sid = s.m["id"]
    denied = client.post(f"/api/stacks/{sid}/calibration/autocal", json={"rig": "asiair", "enabled": False},
                         headers={"x-test-user": "stranger"})
    assert denied.status_code == 403
    own = client.post(f"/api/stacks/{sid}/calibration/autocal", json={"rig": "asiair", "enabled": False},
                      headers={"x-test-user": "1"})
    assert own.status_code == 200, own.text
    body = own.json()
    assert body["toggle"] == "off" and body["active"] is False
    manifest = json.loads((s.root / "manifest.json").read_text())
    assert manifest["autocal"]["1"]["asiair"]["enabled"] is False
    again = client.post(f"/api/stacks/{sid}/calibration/autocal", json={"rig": "nope rig"},
                        headers={"x-test-user": "1"})
    assert again.status_code == 422
    auto = client.post(f"/api/stacks/{sid}/calibration/autocal", json={"rig": "asiair", "enabled": None},
                       headers={"x-test-user": "1"})
    assert auto.status_code == 200 and auto.json()["toggle"] == "auto"


def test_member_and_rig_ids_cannot_escape_the_session_dir(tmp_path):
    """``../`` is not a member or a rig. ``..`` matches the character class but still must not leave calib/."""
    from app.engine.session import SessionError

    outside = tmp_path / "secret.txt"
    outside.write_text("keep")
    s = _session(tmp_path)
    with pytest.raises(SessionError):
        s.join("../evil")
    with pytest.raises(SessionError):
        s.set_calibration("../evil", "asiair")
    with pytest.raises(SessionError):
        s.set_calibration("1", "../rig")
    with pytest.raises(SessionError):
        s._calib_dir("..", "asiair")
    assert outside.read_text() == "keep"
    assert list(tmp_path.rglob("master_*.fits")) == []


@pytest.mark.parametrize("name", ["master_synth_bias.fits", "master_synth_flat.fits", "master_synth_hot.fits"])
def test_synthetic_names_are_not_real_master_names(name):
    assert is_synthetic_master(name)
    assert name.startswith("master_synth_")
