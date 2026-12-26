"""RC v3 regressions: reference light recalibration on Windows, recalibrate_error surfacing,
mismatched calibration sizes, per-camera failure scoping, host.log calibration logging."""

from __future__ import annotations

import logging
import os
from pathlib import Path

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import engine_routes
from app.engine import session as session_mod
from app.engine.session import StackSession
from engine_helpers import friend_rig, justin_rig, write_calibration, write_lights
from test_stack_api import H, _who


def _client(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_routes, "_PREVIEW_KEY", None)
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    monkeypatch.setattr(engine_routes, "RECALIBRATE_SYNC", True)
    app = FastAPI()
    app.include_router(engine_routes.router)
    app.dependency_overrides[engine_routes.current_member] = _who
    return TestClient(app)


def _lights_then_masters(tmp_path, monkeypatch, held):
    rig = justin_rig(vignetting=0.35)
    cal = write_calibration(tmp_path / "cal", rig, 60.0)
    lights = write_lights(tmp_path / "l", rig, 3)
    s = StackSession.create(tmp_path / "late")
    s.join("justin", "Justin", host=True)
    for p in lights:
        s.add_sub("justin", p)
    ref = s.m["reference"]["sub"]
    # a reader holding the other subs' caches memory-mapped, as a live preview / stack pass would
    for sid in s.accepted_ids():
        held.append(np.load(s._cache_path(sid), mmap_mode="r"))
    s.set_calibration("justin", bias=cal["bias"], darks=cal["darks"], flats=cal["flats"])
    res = s.recalibrate("justin")
    return s, ref, res


def test_reference_light_recalibrates_with_open_memmaps(tmp_path, monkeypatch):
    held = []
    s, ref, res = _lights_then_masters(tmp_path, monkeypatch, held)
    assert ref in s.accepted_ids()
    assert all(sub["calibrated"] == ["bias", "dark", "flat"] for sub in s.m["subs"].values()), \
        {sid: (sub.get("calibrated"), sub.get("recalibrate_error")) for sid, sub in s.m["subs"].items()}
    assert s.m["subs"][ref]["calibrated"] == ["bias", "dark", "flat"]
    state = s.calibration_state()
    assert state["failed"] is False and state["errors"] == []
    for sid in s.accepted_ids():
        assert s._cache_path(sid).exists()
        np.load(s._cache_path(sid))


def test_reference_light_recalibrates_when_windows_refuses_replace(tmp_path, monkeypatch):
    real = session_mod.publish_tmp

    def windows_replace(tmp, dst):
        if Path(dst).parent.name == "cache" and Path(dst).exists():
            raise PermissionError(13, "Access is denied", str(dst), 5)
        return real(tmp, dst)

    monkeypatch.setattr(session_mod, "publish_tmp", windows_replace)
    held = []
    s, ref, res = _lights_then_masters(tmp_path, monkeypatch, held)
    assert all(sub["calibrated"] == ["bias", "dark", "flat"] for sub in s.m["subs"].values()), \
        {sid: (sub.get("calibrated"), sub.get("recalibrate_error")) for sid, sub in s.m["subs"].items()}
    assert not any(sub.get("recalibrate_error") for sub in s.m["subs"].values())
    versioned = [sid for sid, sub in s.m["subs"].items() if sub.get("cache_file")]
    assert versioned, "expected the locked cache to be published under a versioned name"
    for sid in s.accepted_ids():
        arr = np.load(s._cache_path(sid))
        assert np.isfinite(arr).any()
    # the stack still integrates from the versioned caches
    assert (s.root / "outputs" / "master_linear.npy").exists()


def test_recalibrate_error_is_surfaced_and_logged_then_cleared(tmp_path, monkeypatch, caplog):
    rig = justin_rig(vignetting=0.35)
    cal = write_calibration(tmp_path / "cal", rig, 60.0)
    s = StackSession.create(tmp_path / "late")
    s.join("justin", "Justin", host=True)
    for p in write_lights(tmp_path / "l", rig, 3):
        s.add_sub("justin", p)
    s.set_calibration("justin", bias=cal["bias"], darks=cal["darks"], flats=cal["flats"])

    def boom(*a, **k):
        raise PermissionError(13, "Access is denied", "cache\\x.npy", 5)

    monkeypatch.setattr(session_mod, "_write_cache_banded", boom)
    with caplog.at_level(logging.ERROR):
        res = s.recalibrate("justin")
    assert res["recalibrated"] == []
    state = s.calibration_state()
    assert state["failed"] is True
    assert state["errors"] and all("Recalibration failed" in e["message"] for e in state["errors"])
    assert any("recalibration failed for light" in r.getMessage() and r.exc_info for r in caplog.records)

    monkeypatch.undo()
    res = s.recalibrate("justin")
    assert len(res["recalibrated"]) == 3
    assert not any(sub.get("recalibrate_error") for sub in s.m["subs"].values())
    state = s.calibration_state()
    assert state["failed"] is False and state["errors"] == []


def test_host_log_receives_engine_calibration_errors(tmp_path):
    from app.log_redact import configure_app_logging
    from host.core.log import configure_host_log
    # Earlier tests can leave the app stderr handler pointing at a closed capture stream.
    configure_app_logging()
    logs = tmp_path / "logs"
    configure_host_log(logs, [])
    configure_host_log(logs, [])  # second call must not duplicate lines
    log = logging.getLogger("stacktogether.engine")
    try:
        raise ValueError("calibration frames differ in size")
    except ValueError:
        log.exception("calibration master build failed for test")
    logging.getLogger("app.engine.session").error("recalibration failed for light s1")
    for h in logging.getLogger("stacktogether").handlers:
        stream = getattr(h, "stream", None)
        if stream is not None and getattr(stream, "closed", False):
            continue
        h.flush()
    text = (logs / "host.log").read_text()
    assert text.count("calibration master build failed for test") == 1, text
    assert "Traceback" in text and "ValueError: calibration frames differ in size" in text
    assert "recalibration failed for light s1" in text


def _post_cal(client, sid, kind, paths, who="justin"):
    files = [("files", (p.name, p.read_bytes(), "application/fits")) for p in paths]
    return client.post(f"/api/stacks/{sid}/calibration", data={"kind": kind, "rig": "asiair"}, files=files,
                       headers=H(who))


def test_mismatched_dark_is_rejected_before_saving(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    good = write_calibration(tmp_path / "c", justin_rig(), n=3)
    assert _post_cal(client, sid, "dark", good["darks"]).status_code == 200
    odd = write_calibration(tmp_path / "o", friend_rig(), n=1)
    r = _post_cal(client, sid, "dark", odd["darks"])
    assert r.status_code == 422, r.text
    assert "not saved" in r.json()["detail"]
    assert engine_routes._open(sid).calibration_state()["failed"] is False  # a rejected upload does not poison the camera
    s = engine_routes._open(sid)
    stored = list((s.root / "calib").glob("*/*/raw/dark/*.fits"))
    assert len(stored) == 3
    # later good darks still build
    more = write_calibration(tmp_path / "m", justin_rig(), n=2)
    r = _post_cal(client, sid, "dark", more["darks"])
    assert r.status_code == 200, r.text
    assert s.calibration_state()["failed"] is False


def test_mismatched_dark_via_subs_rejected_against_lights(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    for p in write_lights(tmp_path / "l", justin_rig(), 1):
        with open(p, "rb") as fh:
            assert client.post(f"/api/stacks/{sid}/subs", data={"rig": "asiair"},
                               files={"file": (p.name, fh, "application/fits")}, headers=H("justin")).status_code in (200, 202)
    engine_routes.wait_ingest()
    engine_routes.wait_integrations()
    odd = write_calibration(tmp_path / "o", friend_rig(), n=1)
    with open(odd["darks"][0], "rb") as fh:
        r = client.post(f"/api/stacks/{sid}/subs", data={"rig": "asiair", "frame_type": "dark"},
                        files={"file": ("dark.fits", fh, "application/fits")}, headers=H("justin"))
    assert r.status_code == 422, r.text


def test_existing_odd_frame_is_quarantined_on_rebuild(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    good = write_calibration(tmp_path / "c", justin_rig(), n=3)
    assert _post_cal(client, sid, "dark", good["darks"]).status_code == 200
    s = engine_routes._open(sid)
    raw = next((s.root / "calib").glob("*/*/raw"))
    odd = write_calibration(tmp_path / "o", friend_rig(), n=1)["darks"][0]
    (raw / "dark" / "0099.fits").write_bytes(odd.read_bytes())  # bad frame already on disk (older build)
    member = raw.parent.parent.name
    rig = raw.parent.name
    with engine_routes._lock(sid):
        engine_routes._rebuild_calibration(sid, member, rig)
    assert not (raw / "dark" / "0099.fits").exists()
    assert (raw / "quarantine" / "dark" / "0099.fits").exists()
    assert engine_routes._open(sid).calibration_state()["failed"] is False


def test_build_failure_marks_only_failing_camera():
    from app.party_calibration import apply_build_errors
    members = [{"id": 1, "camera": "ZWO ASI2600MC Pro"}, {"id": 2, "camera": "ZWO ASI533MC Pro"}]
    summary = {"insufficient": False, "warning": None, "cameras": [
        {"camera": "ASI2600MC", "status": "sufficient", "kinds": [{"kind": "dark", "mark": "check"}]},
        {"camera": "ASI533MC", "status": "sufficient", "kinds": [{"kind": "dark", "mark": "check"}]},
    ]}
    errors = [{"member": "1", "rig": "asiair", "message": "Calibration failed: frames differ in size"}]
    out = apply_build_errors(summary, errors, members)
    by = {c["camera"]: c for c in out["cameras"]}
    assert all(k["mark"] == "cross" for k in by["ASI2600MC"]["kinds"])
    assert all(k["mark"] == "check" for k in by["ASI533MC"]["kinds"])
    assert by["ASI533MC"]["status"] == "sufficient"


def test_direct_build_session_error_is_recorded_scoped(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    cal = write_calibration(tmp_path / "c", justin_rig(), n=2)

    def boom(*a, **k):
        raise session_mod.SessionError("master build broke", 422)

    monkeypatch.setattr(engine_routes, "_rebuild_calibration", boom)
    r = _post_cal(client, sid, "dark", cal["darks"])
    assert r.status_code == 422
    state = engine_routes._open(sid).calibration_state()
    assert state["failed"] is True
    assert state["errors"][0]["member"] and state["errors"][0]["rig"]
