"""Rigs on the Profile: CRUD, validation, computed optics, presets, privacy, rig snapshots on subs."""

from __future__ import annotations

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import rigs as R
from app import rigs_routes
from app.db import Base
from app.models import User

JUSTIN = {"name": "Backyard Newt", "camera": {"model": "ZWO ASI2600MC Pro", "color": "osc", "pixel_um": 3.76,
                                             "width_px": 6248, "height_px": 4176},
          "telescope": {"model": "Justin's 600 mm Newtonian (150 mm f/4)", "aperture_mm": 150, "focal_mm": 600},
          "mount": {"model": "ZWO AM5"}, "reducer": {"model": "None", "factor": 1.0}, "binning": "1x1"}


def test_computed_optics_match_the_formulas():
    c = R.computed(R.validate(JUSTIN))
    assert c["effective_focal_mm"] == 600 and c["f_ratio"] == 4.0
    assert c["image_scale_arcsec_px"] == pytest.approx(1.2926, abs=1e-3)  # 206.265 * 3.76 / 600
    assert c["fov_arcmin"][0] == pytest.approx(134.6, abs=0.2) and c["fov_arcmin"][1] == pytest.approx(90.0, abs=0.2)
    red = R.computed(R.validate({**JUSTIN, "reducer": {"factor": 0.8}, "binning": 2}))
    assert red["effective_focal_mm"] == 480 and red["f_ratio"] == 3.2
    assert red["image_scale_arcsec_px"] == pytest.approx(206.265 * 3.76 * 2 / 480, abs=1e-3)
    assert red["binned_px"] == [3124, 2088]
    assert red["fov_arcmin"][0] > c["fov_arcmin"][0]  # reducer widens the field


def test_sensor_mm_and_px_fill_each_other():
    s = R.validate({**JUSTIN, "camera": {"pixel_um": 3.76, "sensor_w_mm": 23.5, "sensor_h_mm": 15.7}})
    assert s["camera"]["width_px"] == 6250 and s["camera"]["color"] == "osc"
    s = R.validate(JUSTIN)
    assert s["camera"]["sensor_w_mm"] == pytest.approx(23.49, abs=0.01) and s["binning"] == 1


@pytest.mark.parametrize("patch,msg", [
    ({"name": ""}, "Rig name is required"),
    ({"camera": {"pixel_um": 3.76}}, "sensor size"),
    ({"camera": {**JUSTIN["camera"], "pixel_um": 0}}, "Pixel size"),
    ({"camera": {**JUSTIN["camera"], "color": "rgb"}}, "OSC"),
    ({"telescope": {"aperture_mm": 150}}, r"Focal length \(mm\) is required"),
    ({"telescope": {"aperture_mm": 150, "focal_mm": -5}}, "Focal length"),
    ({"reducer": {"factor": 5}}, "Reducer"),
    ({"binning": "5x5"}, "Binning"),
    ({"binning": "abc"}, "Binning"),
])
def test_validation_messages(patch, msg):
    with pytest.raises(R.RigError, match=msg):
        R.validate({**JUSTIN, **patch})


def test_presets_search():
    p = R.search_presets("2600mc")
    assert p["camera"][0]["model"] == "ZWO ASI2600MC Pro" and p["camera"][0]["sensor_w_mm"] == pytest.approx(23.49, abs=0.01)
    assert R.search_presets("justin", "telescope")["telescope"][0]["focal_mm"] == 600
    assert R.search_presets("", "reducer")["reducer"][1]["factor"] == 0.8
    assert set(R.search_presets("am5")) == {"camera", "telescope", "mount", "reducer"}


@pytest.fixture()
def client():
    engine = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    with Session() as db:
        db.add_all([User(email="j@x", password_hash="x", display_name="Justin"),
                    User(email="a@x", password_hash="x", display_name="Amy")])
        db.commit()

    def get_db():
        with Session() as db:
            yield db

    def uid(request: Request) -> int:
        u = request.headers.get("x-test-user")
        if not u:
            raise HTTPException(401, "Sign in first.")
        return int(u)

    app = FastAPI()
    app.include_router(rigs_routes.router)
    app.dependency_overrides[rigs_routes.get_db] = get_db
    app.dependency_overrides[rigs_routes.current_user_id] = uid
    c = TestClient(app)
    c.Session = Session
    return c


J, A = {"x-test-user": "1"}, {"x-test-user": "2"}


def test_crud_default_duplicate(client):
    assert client.get("/api/me/rigs").status_code == 401
    r1 = client.post("/api/me/rigs", json=JUSTIN, headers=J)
    assert r1.status_code == 201 and r1.json()["is_default"]  # first rig is the default
    assert r1.json()["computed"]["label"].startswith("600 mm f/4.0")
    r2 = client.post("/api/me/rigs", json={**JUSTIN, "name": "Grab and go", "binning": 2}, headers=J).json()
    assert not r2["is_default"]
    dup = client.post(f"/api/me/rigs/{r1.json()['id']}/duplicate", headers=J)
    assert dup.status_code == 201 and dup.json()["name"] == "Copy of Backyard Newt" and not dup.json()["is_default"]
    up = client.put(f"/api/me/rigs/{r2['id']}", json={**JUSTIN, "name": "Grab and go", "reducer": {"factor": 0.8}}, headers=J)
    assert up.status_code == 200 and up.json()["computed"]["effective_focal_mm"] == 480
    assert client.put(f"/api/me/rigs/{r2['id']}", json={**JUSTIN, "binning": 9}, headers=J).status_code == 422
    d = client.post(f"/api/me/rigs/{r2['id']}/default", headers=J).json()
    assert d["is_default"]
    rigs = client.get("/api/me/rigs", headers=J).json()["rigs"]
    assert [r["name"] for r in rigs][0] == "Grab and go" and sum(r["is_default"] for r in rigs) == 1
    gone = client.delete(f"/api/me/rigs/{r2['id']}", headers=J).json()
    assert gone["default"] == r1.json()["id"]  # the next rig takes over as default
    assert len(client.get("/api/me/rigs", headers=J).json()["rigs"]) == 2


def test_rigs_are_private(client):
    rid = client.post("/api/me/rigs", json=JUSTIN, headers=J).json()["id"]
    assert client.get("/api/me/rigs", headers=A).json()["rigs"] == []
    for method, url in (("get", f"/api/me/rigs/{rid}"), ("put", f"/api/me/rigs/{rid}"), ("delete", f"/api/me/rigs/{rid}"),
                        ("post", f"/api/me/rigs/{rid}/duplicate"), ("post", f"/api/me/rigs/{rid}/default")):
        kw = {"json": JUSTIN} if method == "put" else {}
        assert getattr(client, method)(url, headers=A, **kw).status_code == 404, url
    with client.Session() as db:
        with pytest.raises(HTTPException):
            rigs_routes.user_rig_snapshot(db, 2, rid)  # Amy can't attach Justin's rig to her subs
        snap = rigs_routes.user_rig_snapshot(db, 1, None)
    assert snap["name"] == "Backyard Newt" and snap["image_scale_arcsec_px"] == pytest.approx(1.293, abs=1e-3)
    assert "user_id" not in snap and "mount" not in snap  # only gear and optics travel with subs


def test_presets_and_compute_routes(client):
    assert client.get("/api/rigs/presets?q=edgehd&kind=telescope").json()["telescope"][0]["focal_mm"] == 2032
    assert client.get("/api/rigs/presets?kind=lens").status_code == 400
    c = client.post("/api/rigs/compute", json=JUSTIN).json()
    assert c["computed"]["f_ratio"] == 4.0
    assert client.post("/api/rigs/compute", json={**JUSTIN, "camera": {}}).status_code == 422


def test_limit(client, monkeypatch):
    monkeypatch.setattr(rigs_routes, "MAX_RIGS", 2)
    client.post("/api/me/rigs", json=JUSTIN, headers=J)
    rid = client.post("/api/me/rigs", json=JUSTIN, headers=J).json()["id"]
    assert client.post("/api/me/rigs", json=JUSTIN, headers=J).status_code == 409
    assert client.post(f"/api/me/rigs/{rid}/duplicate", headers=J).status_code == 409
