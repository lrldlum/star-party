"""Planetarium math, catalog search, and the rule that exact sites stay on the server."""

from __future__ import annotations

import gzip
import json
from datetime import datetime, timedelta, timezone

import pytest
from astropy.coordinates import AltAz, EarthLocation, SkyCoord, TETE
from astropy.time import Time
import astropy.units as u
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.live_view import (
    calibration_marks, centered_frame_corners, frame_pixels, interpret_view, keep_revision,
    mosaic_panels, telemetry_stale, view_request,
)
from app.models import User
from app.planetarium import (
    ObjectCatalog, altaz, altaz_from_ha, chart, coarse_site, figures, gmst_deg, julian_day,
    object_card, rise_transit_set, search, twilight,
)
from app.security import user_token

WHEN = datetime(2026, 6, 21, 6, 0, tzinfo=timezone.utc)
EXACT = (40.31, -75.82)


def _sep_arcmin(lat, lon, when, ra, dec, horizontal):
    place = EarthLocation(lat=lat * u.deg, lon=lon * u.deg, height=0 * u.m)
    moment = Time(when)
    frame = AltAz(obstime=moment, location=place, pressure=0 * u.Pa)
    # Equator-of-date coordinates: the spherical transform, not ICRS precession.
    sky = SkyCoord(ra=ra * u.deg, dec=dec * u.deg, frame=TETE(obstime=moment)).transform_to(frame)
    alt = abs(float(sky.alt.deg) - horizontal["altitude_deg"]) * 60
    daz = abs((float(sky.az.deg) - horizontal["azimuth_deg"] + 180) % 360 - 180) * 60
    return alt, daz


def test_julian_day_and_sidereal_time_agree_with_astropy():
    moment = datetime(2000, 1, 1, 12, tzinfo=timezone.utc)
    assert julian_day(moment) == pytest.approx(2451545.0, abs=1e-6)
    assert gmst_deg(moment) == pytest.approx(280.46061837, abs=1e-4)
    for sample in (moment, WHEN, datetime(2024, 3, 20, 18, 30, tzinfo=timezone.utc)):
        astropy_deg = float(Time(sample).sidereal_time("mean", longitude=0 * u.deg).deg)
        assert abs((gmst_deg(sample) - astropy_deg + 180) % 360 - 180) * 60 < 1


def test_meridian_altitude_and_azimuth():
    alt, az = altaz_from_ha(0, 0, 40)
    assert alt == pytest.approx(50, abs=1 / 60)
    assert az == pytest.approx(180, abs=1 / 60)
    alt, az = altaz_from_ha(0, 40, 40)
    assert alt == pytest.approx(90, abs=1 / 60)
    alt, az = altaz_from_ha(-90, 0, 40)
    assert alt == pytest.approx(0, abs=1 / 60)
    assert az == pytest.approx(90, abs=1 / 60)


def test_altaz_matches_astropy_within_one_arcmin():
    samples = [
        (40.0, -75.0, 83.82, -5.39),
        (51.5, -0.1, 88.79, 7.41),
        (-33.9, 151.2, 201.3, -43.0),
        (0.0, 0.0, 0.0, 0.0),
        (64.0, -21.9, 37.95, 89.26),
    ]
    for lat, lon, ra, dec in samples:
        for hours in (0, 5, 11):
            moment = WHEN + timedelta(hours=hours)
            got = altaz(ra, dec, lat, lon, moment)
            alt_err, az_err = _sep_arcmin(lat, lon, moment, ra, dec, got)
            assert alt_err < 1
            if abs(got["altitude_deg"]) < 89:
                assert az_err < 1


def test_rise_and_set_land_on_the_horizon_within_one_arcmin():
    ra, dec, lat, lon = 83.82, -5.39, 40.0, -75.0
    events = rise_transit_set(ra, dec, lat, lon, WHEN, horizon_deg=0.0)
    assert events["circumpolar"] is None
    for key in ("rise", "set"):
        moment = datetime.fromisoformat(events[key])
        altitude = altaz(ra, dec, lat, lon, moment)["altitude_deg"]
        assert abs(altitude) * 60 < 1
    transit = datetime.fromisoformat(events["transit"])
    assert altaz(ra, dec, lat, lon, transit)["hour_angle_deg"] == pytest.approx(0, abs=0.02)
    # Equatorial star: six sidereal hours from transit to set.
    equatorial = rise_transit_set(0, 0, 40, 0, WHEN, horizon_deg=0.0)
    span = datetime.fromisoformat(equatorial["set"]) - datetime.fromisoformat(equatorial["transit"])
    assert span.total_seconds() == pytest.approx(86164.0905 / 4, rel=1e-6)
    polar = rise_transit_set(0, 80, 40, 0, WHEN)
    assert polar["circumpolar"] == "always" and polar["rise"] is None and polar["set"] is None
    never = rise_transit_set(0, -80, 40, 0, WHEN)
    assert never["circumpolar"] == "never"


def test_twilight_bands_follow_the_sun():
    assert [twilight(v) for v in (10, -1, -8, -15, -30)] == ["day", "civil", "nautical", "astronomical", "night"]


def test_coarse_site_hides_the_exact_point():
    site = coarse_site(*EXACT)
    assert site["coarse"] is True and site["available"] is True
    assert site["latitude"] == 40.5 and site["longitude"] == -76.0
    assert site["latitude"] != EXACT[0] and site["longitude"] != EXACT[1]
    assert coarse_site(None, None) == {"available": False, "coarse": True}


def test_search_finds_catalog_ids_and_proper_names():
    nebula = search("M42", limit=5)
    assert nebula and abs(nebula[0]["ra"] - 83.82) < 0.1 and nebula[0]["kind"] == "deep"
    ngc = search("NGC 1976", limit=3)
    assert ngc and abs(ngc[0]["ra"] - nebula[0]["ra"]) < 0.01
    sirius = search("Sirius", limit=3)
    assert sirius[0]["kind"] == "star" and sirius[0]["magnitude"] < 0
    assert search("", limit=5) == []


def test_missing_expanded_catalog_keeps_the_bundled_search(tmp_path):
    missing = tmp_path / "target_catalog.json.gz"
    catalog = ObjectCatalog([missing])
    assert missing.is_file() is False
    found = search("M42", catalog=catalog)
    assert found and abs(found[0]["ra"] - 83.82) < 0.1
    assert catalog.records()


def test_expanded_catalog_is_searched_when_present(tmp_path):
    path = tmp_path / "target_catalog.json.gz"
    row = [["SP-TEST 1"], ["Test Nebula"], 10.5, 20.25, "HII", 12.0]
    with gzip.open(path, "wt") as handle:
        json.dump({"rows": [row]}, handle)
    catalog = ObjectCatalog([path])
    found = search("Test Nebula", catalog=catalog)
    assert found and found[0]["name"] == "SP-TEST 1" and found[0]["ra"] == 10.5
    assert search("Test Nebula", catalog=ObjectCatalog([])) == []


def test_object_card_has_rise_set_and_no_exact_site():
    card = object_card("M42", *EXACT, WHEN)
    assert card["altitude_deg"] is not None and card["rise"] and card["transit"] and card["set"]
    encoded = json.dumps(card)
    assert "40.31" not in encoded and "-75.82" not in encoded
    assert "latitude" not in card and "longitude" not in card
    missing = object_card("M42", None, None, WHEN)
    assert missing["altitude_deg"] is None and missing["site_available"] is False


def test_figures_include_orion_and_the_milky_way():
    art = figures()
    orion = next(row for row in art["constellations"] if row["name"] == "Orion")
    assert len(orion["lines"]) >= 6 and len(orion["label"]) == 2
    assert art["milky_way"] and len(art["milky_way"][0]) >= 2
    encoded = json.dumps(art)
    assert "latitude" not in encoded and "longitude" not in encoded


def test_chart_uses_the_cell_and_ignores_passed_coordinates():
    payload = chart(*EXACT, WHEN)
    encoded = json.dumps(payload)
    assert "40.31" not in encoded and "-75.82" not in encoded
    assert payload["site"] == {"available": True, "coarse": True, "latitude": 40.5, "longitude": -76.0}
    assert payload["twilight"] in {"day", "civil", "nautical", "astronomical", "night"}
    names = {row["name"] for row in payload["bodies"]}
    assert {"sun", "moon", "jupiter"} <= names
    assert chart(None, None, WHEN)["site"] == {"available": False, "coarse": True}


def test_view_switching_fallback_and_personal_selection():
    personal = view_request("stack1", "personal")
    assert personal["ready"] is False and personal["reason"] == "select-rig-filter-channel"
    ready = view_request("stack1", "personal", rig="newt", filter_name="Ha", channel="Ha")
    assert ready["ready"] is True and "rig=newt" in ready["url"] and "filter=Ha" in ready["url"]
    assert view_request("stack1", "global")["url"].endswith("/views/global")
    assert view_request("stack1", "coverage")["url"].endswith("/views/coverage")
    processed = view_request("stack1", "global", processed=True, enhance_url=None)
    assert processed["reason"] == "not-processed"
    shown = view_request("stack1", "global", processed=True, enhance_url="/api/stacks/stack1/enhance/preview.jpg?v=3")
    assert shown["url"].endswith("v=3")
    fallback = interpret_view(200, "image/png", "current-stack")
    assert fallback["ok"] and fallback["fallback"] and "current stack" in fallback["message"]
    assert interpret_view(404, "application/json", None, "registered frames are unavailable")["unavailable"]
    assert interpret_view(403, "application/json", None)["permission"] is False
    assert interpret_view(200, "application/json", None)["catalog"] is True
    assert keep_revision(4, 5) and not keep_revision(5, 4) and keep_revision(None, 1)
    now = datetime(2026, 6, 21, tzinfo=timezone.utc)
    assert telemetry_stale({"age_s": 121, "updated_at": now.isoformat()}, now)
    assert not telemetry_stale({"age_s": 10, "updated_at": now.isoformat()}, now)


def test_fov_rectangle_covers_the_image_and_mosaic_panels_tile():
    width, height = 200.0, 100.0
    corners = centered_frame_corners(83.82, -5.39, 0, 2, 1)
    pixels = frame_pixels(corners, 83.82, -5.39, width, height, 2, 1, 0)
    assert pixels[0] == pytest.approx((0, 0), abs=0.05)
    assert pixels[1] == pytest.approx((width, 0), abs=0.05)
    assert pixels[2] == pytest.approx((width, height), abs=0.05)
    assert pixels[3] == pytest.approx((0, height), abs=0.05)
    turned = frame_pixels(centered_frame_corners(83.82, -5.39, 90, 2, 1), 83.82, -5.39, width, height, 2, 1, 0)
    assert turned[0][0] != pytest.approx(0, abs=1)
    panels = mosaic_panels("2x2", 1.5, 1.0)
    assert len(panels) == 4
    offsets = {(round(p["d_xi_deg"], 5), round(p["d_eta_deg"], 5)) for p in panels}
    assert offsets == {(-0.75, 0.5), (0.75, 0.5), (-0.75, -0.5), (0.75, -0.5)}
    assert mosaic_panels("panel B", 1, 1)[0]["label"] == "panel B"
    assert mosaic_panels(None, 1, 1) == []


def test_calibration_badges_for_auto_and_real_masters():
    assert calibration_marks({"flat": True, "dark": True}, {"active": True}) == ["Real calibration"]
    assert calibration_marks({"flat": False}, {"active": True}) == []
    assert "Auto-calibrated" not in calibration_marks({}, {"active": True})
    assert calibration_marks({"flat": True, "bias": True}, {"active": False}) == ["Real calibration"]
    assert calibration_marks({}, {}) == []


def test_sky_routes_do_not_echo_exact_coordinates(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    from app.config import get_settings
    from app import sky_routes

    get_settings.cache_clear()
    engine = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    monkeypatch.setattr(sky_routes, "session", Session)
    db = Session()
    user = User(email="observer@example.com", password_hash="x", display_name="Observer",
                latitude=EXACT[0], longitude=EXACT[1])
    stranger = User(email="no-site@example.com", password_hash="x", display_name="No site")
    db.add_all([user, stranger])
    db.commit()
    app = FastAPI()
    app.include_router(sky_routes.router)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {user_token(user.id)}"}
    bare = {"Authorization": f"Bearer {user_token(stranger.id)}"}
    try:
        assert client.get("/api/sky/chart").status_code == 401
        leaked = client.get("/api/sky/chart", params={"lat": 12.34567, "lon": 8.76543, "at": WHEN.isoformat()}, headers=headers)
        assert leaked.status_code == 200, leaked.text
        body = leaked.text
        for secret in ("40.31", "-75.82", "12.34567", "8.76543"):
            assert secret not in body
        assert leaked.json()["site"]["latitude"] == 40.5
        assert leaked.json()["site"]["longitude"] == -76.0
        found = client.get("/api/sky/search", params={"q": "M42"}, headers=headers)
        assert found.status_code == 200 and found.json()["results"][0]["ra"] == pytest.approx(83.82, abs=0.1)
        assert "40.31" not in found.text
        card = client.get("/api/sky/object", params={"q": "Sirius", "at": WHEN.isoformat()}, headers=headers)
        assert card.status_code == 200, card.text
        assert "latitude" not in card.json()["object"]
        assert "40.31" not in card.text and "-75.82" not in card.text
        assert card.json()["object"]["altitude_deg"] is not None
        empty = client.get("/api/sky/object", params={"q": "M42"}, headers=bare)
        assert empty.status_code == 200 and empty.json()["object"]["altitude_deg"] is None
        art = client.get("/api/sky/figures", headers=headers)
        assert art.status_code == 200 and any(row["name"] == "Orion" for row in art.json()["constellations"])
        stars = client.get("/api/sky/stars", params={"max_mag": 1}, headers=headers)
        assert stars.status_code == 200 and stars.json()["count"] >= 1
        deep = client.get("/api/sky/deep", params={"min_arcmin": 60, "limit": 400}, headers=headers)
        assert deep.status_code == 200 and any(abs(row["ra"] - 83.82) < 0.1 for row in deep.json()["objects"])
        assert client.get("/api/sky/object", params={"q": "not-a-real-object-xyz"}, headers=headers).status_code == 404
    finally:
        db.close()
        engine.dispose()
