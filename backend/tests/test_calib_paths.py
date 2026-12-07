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


def _stack(client) -> str:
    created = client.post("/api/stacks", json={}, headers={"x-test-user": "1"})
    assert created.status_code == 200, created.text
    return created.json()["id"]


def _manifest(tmp_path, sid: str) -> dict:
    import json
    return json.loads((tmp_path / "stacks" / sid / "manifest.json").read_text())


def _stream_names(tmp_path, sid: str) -> list[str]:
    incoming = tmp_path / "stacks" / sid / "incoming"
    if not incoming.is_dir():
        return []
    return [path.name for path in incoming.iterdir() if path.name.startswith("stream-")]


@pytest.mark.parametrize("rig", ["../..", "/etc/passwd", "\x00"])
def test_plan_apply_to_and_stream_reject_a_rig_that_is_not_a_name(tmp_path, monkeypatch, rig):
    client = _client(tmp_path, monkeypatch)
    sid = _stack(client)
    plan = client.post(
        f"/api/stacks/{sid}/calibration/plan",
        json={"kind": "bias", "rig": rig, "headers": []},
        headers={"x-test-user": "1"},
    )
    assert plan.status_code == 422, plan.text
    chosen = client.post(
        f"/api/stacks/{sid}/calibration/apply_to",
        json={"apply_to": "existing", "rig": rig},
        headers={"x-test-user": "1"},
    )
    assert chosen.status_code == 422, chosen.text
    stored = (_manifest(tmp_path, sid).get("calibration_apply") or {}).get("1") or {}
    assert rig not in stored
    started = client.post(
        f"/api/stacks/{sid}/subs/stream",
        json={"upload_id": "u1", "filename": "light.fits", "size": 2, "rig": rig},
        headers={"x-test-user": "1"},
    )
    assert started.status_code == 422, started.text
    assert _stream_names(tmp_path, sid) == []


def test_stream_complete_removes_its_files_when_the_light_is_refused(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    sid = _stack(client)
    started = client.post(
        f"/api/stacks/{sid}/subs/stream",
        json={"upload_id": "u2", "filename": "light.fits", "size": 2, "rig": "asiair"},
        headers={"x-test-user": "1"},
    )
    assert started.status_code == 200, started.text
    token = started.json()["token"]
    appended = client.put(
        f"/api/stacks/{sid}/subs/stream/{token}",
        content=b"xx",
        headers={"x-test-user": "1", "Upload-Offset": "0", "Content-Length": "2"},
    )
    assert appended.status_code == 200, appended.text
    done = client.post(f"/api/stacks/{sid}/subs/stream/{token}/complete", headers={"x-test-user": "1"})
    assert done.status_code in {415, 422}, done.text
    assert _stream_names(tmp_path, sid) == []


def test_an_empty_stream_is_removed_when_complete_is_still_short(tmp_path, monkeypatch):
    """Start leaves an empty .meta and .stream. Complete's 409 is before the cleanup, so they stayed."""
    client = _client(tmp_path, monkeypatch)
    sid = _stack(client)
    started = client.post(
        f"/api/stacks/{sid}/subs/stream",
        json={"upload_id": "empty", "filename": "light.fits", "size": 8, "rig": "asiair"},
        headers={"x-test-user": "1"},
    )
    assert started.status_code == 200, started.text
    assert _stream_names(tmp_path, sid)
    done = client.post(
        f"/api/stacks/{sid}/subs/stream/{started.json()['token']}/complete",
        headers={"x-test-user": "1"},
    )
    assert done.status_code == 409, done.text
    assert _stream_names(tmp_path, sid) == []


def test_a_partial_stream_stays_when_complete_asks_for_the_rest(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    sid = _stack(client)
    started = client.post(
        f"/api/stacks/{sid}/subs/stream",
        json={"upload_id": "part", "filename": "light.fits", "size": 4, "rig": "asiair"},
        headers={"x-test-user": "1"},
    )
    assert started.status_code == 200, started.text
    token = started.json()["token"]
    appended = client.put(
        f"/api/stacks/{sid}/subs/stream/{token}",
        content=b"ab",
        headers={"x-test-user": "1", "Upload-Offset": "0", "Content-Length": "2"},
    )
    assert appended.status_code == 200, appended.text
    done = client.post(f"/api/stacks/{sid}/subs/stream/{token}/complete", headers={"x-test-user": "1"})
    assert done.status_code == 409, done.text
    assert _stream_names(tmp_path, sid)


def test_a_host_415_on_put_removes_the_empty_stream(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    sid = _stack(client)
    started = client.post(
        f"/api/stacks/{sid}/subs/stream",
        json={"upload_id": "bad", "filename": "light.fits", "size": 2, "rig": "asiair"},
        headers={"x-test-user": "1"},
    )
    assert started.status_code == 200, started.text
    assert _stream_names(tmp_path, sid)
    monkeypatch.setenv("HOST_MODE", "1")
    token = started.json()["token"]
    rejected = client.put(
        f"/api/stacks/{sid}/subs/stream/{token}",
        content=b"xx",
        headers={"x-test-user": "1", "Upload-Offset": "0", "Content-Length": "2"},
    )
    assert rejected.status_code == 415, rejected.text
    assert _stream_names(tmp_path, sid) == []


def test_a_blank_rig_is_the_default_on_every_route(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    sid = _stack(client)
    headers = {"x-test-user": "1"}
    light = client.post(
        f"/api/stacks/{sid}/subs",
        data={"rig": ""},
        files={"file": ("light.fits", _fits_bytes(), "application/fits")},
        headers=headers,
    )
    assert light.status_code == 200, light.text
    assert light.json()["sub"]["rig"] == "default"
    bias = client.post(
        f"/api/stacks/{sid}/calibration",
        data={"kind": "bias", "rig": ""},
        files=[("files", ("bias.fits", _fits_bytes(), "application/fits"))],
        headers=headers,
    )
    assert bias.status_code == 200, bias.text
    assert bias.json()["rig"] == "default"
    auto = client.post(
        f"/api/stacks/{sid}/calibration/autocal",
        json={"rig": "", "enabled": False},
        headers=headers,
    )
    assert auto.status_code == 200, auto.text
    assert "default" in (_manifest(tmp_path, sid).get("autocal") or {}).get("1", {})
    reused = client.post(
        f"/api/stacks/{sid}/calibration/reuse",
        json={"rig": "   ", "header": "not a fits header"},
        headers=headers,
    )
    assert reused.status_code == 200, reused.text
    assert reused.json()["reused"] == []
    chosen = client.post(
        f"/api/stacks/{sid}/calibration/apply_to",
        json={"apply_to": "future", "rig": ""},
        headers=headers,
    )
    assert chosen.status_code == 200, chosen.text
    assert chosen.json()["rig"] == "default"
    started = client.post(
        f"/api/stacks/{sid}/subs/stream",
        json={"upload_id": "blank", "filename": "light.fits", "size": 2, "rig": ""},
        headers=headers,
    )
    assert started.status_code == 200, started.text


def test_join_with_a_crafted_member_id_is_422_not_500(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    sid = client.post("/api/stacks", json={}, headers={"x-test-user": "1"}).json()["id"]
    response = client.post(f"/api/stacks/{sid}/join", headers={"x-test-user": "../evil"})
    assert response.status_code == 422, response.text
    assert response.status_code != 500
