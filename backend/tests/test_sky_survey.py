"""DSS/HiPS survey cutouts: URL params, cache, offline fallback, and the signed-in route."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import sky_routes
from app.sky import survey


JPEG = b"\xff\xd8\xff\xd9fake-dss"


def setup_function():
    survey.clear_cache()


def test_clamp_and_hips_params():
    cut = survey.clamp_cutout(83.82, -5.39, 2.4, 640, 480)
    params = survey.hips2fits_params(cut)
    assert params["hips"] == "CDS/P/DSS2/color" and params["projection"] == "TAN"
    assert params["format"] == "jpg" and params["ra"] == 83.82
    try:
        survey.clamp_cutout(400, 0, 1, 64, 64)
        raise AssertionError("ra out of range must fail")
    except ValueError:
        pass


def test_fetch_uses_cache_and_falls_back(monkeypatch):
    calls = {"n": 0}

    def fake(url, params):
        calls["n"] += 1
        assert "hips2fits" in url and params["hips"] == survey.HIPS
        return JPEG

    first = survey.fetch_cutout(83.82, -5.39, 2.0, 64, 64, http_get=fake)
    second = survey.fetch_cutout(83.82, -5.39, 2.0, 64, 64, http_get=fake)
    assert first == JPEG and second == JPEG and calls["n"] == 1

    def boom(url, params):
        raise TimeoutError("offline")

    survey.clear_cache()
    assert survey.fetch_cutout(83.82, -5.39, 2.0, 64, 64, http_get=boom) is None


def test_survey_disabled(monkeypatch):
    monkeypatch.setenv("STARPARTY_SKY_SURVEY", "0")
    assert survey.fetch_cutout(83.82, -5.39, 2.0, 64, 64, http_get=lambda u, p: JPEG) is None


def test_survey_route_jpeg_and_offline(monkeypatch):
    app = FastAPI()
    app.include_router(sky_routes.router)

    class Dummy:
        def close(self):
            return None

    monkeypatch.setattr(sky_routes, "session", lambda: Dummy())
    monkeypatch.setattr(sky_routes, "_viewer", lambda db, request: object())
    monkeypatch.setattr(survey, "fetch_cutout", lambda *a, **k: JPEG)
    client = TestClient(app)
    ok = client.get("/api/sky/survey", params={"ra": 83.82, "dec": -5.39, "fov": 2.4, "width": 64, "height": 48})
    assert ok.status_code == 200 and ok.headers["content-type"].startswith("image/jpeg")
    assert ok.content == JPEG and ok.headers["X-Sky-Survey"] == survey.HIPS

    monkeypatch.setattr(survey, "fetch_cutout", lambda *a, **k: None)
    down = client.get("/api/sky/survey", params={"ra": 83.82, "dec": -5.39, "fov": 2.4})
    assert down.status_code == 503 and down.json()["fallback"] == "starfield"

    bad = client.get("/api/sky/survey", params={"ra": 83.82, "dec": -5.39, "fov": 0.001})
    assert bad.status_code == 422
