"""Windows regression: calibration must work when os.pread does not exist (Windows Python)."""

from __future__ import annotations

import logging
import os

import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import engine_routes
from app.engine.calibration import _lazy
from app.engine.fitsio import load_fits
from engine_helpers import justin_rig, write_calibration, write_lights
from test_stack_api import H, _who


def _client(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_routes, "_PREVIEW_KEY", None)
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    monkeypatch.setattr(engine_routes, "RECALIBRATE_SYNC", True)
    app = FastAPI()
    app.include_router(engine_routes.router)
    app.dependency_overrides[engine_routes.current_member] = _who
    return TestClient(app)


def _upload_cal(client, sid, kind, paths):
    files = [("files", (p.name, p.read_bytes(), "application/fits")) for p in paths]
    return client.post(f"/api/stacks/{sid}/calibration", data={"kind": kind, "rig": "asiair"}, files=files, headers=H("justin"))


def test_lazy_frame_reads_without_os_pread(tmp_path, monkeypatch):
    from engine_helpers import justin_rig as rig_factory
    cal = write_calibration(tmp_path / "c", rig_factory(), n=1)
    frame, _ = _lazy(cal["bias"][0])
    assert frame is not None
    monkeypatch.delattr(os, "pread", raising=False)
    np.testing.assert_array_equal(frame[5:20], load_fits(cal["bias"][0])[0][5:20])
    np.testing.assert_array_equal(frame.load(), load_fits(cal["bias"][0])[0])


def test_bias_dark_flat_masters_and_lights_calibrate_without_os_pread(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    monkeypatch.delattr(os, "pread", raising=False)
    assert not hasattr(os, "pread")
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    rig = justin_rig()
    cal = write_calibration(tmp_path / "c", rig, n=5)
    for kind, key in (("bias", "bias"), ("dark", "darks"), ("flat", "flats")):
        r = _upload_cal(client, sid, kind, cal[key])
        assert r.status_code == 200, (kind, r.status_code, r.text)
    lights = write_lights(tmp_path / "l", rig, 2)
    for p in lights:
        with open(p, "rb") as fh:
            r = client.post(f"/api/stacks/{sid}/subs", data={"rig": "asiair"},
                            files={"file": (p.name, fh, "application/fits")}, headers=H("justin"))
        assert r.status_code in (200, 202), r.text
    engine_routes.wait_ingest()
    engine_routes.wait_recalibrations()
    engine_routes.wait_integrations()
    s = engine_routes._open(sid)
    masters = s.calibration_state()["masters"]
    built = {k for rigs in masters.values() for info in rigs.values() for k in ("bias", "dark", "flat") if info.get(k)}
    folder_kinds = set()
    for d in (s.root / "calib").glob("*/*"):
        for k in ("bias", "dark", "flat"):
            if (d / f"master_{k}.fits").exists():
                folder_kinds.add(k)
    assert folder_kinds == {"bias", "dark", "flat"}, (masters, folder_kinds)
    assert not s.calibration_state()["failed"]
    accepted = [sub for sub in s.m["subs"].values() if sub["status"] == "accepted"]
    assert accepted, s.m["subs"]
    for sub in accepted:
        assert {"bias", "dark", "flat"} <= set(sub.get("calibrated") or []), sub.get("calibrated")


def test_unexpected_calibration_error_is_logged_and_surfaced(tmp_path, monkeypatch, caplog):
    client = _client(tmp_path, monkeypatch)
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    cal = write_calibration(tmp_path / "c", justin_rig(), n=3)

    def boom(*a, **k):
        raise AttributeError("module 'os' has no attribute 'pread'")
    monkeypatch.setattr(engine_routes, "_rebuild_calibration", boom)
    with caplog.at_level(logging.ERROR, logger="stacktogether.engine"):
        r = _upload_cal(client, sid, "bias", cal["bias"])
    assert r.status_code == 500, r.text
    assert "Calibration problem" in r.json()["detail"] and "CalibrationError" not in r.json()["detail"]
    assert any(rec.exc_info and "calibration master build failed" in rec.getMessage() for rec in caplog.records)
    state = engine_routes._open(sid).calibration_state()
    assert state["failed"] is True
    assert state["errors"] and "pread" in state["errors"][0]["message"]

    # deferred (phone) path: the debounced rebuild fails -> recorded, not silently green
    sid2 = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    with open(cal["darks"][0], "rb") as fh:
        r = client.post(f"/api/stacks/{sid2}/subs", data={"rig": "asiair", "frame_type": "dark"},
                        files={"file": ("dark.fits", fh, "application/fits")}, headers=H("justin"))
    assert r.status_code == 200, r.text
    key_member = next(iter(engine_routes._open(sid2).m["members"]))
    with engine_routes._cal_pending_lock:
        pending = [k for k in engine_routes._cal_pending if k[0] == sid2]
    assert pending, "expected a debounced rebuild"
    engine_routes.flush_calibration(*pending[0])
    st2 = engine_routes._open(sid2).calibration_state()
    assert st2["failed"] is True

    from app.party_calibration import apply_build_errors
    summary = {"insufficient": False, "warning": None, "cameras": [{"camera": "X", "status": "sufficient",
               "kinds": [{"kind": "bias", "mark": "check"}, {"kind": "dark", "mark": "cross"}]}]}
    out = apply_build_errors(summary, st2["errors"])
    assert out["build_failed"] and out["insufficient"]
    assert all(k["mark"] == "cross" for k in out["cameras"][0]["kinds"])
    assert "failed" in out["warning"]
    assert key_member is not None
