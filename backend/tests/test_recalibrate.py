"""Late calibration: lights go first (stacked uncalibrated for the first Live view image); when the masters are
built later, the lights are recalibrated and the stack is rebuilt, so the final image is calibrated."""

from __future__ import annotations

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import engine_routes
from app.engine.session import StackSession
from engine_helpers import justin_rig, write_calibration, write_lights
from test_stack_api import H, _who


def _corner_ratio(x):
    g = x[..., 1]
    h, w = g.shape
    return np.nanmedian(g[:h // 8, :w // 8]) / np.nanmedian(g[h // 2 - 20:h // 2 + 20, w // 2 - 20:w // 2 + 20])


def test_lights_first_then_calibration_matches_calibrated_first(tmp_path):
    rig = justin_rig(vignetting=0.35)
    cal = write_calibration(tmp_path / "cal", rig, 60.0)
    lights = write_lights(tmp_path / "l", rig, 3)

    first = StackSession.create(tmp_path / "calfirst")
    first.join("justin", "Justin", host=True)
    first.set_calibration("justin", bias=cal["bias"], darks=cal["darks"], flats=cal["flats"])
    for p in lights:
        first.add_sub("justin", p)
    want = np.load(first.root / "outputs" / "master_linear.npy")
    # step 12 (Justin): every accepted light's raw is kept until 1 day after the party ends, calibrated or not
    assert len(list((first.root / "raw").glob("*.fits"))) == 3
    assert first.status()["calibration_state"]["stale"] == 0

    late = StackSession.create(tmp_path / "late")
    late.join("justin", "Justin", host=True)
    for p in lights:
        assert late.add_sub("justin", p)["calibrated"] == []
    before = np.load(late.root / "outputs" / "master_linear.npy")
    assert len(list((late.root / "raw").glob("*.fits"))) == 3  # raws kept until the masters exist
    v0 = late.m["version"]

    late.set_calibration("justin", bias=cal["bias"], darks=cal["darks"], flats=cal["flats"][:4])
    assert len(late.recalibrate("justin")["recalibrated"]) == 3
    assert late.status()["calibration_state"]["stale"] == 0
    # the 5th flat lands after a rebuild from 4: the masters change, so the lights are redone with the new master
    late.set_calibration("justin", bias=cal["bias"], darks=cal["darks"], flats=cal["flats"])
    assert late.status()["calibration_state"]["stale"] == 3
    res = late.recalibrate("justin")
    assert sorted(res["recalibrated"]) == sorted(late.accepted_ids())
    assert res["calibrated_with"] == ["bias", "dark", "flat"]
    assert all(s["calibrated"] == ["bias", "dark", "flat"] for s in late.m["subs"].values())
    assert late.m["version"] > v0
    after = np.load(late.root / "outputs" / "master_linear.npy")
    state = late.status()["calibration_state"]
    assert state["fully_calibrated"] == 3 and state["stale"] == 0

    def rel(a):  # median relative pixel difference vs the calibrated-first master
        return float(np.nanmedian(np.abs(a - want)) / np.nanmedian(np.abs(want)))

    assert rel(before) > 0.1, rel(before)  # the uncalibrated stack is clearly different (bias/dark/vignetting)
    assert rel(after) < 0.01, rel(after)  # the recalibrated one is the calibrated-first result
    assert abs(_corner_ratio(after) - _corner_ratio(want)) < 0.02, (_corner_ratio(after), _corner_ratio(want))
    # nothing left to do: a second pass is a no-op
    assert late.recalibrate("justin")["recalibrated"] == []


def test_partial_masters_keep_raw_and_upgrade_later(tmp_path):
    rig = justin_rig(vignetting=0.35)
    cal = write_calibration(tmp_path / "cal", rig, 60.0)
    lights = write_lights(tmp_path / "l", rig, 2)
    s = StackSession.create(tmp_path / "s")
    s.join("justin", "Justin", host=True)
    for p in lights:
        s.add_sub("justin", p)
    s.set_calibration("justin", bias=cal["bias"])
    assert len(s.recalibrate("justin")["recalibrated"]) == 2
    assert all(x["calibrated"] == ["bias"] for x in s.m["subs"].values())
    assert len(list((s.root / "raw").glob("*.fits"))) == 2  # flats/darks may still come
    s.set_calibration("justin", bias=cal["bias"], darks=cal["darks"], flats=cal["flats"])
    assert len(s.recalibrate("justin")["recalibrated"]) == 2
    assert all(x["calibrated"] == ["bias", "dark", "flat"] for x in s.m["subs"].values())
    assert s.recalibrate("justin")["recalibrated"] == []  # same masters: nothing to redo


def test_withdraw_drops_kept_raw(tmp_path):
    s = StackSession.create(tmp_path / "s")
    s.join("justin", "Justin", host=True)
    for p in write_lights(tmp_path / "l", justin_rig(), 2):
        s.add_sub("justin", p)
    assert len(list((s.root / "raw").glob("*.fits"))) == 2
    s.leave("justin", remove_subs=True)
    assert not list((s.root / "raw").glob("*.fits"))


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_routes, "_PREVIEW_KEY", None)
    monkeypatch.setattr(engine_routes, "ASYNC_INGEST", True)
    monkeypatch.setattr(engine_routes, "BACKGROUND_INTEGRATE", True)
    monkeypatch.setattr(engine_routes, "CAL_DEBOUNCE_S", 0.2)
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    app = FastAPI()
    app.include_router(engine_routes.router)
    app.dependency_overrides[engine_routes.current_member] = _who
    return TestClient(app)


def test_api_calibration_after_lights_recalibrates_in_background(client, tmp_path):
    rig = justin_rig(vignetting=0.35)
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    for p in write_lights(tmp_path / "l", rig, 2):
        with open(p, "rb") as fh:
            assert client.post(f"/api/stacks/{sid}/subs", data={"rig": "asiair"},
                               files={"file": (p.name, fh, "application/fits")}, headers=H("justin")).status_code == 202
    engine_routes.wait_ingest()
    engine_routes.wait_integrations()
    s = engine_routes._open(sid)
    assert all(x["calibrated"] == [] for x in s.m["subs"].values())
    cal = write_calibration(tmp_path / "cal", rig, 60.0)
    for kind, files in (("bias", cal["bias"]), ("dark", cal["darks"]), ("flat", cal["flats"])):
        for f in files:  # the phone: one frame per request, deferred master rebuild
            with open(f, "rb") as fh:
                r = client.post(f"/api/stacks/{sid}/calibration?defer=true", data={"kind": kind, "rig": "asiair"},
                                files={"files": (f.name, fh, "application/fits")}, headers=H("justin"))
            assert r.status_code == 200, r.text
    import time
    end = time.time() + 90  # debounce -> master rebuild -> recalibration (slower when the box is busy)
    while time.time() < end:
        s = engine_routes._open(sid)
        if all(x["calibrated"] == ["bias", "dark", "flat"] for x in s.m["subs"].values()) \
                and s.status()["calibration_state"]["stale"] == 0:
            break
        time.sleep(0.3)
    engine_routes.wait_recalibrations()
    s = engine_routes._open(sid)
    assert all(x["calibrated"] == ["bias", "dark", "flat"] for x in s.m["subs"].values()), \
        [x["calibrated"] for x in s.m["subs"].values()]


def test_restart_between_last_frame_and_rebuild_still_calibrates(client, tmp_path, monkeypatch):
    """The debounced rebuild is an in-memory timer: an api restart used to drop it, leaving the stack uncalibrated."""
    import time
    rig = justin_rig(vignetting=0.35)
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    for p in write_lights(tmp_path / "l", rig, 2):
        with open(p, "rb") as fh:
            assert client.post(f"/api/stacks/{sid}/subs", data={"rig": "asiair"},
                               files={"file": (p.name, fh, "application/fits")}, headers=H("justin")).status_code == 202
    engine_routes.wait_ingest()
    engine_routes.wait_integrations()
    monkeypatch.setattr(engine_routes, "CAL_DEBOUNCE_S", 30)  # the rebuild is still pending when we "restart"
    cal = write_calibration(tmp_path / "cal", rig, 60.0)
    for kind, files in (("bias", cal["bias"]), ("dark", cal["darks"]), ("flat", cal["flats"])):
        for f in files:
            with open(f, "rb") as fh:
                assert client.post(f"/api/stacks/{sid}/calibration?defer=true", data={"kind": kind, "rig": "asiair"},
                                   files={"files": (f.name, fh, "application/fits")}, headers=H("justin")).status_code == 200
    with engine_routes._cal_pending_lock:  # restart: timers gone
        for t in engine_routes._cal_pending.values():
            t.cancel()
        engine_routes._cal_pending.clear()
    monkeypatch.setattr(engine_routes, "CAL_DEBOUNCE_S", 0.2)
    assert engine_routes.resume_calibration() >= 1
    end = time.time() + 150
    while time.time() < end:
        s = engine_routes._open(sid)
        if all(x["calibrated"] == ["bias", "dark", "flat"] for x in s.m["subs"].values()) and s.status()["calibration_state"]["stale"] == 0:
            break
        time.sleep(0.3)
    engine_routes.wait_recalibrations()
    s = engine_routes._open(sid)
    assert all(x["calibrated"] == ["bias", "dark", "flat"] for x in s.m["subs"].values())
    assert s.status()["calibration_state"]["stale"] == 0
