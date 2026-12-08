"""ASIAIR storage + folder per frame type: validation, persistence, and GET/PUT /api/me/asiair-paths."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import asiair_paths, profile_routes
from app.asiair_paths import PathsError, clean_folder, dumps, loads, normalize
from app.db import Base
from app.models import User
from app.security import user_token


def test_folder_cleanup_and_rejections():
    assert clean_folder("/Autorun/Light/") == "Autorun/Light"
    assert clean_folder("Cal\\Darks 2026\\./-10C") == "Cal/Darks 2026/-10C"
    assert clean_folder("") == "" and clean_folder(None) == ""
    for bad in ("../etc", "a/../../b", "x\ny", "a" * 201, 7):
        with pytest.raises(PathsError):
            clean_folder(bad)


def test_normalize_is_partial_and_validates_drive():
    base = normalize({"light": {"drive": "emmc", "folder": "Autorun/Light"}})
    merged = normalize({"dark": {"drive": "usb", "folder": "Cal/Darks"}}, base)
    assert merged["light"] == {"drive": "emmc", "folder": "Autorun/Light"}
    assert merged["dark"] == {"drive": "usb", "folder": "Cal/Darks"}
    assert merged["flat"] is None and merged["bias"] is None
    assert normalize({"light": {"drive": "Onboard", "folder": "x"}})["light"]["drive"] == "emmc"
    assert normalize({"dark": None}, merged)["dark"] is None
    for bad in ({"tape": None}, {"dark": {"drive": "tape", "folder": "x"}}, {"dark": "Cal"}, ["dark"]):
        with pytest.raises(PathsError):
            normalize(bad)


def test_stored_json_round_trips_and_bad_json_is_unset():
    paths = normalize({"flat": {"drive": "usb", "folder": "Flats/L"}})
    assert loads(dumps(paths)) == paths
    assert dumps(normalize({})) is None
    assert loads(None) == asiair_paths.empty()
    assert loads("{not json") == asiair_paths.empty()
    # One bad slot does not lose the good ones.
    assert loads('{"light": {"drive": "usb", "folder": "L"}, "dark": {"drive": "tape"}}')["light"] == {"drive": "usb", "folder": "L"}


@pytest.fixture()
def api(monkeypatch):
    engine = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    monkeypatch.setattr(profile_routes, "session", Session)
    db = Session()
    me = User(email="me@example.com", password_hash="x", display_name="Me")
    other = User(email="other@example.com", password_hash="x", display_name="Other")
    db.add_all([me, other])
    db.commit()
    app = FastAPI()
    app.include_router(profile_routes.router)
    client = TestClient(app)
    client.me = {"Authorization": f"Bearer {user_token(me.id)}"}
    client.other = {"Authorization": f"Bearer {user_token(other.id)}"}
    client.Session = Session
    client.me_id = me.id
    return client


def test_get_defaults_then_put_persists_per_account(api):
    first = api.get("/api/me/asiair-paths", headers=api.me)
    assert first.status_code == 200
    body = first.json()
    assert body["paths"] == {"light": None, "dark": None, "flat": None, "bias": None}
    assert body["defaults"]["light"] == ["Autorun/Light", "Plan/Light"]
    assert [d["id"] for d in body["drives"]] == ["emmc", "usb", "sd"]

    put = api.put("/api/me/asiair-paths", headers=api.me, json={
        "light": {"drive": "emmc", "folder": "/Autorun/Light/"},
        "dark": {"drive": "usb", "folder": "Cal/Darks"},
        "bias": {"drive": "usb", "folder": "Cal/Bias"},
    })
    assert put.status_code == 200, put.text
    assert put.json()["paths"]["light"] == {"drive": "emmc", "folder": "Autorun/Light"}
    # Partial update keeps the other slots; null goes back to the default.
    put2 = api.put("/api/me/asiair-paths", headers=api.me, json={"flat": {"drive": "usb", "folder": "Cal/Flats"}, "bias": None})
    paths = put2.json()["paths"]
    assert paths["dark"] == {"drive": "usb", "folder": "Cal/Darks"}
    assert paths["flat"] == {"drive": "usb", "folder": "Cal/Flats"}
    assert paths["bias"] is None
    # Persisted on the user row, readable after a fresh session.
    db = api.Session()
    stored = loads(db.get(User, api.me_id).asiair_paths)
    db.close()
    assert stored == paths
    assert api.get("/api/me/asiair-paths", headers=api.me).json()["paths"] == paths
    # Another account is untouched.
    assert api.get("/api/me/asiair-paths", headers=api.other).json()["paths"]["dark"] is None


def test_put_rejects_bad_input_and_needs_sign_in(api):
    assert api.put("/api/me/asiair-paths", headers=api.me, json={"dark": {"drive": "tape", "folder": "x"}}).status_code == 422
    assert api.put("/api/me/asiair-paths", headers=api.me, json={"dark": {"drive": "usb", "folder": "../x"}}).status_code == 422
    assert api.get("/api/me/asiair-paths").status_code == 401
    assert api.put("/api/me/asiair-paths", json={}).status_code == 401


def test_put_notifies_the_host_listener(api):
    seen = []
    asiair_paths.on_change(lambda email, paths: seen.append((email, paths["light"])), key="test")
    try:
        api.put("/api/me/asiair-paths", headers=api.me, json={"light": {"drive": "usb", "folder": "L"}})
    finally:
        asiair_paths._listeners.pop("test", None)
    assert seen == [("me@example.com", {"drive": "usb", "folder": "L"})]


def test_migration_file_adds_the_column():
    from pathlib import Path

    from app.db import _SQLITE_COLUMNS

    sql = (Path(asiair_paths.__file__).resolve().parent.parent / "migrations" / "003_asiair_paths.sql").read_text()
    assert "ALTER TABLE users ADD COLUMN IF NOT EXISTS asiair_paths TEXT" in sql
    assert ("users", "asiair_paths", "TEXT") in _SQLITE_COLUMNS
