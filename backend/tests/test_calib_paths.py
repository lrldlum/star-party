"""Calibration and light paths must stay inside the session.

These fail while a crafted rig is accepted, a collapsed ``.`` / ``..`` is created, a
``calib`` symlink is followed, or ``POST /join`` turns SessionError into a 500.
"""

from __future__ import annotations

import numpy as np
import pytest
from astropy.io import fits
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app import engine_routes
from app.engine.session import SessionError, StackSession


def _who(request: Request) -> dict:
    uid = request.headers.get("x-test-user")
    if not uid:
        from fastapi import HTTPException
        raise HTTPException(401, "Sign in first.")
    return {"id": uid, "name": "Member"}


def _client(tmp_path, monkeypatch):
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    app = FastAPI()
    app.include_router(engine_routes.router)
    app.dependency_overrides[engine_routes.current_member] = _who
    return TestClient(app)


def _fits_bytes() -> bytes:
    import io
    buf = io.BytesIO()
    fits.PrimaryHDU(np.zeros((2, 2), np.uint16)).writeto(buf)
    return buf.getvalue()


def _session(tmp_path) -> StackSession:
    s = StackSession.create(tmp_path / "sess", name="IC 342", session_id="abc123abc123")
    s.join("1", "Justin", host=True)
    return s


def test_subs_rejects_a_parent_directory_rig_instead_of_accepting_it(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_routes, "ASYNC_INGEST", True)
    client = _client(tmp_path, monkeypatch)
    sid = client.post("/api/stacks", json={}, headers={"x-test-user": "1"}).json()["id"]
    response = client.post(
        f"/api/stacks/{sid}/subs",
        data={"rig": "../.."},
        files={"file": ("light.fits", _fits_bytes(), "application/fits")},
        headers={"x-test-user": "1"},
    )
    assert response.status_code == 422, response.text
    assert response.json().get("processing") is not True


def test_add_sub_and_load_calibration_reject_an_unsanitized_rig(tmp_path):
    s = _session(tmp_path)
    with pytest.raises(SessionError):
        s.add_sub("1", tmp_path / "missing.fits", rig="../..")
    with pytest.raises(SessionError):
        s._load_calibration("1", "..")


def test_dot_and_dotdot_rigs_do_not_create_a_collapsed_calib_dir(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    created = client.post("/api/stacks", json={}, headers={"x-test-user": "1"})
    assert created.status_code == 200, created.text
    sid = created.json()["id"]
    body = _fits_bytes()
    for rig in ("..", "."):
        response = client.post(
            f"/api/stacks/{sid}/calibration",
            data={"kind": "bias", "rig": rig},
            files=[("files", ("bias.fits", body, "application/fits"))],
            headers={"x-test-user": "1"},
        )
        assert response.status_code == 422, response.text
    root = tmp_path / "stacks" / sid
    assert not (root / "calib" / "raw").exists()
    assert not (root / "calib" / "1" / "raw").exists()


def test_a_calib_symlink_outside_the_session_is_not_a_place_to_write(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "secret.txt"
    secret.write_text("keep")
    s = _session(tmp_path)
    calib = s.root / "calib"
    if calib.exists():
        calib.rmdir() if calib.is_dir() and not calib.is_symlink() else calib.unlink()
    calib.symlink_to(outside, target_is_directory=True)
    with pytest.raises(SessionError):
        s._calib_dir("1", "asiair")
    assert secret.read_text() == "keep"
    assert not (outside / "1").exists()


def test_synthetic_builders_reject_a_rig_that_leaves_the_session(tmp_path):
    from app.engine.calibration import CalibrationSet

    s = _session(tmp_path)
    outside = tmp_path / "secret.txt"
    outside.write_text("keep")
    with pytest.raises(SessionError):
        s.build_autocal("1", "../..")
    with pytest.raises(SessionError):
        s._load_synthetic(CalibrationSet(), "1", "..")
    with pytest.raises(SessionError):
        s._split_cal_kinds("1", "..", CalibrationSet())
    assert outside.read_text() == "keep"


def test_join_with_a_crafted_member_id_is_422_not_500(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    sid = client.post("/api/stacks", json={}, headers={"x-test-user": "1"}).json()["id"]
    response = client.post(f"/api/stacks/{sid}/join", headers={"x-test-user": "../evil"})
    assert response.status_code == 422, response.text
    assert response.status_code != 500
