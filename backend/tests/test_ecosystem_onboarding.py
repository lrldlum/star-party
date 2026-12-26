"""Mandatory ecosystem / rig onboarding and the imaging-ecosystem registry."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import onboarding_routes
from app.db import Base
from app.ecosystems import (
    adapter_for,
    apply_smb_config,
    get_ecosystem,
    labels_for,
    list_ecosystems,
    require_ecosystem,
    smb_hints,
)
from app.models import User
from app.onboarding import status_for
from app.security import hash_password, user_token

RIG = {
    "name": "Backyard Newt",
    "camera": {"model": "ZWO ASI2600MC Pro", "color": "osc", "pixel_um": 3.76, "width_px": 6248, "height_px": 4176},
    "telescope": {"model": "Newtonian", "aperture_mm": 150, "focal_mm": 600},
    "mount": {"model": "AM5"},
    "reducer": {"model": "None", "factor": 1.0},
    "binning": 1,
}

EXPECTED = {
    "asiair", "stellavita", "stellarmate",
    "nina", "apt", "eagle", "kstars", "indigo", "sharpcap",
}


def test_registry_lists_every_supported_ecosystem():
    ids = {item["id"] for item in list_ecosystems()}
    assert ids == EXPECTED
    assert adapter_for("asiair") == "smb"
    assert adapter_for("stellavita") == "smb"
    assert adapter_for("stellarmate") == "smb"
    assert adapter_for("nina") == "folder"
    assert adapter_for("apt") == "folder"
    assert adapter_for("eagle") == "folder"
    assert adapter_for("nina", "smb") == "smb"
    assert labels_for("nina")["connect_short"] == "Watch N.I.N.A. Folder"
    assert labels_for("stellavita")["connect_short"] == "Connect StellaVita"
    assert labels_for(None)["connect"] == "Connect to ASIAIR"
    assert smb_hints("asiair")["share_names"] == ["EMMC Images", "Udisk Images", "Images", "Samba"]
    untouched = apply_smb_config({"scan_interval_s": 12}, None)
    assert "share_names" not in untouched
    asiair = apply_smb_config({"scan_interval_s": 12}, "asiair")
    assert "share_names" not in asiair
    stellavita = apply_smb_config({}, "stellavita")
    assert stellavita["share_names"] == smb_hints("stellavita")["share_names"]
    with pytest.raises(Exception):
        require_ecosystem("not-a-rig")
    with pytest.raises(Exception):
        require_ecosystem("seestar")
    assert get_ecosystem("seestar") is None
    assert get_ecosystem("NINA")["id"] == "nina"


@pytest.fixture()
def client(monkeypatch):
    engine = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    with Session() as db:
        db.add(User(email="alex@example.com", password_hash=hash_password("secret-secret"), display_name="Alex", share_consent=True))
        db.commit()

    monkeypatch.setattr("app.db.session", lambda: Session())
    app = FastAPI()
    app.include_router(onboarding_routes.router)
    c = TestClient(app)
    c.Session = Session
    c.headers_user = {"Authorization": f"Bearer {user_token(1)}"}
    return c


def test_onboarding_is_required_until_ecosystem_and_rig_are_saved(client):
    assert client.get("/api/ecosystems").status_code == 200
    assert {row["id"] for row in client.get("/api/ecosystems").json()["ecosystems"]} == EXPECTED
    assert client.get("/api/me/onboarding").status_code == 401
    first = client.get("/api/me/onboarding", headers=client.headers_user)
    assert first.status_code == 200
    assert first.json()["required"] is True
    assert first.json()["reason"] == "ecosystem"

    missing_rig = client.put("/api/me/onboarding", headers=client.headers_user, json={"ecosystem_id": "stellarmate"})
    assert missing_rig.status_code == 422

    saved = client.put(
        "/api/me/onboarding",
        headers=client.headers_user,
        json={"ecosystem_id": "nina", "rig": RIG},
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["required"] is False
    assert body["ecosystem_id"] == "nina"
    assert body["adapter"] == "folder"
    assert body["labels"]["connect_short"] == "Watch N.I.N.A. Folder"
    assert body["rig"]["name"] == "Backyard Newt"

    again = client.get("/api/me/onboarding", headers=client.headers_user).json()
    assert again["required"] is False and again["has_rig"] is True

    bad = client.put("/api/me/onboarding", headers=client.headers_user, json={"ecosystem_id": "hubble", "rig": RIG})
    assert bad.status_code == 422
    dropped = client.put("/api/me/onboarding", headers=client.headers_user, json={"ecosystem_id": "seestar", "rig": RIG})
    assert dropped.status_code == 422


def test_onboarding_rejects_camera_string_with_422(client):
    bad = client.put(
        "/api/me/onboarding",
        headers=client.headers_user,
        json={"ecosystem_id": "asiair", "rig": {**RIG, "camera": "ZWO ASI2600MC Pro"}},
    )
    assert bad.status_code == 422, bad.text
    assert "camera must be an object" in bad.json()["detail"]


def test_status_for_needs_both_ecosystem_and_rig(client):
    with client.Session() as db:
        user = db.get(User, 1)
        status = status_for(db, user)
        assert status["required"] is True
        user.ecosystem_id = "asiair"
        db.commit()
        status = status_for(db, user)
        assert status["required"] is True and status["reason"] == "rig"
