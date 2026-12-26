"""First accepted light preview: persist once, never overwrite, Windows-safe replace, 200/404."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import engine_routes
from app.engine import atomic_io
from app.engine.first_sub_preview import first_sub_preview_path, persist_first_sub_preview
from app.engine.session import StackSession
from engine_helpers import justin_rig, write_lights
from test_stack_api import H, _upload, _who


def _client(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_routes, "_PREVIEW_KEY", None)
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    app = FastAPI()
    app.include_router(engine_routes.router)
    app.dependency_overrides[engine_routes.current_member] = _who
    return TestClient(app)


def test_first_light_writes_preview_and_later_subs_do_not_overwrite(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    created = client.post("/api/stacks", json={"name": "M42 first", "party_id": 91}, headers=H("justin")).json()
    sid = created["id"]
    lights = write_lights(tmp_path / "lights", justin_rig(), 3)

    empty = client.get(f"/api/stacks/{sid}", headers=H("justin")).json()
    assert empty["first_sub_preview_available"] is False
    token = engine_routes.live_preview_token(sid)
    assert client.get(f"/api/stacks/{sid}/first-sub-preview?t={token}").status_code == 404

    rec = _upload(client, sid, "justin", lights[0]).json()
    assert rec["sub"]["status"] == "accepted"
    landed = first_sub_preview_path(engine_routes.stacks_root() / sid)
    assert landed.is_file(), "Sub #1 preview must land with the first accepted light"
    status = client.get(f"/api/stacks/{sid}", headers=H("justin")).json()
    assert status["first_sub_preview_available"] is True
    assert status["first_sub_preview_url"]
    assert status["compare_mode"] == "first-sub"
    path = first_sub_preview_path(engine_routes.stacks_root() / sid)
    assert path.is_file()
    first_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    first_mtime = path.stat().st_mtime_ns

    img = client.get(status["first_sub_preview_url"])
    assert img.status_code == 200
    assert img.headers["content-type"] == "image/jpeg"
    assert hashlib.sha256(img.content).hexdigest() == first_hash

    for light in lights[1:]:
        assert _upload(client, sid, "justin", light).json()["sub"]["status"] == "accepted"
    later = first_sub_preview_path(engine_routes.stacks_root() / sid)
    assert hashlib.sha256(later.read_bytes()).hexdigest() == first_hash
    assert later.stat().st_mtime_ns == first_mtime
    again = client.get(f"/api/stacks/{sid}", headers=H("justin")).json()
    assert again["counts"]["accepted"] == 3
    assert again["first_sub_preview_available"] is True


def test_first_sub_preview_endpoint_404_without_token_or_stack(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    created = client.post("/api/stacks", json={"name": "Empty"}, headers=H("justin")).json()
    sid = created["id"]
    token = engine_routes.live_preview_token(sid)
    assert client.get(f"/api/stacks/{sid}/first-sub-preview").status_code == 404
    assert client.get(f"/api/stacks/{sid}/first-sub-preview?t=bad").status_code == 404
    assert client.get(f"/api/stacks/{sid}/first-sub-preview?t={token}").status_code == 404
    assert client.get("/api/stacks/ffffffffffff/first-sub-preview?t=x").status_code == 404


def test_first_sub_preview_uses_windows_safe_atomic_replace(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    created = client.post("/api/stacks", json={"name": "Atomic"}, headers=H("justin")).json()
    sid = created["id"]
    lights = write_lights(tmp_path / "one", justin_rig(), 1)
    assert _upload(client, sid, "justin", lights[0]).json()["sub"]["status"] == "accepted"

    root = engine_routes.stacks_root() / sid
    dest = first_sub_preview_path(root)
    assert dest.is_file()
    dest.unlink()
    session = StackSession(root)
    session.m.pop("first_sub_preview", None)
    real = os.replace
    calls = {"n": 0}

    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] <= 3:
            raise PermissionError(13, "Access is denied", str(dst), 5)
        return real(src, dst)

    monkeypatch.setattr(atomic_io.os, "replace", flaky)
    written = persist_first_sub_preview(session)
    assert written is not None and Path(written).is_file()
    assert calls["n"] >= 4
