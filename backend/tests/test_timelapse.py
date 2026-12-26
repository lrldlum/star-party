"""Night Emergence: keyframe cadence, HUD/credits, export endpoints, and few-sub nights."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from PIL import Image

from app import engine_routes
from app.engine.timelapse import (
    EARLY_MILESTONES,
    MAX_KEYFRAMES,
    capture_keyframe,
    credits_from_manifest,
    current_status,
    load_index,
    planned_milestones,
    render_credit_card,
    render_hud_frame,
    render_timelapse,
    should_capture_keyframe,
)
from app.timelapse_routes import router as timelapse_router
from engine_helpers import justin_rig, write_lights


def _who(request: Request) -> dict:
    uid = request.headers.get("x-test-user")
    if not uid:
        from fastapi import HTTPException

        raise HTTPException(401, "Sign in first.")
    return {"id": uid, "name": uid.title()}


@pytest.fixture()
def render_env(monkeypatch):
    monkeypatch.setenv("TIMELAPSE_SYNC", "1")
    monkeypatch.setenv("TIMELAPSE_DURATION_S", "1.2")
    monkeypatch.setenv("TIMELAPSE_FPS", "8")
    monkeypatch.setenv("TIMELAPSE_WIDTH", "640")
    monkeypatch.setenv("TIMELAPSE_HEIGHT", "360")


@pytest.fixture()
def client(tmp_path, monkeypatch, render_env):
    monkeypatch.setattr(engine_routes, "_PREVIEW_KEY", None)
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    app = FastAPI()
    app.include_router(engine_routes.router)
    app.include_router(timelapse_router)
    app.dependency_overrides[engine_routes.current_member] = _who
    return TestClient(app)


def H(user):
    return {"x-test-user": user}


def _upload(client, sid, user, path):
    with open(path, "rb") as fh:
        return client.post(f"/api/stacks/{sid}/subs", files={"file": (path.name, fh, "application/fits")}, headers=H(user))


def _stack_with_lights(client, tmp_path, n: int):
    lights = write_lights(tmp_path / "l", justin_rig(), n)
    created = client.post("/api/stacks", json={"name": "M42 · Orion Nebula"}, headers=H("justin")).json()
    sid = created["id"]
    for path in lights:
        assert _upload(client, sid, "justin", path).json()["sub"]["status"] == "accepted"
    return sid, Path(os.environ["STACKS_DIR"]) / sid


def test_keyframe_cadence_hits_early_subs_then_log_spacing_and_stays_capped():
    captured: list[int] = []
    for n in range(1, 241):
        if should_capture_keyframe(n, captured):
            captured.append(n)
    for milestone in EARLY_MILESTONES:
        assert milestone in captured
    assert captured[0] == 1
    planned = planned_milestones(240)
    assert planned[0] == 1 and planned[-1] == 240
    assert set(EARLY_MILESTONES).issubset(planned)
    assert len(planned) <= MAX_KEYFRAMES + 8
    # Logarithmic: later gaps grow instead of capturing every sub.
    gaps = [b - a for a, b in zip(planned, planned[1:])]
    assert max(gaps) > 1
    assert planned_milestones(1) == [1]
    assert planned_milestones(2) == [1, 2]


def test_hud_and_credit_card_draw_target_counters_and_rigs():
    source = Image.new("RGB", (320, 240), (40, 20, 60))
    hud = render_hud_frame(source, target="M42 · Orion Nebula", subs=7, integration_s=420, width=640, height=360)
    assert hud.size == (640, 360)
    # HUD bars darken the top and bottom edges relative to the source plate.
    assert hud.getpixel((20, 8)) != hud.getpixel((320, 180))
    credits = render_credit_card(
        target="M42 · Orion Nebula",
        credits=[{"username": "Justin", "rig": "ASI2600MC · Newtonian", "frames": 12}],
        width=640,
        height=360,
        subs=12,
        integration_s=720,
    )
    empty = render_credit_card(target="M42 · Orion Nebula", credits=[], width=640, height=360, subs=12, integration_s=720)
    assert credits.size == (640, 360)
    assert credits.tobytes() != empty.tobytes()
    rows = credits_from_manifest({
        "members": {"justin": {"name": "Justin"}},
        "subs": {
            "a": {"status": "accepted", "member": "justin", "rig": "Newton", "header": {"exptime": 60}},
            "b": {"status": "rejected", "member": "justin", "header": {"exptime": 60}},
        },
    })
    assert rows[0]["username"] == "Justin" and rows[0]["frames"] == 1 and rows[0]["rig"] == "Newton"


def test_live_stack_captures_keyframes_on_the_emergence_cadence(client, tmp_path):
    sid, root = _stack_with_lights(client, tmp_path, 3)
    index = load_index(root)
    subs = [row["subs"] for row in index["keyframes"]]
    assert 1 in subs and 2 in subs and 3 in subs
    for row in index["keyframes"]:
        path = root / "outputs" / "timelapse" / "keyframes" / row["file"]
        assert path.is_file() and path.stat().st_size > 32
        with Image.open(path) as im:
            im.load()
            assert im.format == "JPEG"


def test_export_endpoint_download_headers_and_few_subs(client, tmp_path):
    sid, root = _stack_with_lights(client, tmp_path, 2)
    started = client.post(f"/api/stacks/{sid}/timelapse", headers=H("justin"))
    assert started.status_code == 200, started.text
    status = client.get(f"/api/stacks/{sid}/timelapse", headers=H("justin"))
    assert status.status_code == 200, status.text
    body = status.json()
    assert body["ready"] is True
    assert body["state"] == "ready"
    assert body["download_url"] == f"/api/stacks/{sid}/timelapse/download"
    download = client.get(body["download_url"], headers=H("justin"))
    assert download.status_code == 200, download.text
    disp = download.headers.get("content-disposition", "")
    assert "attachment" in disp
    assert "night-emergence" in disp
    assert download.headers.get("content-type") in {"video/mp4", "video/webm", "image/webp", "image/gif", "application/zip"}
    assert len(download.content) > 32
    if download.headers.get("content-type") == "video/mp4":
        assert download.content[4:8] == b"ftyp"
    assert current_status(root)["ready"] is True
    leftovers = list((root / "outputs" / "timelapse").glob("night-emergence-*"))
    assert leftovers == []


def test_one_sub_export_still_renders(client, tmp_path):
    sid, _root = _stack_with_lights(client, tmp_path, 1)
    started = client.post(f"/api/stacks/{sid}/timelapse", headers=H("justin"))
    assert started.status_code == 200, started.text
    assert started.json()["ready"] is True
    download = client.get(f"/api/stacks/{sid}/timelapse/download", headers=H("justin"))
    assert download.status_code == 200
    assert "attachment" in download.headers.get("content-disposition", "")


def test_ffmpeg_absent_falls_back_without_crashing(tmp_path, monkeypatch, render_env):
    monkeypatch.setattr("app.engine.timelapse.ffmpeg_available", lambda: False)
    root = tmp_path / "stack"
    (root / "outputs").mkdir(parents=True)
    preview = Image.new("RGB", (160, 120), (12, 24, 48))
    preview.save(root / "outputs" / "preview.png")
    (root / "manifest.json").write_text(
        '{"id":"abc","name":"M31","subs":{"a":{"status":"accepted","member":"amy","header":{"exptime":30}}}}',
        encoding="utf-8",
    )
    capture_keyframe(root, subs=1, integration_s=30, image=preview, force=True)
    status = render_timelapse(root, target="M31", credits=[{"username": "Amy", "rig": "RedCat", "frames": 1}])
    assert status["ready"] is True
    assert status["format"] in {"webp", "gif", "zip"}
    assert status["ffmpeg"] is False


def test_export_requires_stack_membership(client, tmp_path):
    sid, _root = _stack_with_lights(client, tmp_path, 1)
    denied = client.post(f"/api/stacks/{sid}/timelapse", headers=H("amy"))
    assert denied.status_code == 403
    missing = client.get(f"/api/stacks/{sid}/timelapse/download", headers=H("justin"))
    assert missing.status_code == 409


def test_party_timelapse_export_and_download(tmp_path, monkeypatch, render_env):
    db_path = tmp_path / "party-timelapse.sqlite"
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(db_path.resolve()))
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("STACK_BACKEND", "cpu")
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    from app.config import get_settings
    from app.db import init_db
    from app.main import app

    get_settings.cache_clear()
    init_db()
    client = TestClient(app)
    try:
        _party_timelapse_flow(client, tmp_path)
    finally:
        from app import db as dbmod

        dbmod.SessionLocal = None
        get_settings.cache_clear()


def _party_timelapse_flow(client, tmp_path):
    signup = client.post("/api/auth/signup", json={
        "email": "host-night@example.com", "password": "correct-horse",
        "display_name": "Justin", "share_consent": True,
    })
    assert signup.status_code == 200, signup.text
    token = signup.json().get("token") or signup.json().get("access_token")
    assert token
    auth = {"Authorization": f"Bearer {token}"}
    party = client.post("/api/parties", json={"target": {"name": "M42", "ra": 83.8, "dec": -5.4}}, headers=auth)
    assert party.status_code == 200, party.text
    pid = party.json()["id"] if "id" in party.json() else party.json()["party"]["id"]
    created = client.post("/api/stacks", json={"name": "M42", "party_id": pid}, headers=auth)
    assert created.status_code == 200, created.text
    sid = created.json()["id"]
    lights = write_lights(tmp_path / "party-lights", justin_rig(), 2)
    for path in lights:
        with open(path, "rb") as fh:
            uploaded = client.post(f"/api/stacks/{sid}/subs", files={"file": (path.name, fh, "application/fits")}, headers=auth)
        assert uploaded.status_code == 200, uploaded.text
    started = client.post(f"/api/parties/{pid}/timelapse", headers=auth)
    assert started.status_code == 200, started.text
    assert started.json()["ready"] is True
    download = client.get(f"/api/parties/{pid}/timelapse/download", headers=auth)
    assert download.status_code == 200, download.text
    assert "attachment" in download.headers.get("content-disposition", "")
    assert "night-emergence" in download.headers.get("content-disposition", "")
    outsider = client.post("/api/auth/signup", json={
        "email": "guest-night@example.com", "password": "correct-horse",
        "display_name": "Eve", "share_consent": True,
    })
    other = {"Authorization": f"Bearer {outsider.json().get('token') or outsider.json().get('access_token')}"}
    assert client.get(f"/api/parties/{pid}/timelapse", headers=other).status_code == 403
