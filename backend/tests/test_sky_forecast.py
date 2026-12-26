"""Sky forecast: score, moon and darkness, cache, and a source that does not answer.

Fixtures under tests/fixtures/sky are recorded responses. Nothing here opens a socket.
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import Party, PartyMember, Target, User, utcnow
from app.security import user_token
from app.sky import cache as sky_cache
from app.sky.ephemeris import darkness_and_moon, hourly, sun_moon_at
from app.sky.forecast import build_forecast
from app.sky.score import WEIGHTS, rating_for, score_hour
from app.sky.sources import USER_AGENT, default_http_get

FIXTURES = Path(__file__).parent / "fixtures" / "sky"
METEO = json.loads((FIXTURES / "open_meteo.json").read_text())
TIMER = json.loads((FIXTURES / "7timer.json").read_text())
WHEN = datetime(2026, 12, 6, 22, 0, tzinfo=timezone.utc)
# London, where 22:00 UTC in December is astronomical night.
SITE = (51.5, -0.1)


@pytest.fixture(autouse=True)
def _clear_sky_cache():
    sky_cache.clear_memory()
    yield
    sky_cache.clear_memory()


def _http(fail=()):
    calls = []

    def http_get(url, params):
        calls.append(url)
        if "open-meteo" in url and "open-meteo" in fail:
            raise TimeoutError("timed out")
        if "7timer" in url and "7timer" in fail:
            raise TimeoutError("timed out")
        if "open-meteo" in url:
            return METEO
        if "7timer" in url:
            return TIMER
        raise AssertionError(url)

    http_get.calls = calls
    return http_get


def _forecast(tmp_path, http_get=None, clock=0.0, **kw):
    return build_forecast(
        *SITE, now=WHEN, nights=1, http_get=http_get or _http(), cache_dir=tmp_path, clock=clock, **kw,
    )


def test_weights_sum_to_100():
    assert sum(WEIGHTS.values()) == 100
    assert set(WEIGHTS) == {"cloud", "seeing", "transparency", "dew", "wind", "moon", "darkness"}


def test_score_clear_dark_night_is_green():
    # Hand check: cloud quality 0.92275, seeing and transparency 6/7, everything else 1.
    # 34*0.92275 + 14*(6/7)*2 + 38 = 93.37, no cap.
    row = score_hour(
        cloud_cover=10, cloud_cover_low=0, cloud_cover_mid=5, cloud_cover_high=10,
        relative_humidity=60, dew_point_c=1, temperature_c=8,
        wind_speed_ms=3, wind_gusts_ms=5, seeing=2, transparency=2,
        moon_altitude_deg=-5, moon_illumination=0.2, sun_altitude_deg=-40,
    )
    assert row["score"] == 93 and row["rating"] == "green" and row["degraded"] is False
    assert row["factors"]["cloud"] == pytest.approx(0.923, abs=1e-3)
    assert row["factors"]["seeing"] == pytest.approx(6 / 7, abs=1e-3)


def test_score_overcast_and_daytime_are_red():
    overcast = score_hour(
        cloud_cover=100, cloud_cover_low=100, cloud_cover_mid=100, cloud_cover_high=100,
        relative_humidity=50, dew_point_c=0, temperature_c=10,
        wind_speed_ms=2, wind_gusts_ms=3, seeing=1, transparency=1,
        moon_altitude_deg=-20, moon_illumination=0, sun_altitude_deg=-40,
    )
    assert overcast["score"] <= 39 and overcast["rating"] == "red"
    day = score_hour(
        cloud_cover=0, cloud_cover_low=0, cloud_cover_mid=0, cloud_cover_high=0,
        relative_humidity=40, dew_point_c=-5, temperature_c=15,
        wind_speed_ms=2, wind_gusts_ms=3, seeing=1, transparency=1,
        moon_altitude_deg=-10, moon_illumination=0, sun_altitude_deg=30,
    )
    assert day["score"] <= 10 and day["rating"] == "red"
    assert rating_for(70) == "green" and rating_for(69) == "yellow" and rating_for(39) == "red"


def test_score_missing_factors_are_dropped_and_cannot_fake_a_clear_sky():
    partial = score_hour(
        cloud_cover=0, cloud_cover_low=0, cloud_cover_mid=0, cloud_cover_high=0,
        relative_humidity=40, dew_point_c=0, temperature_c=10,
        wind_speed_ms=2, wind_gusts_ms=3, seeing=None, transparency=None,
        moon_altitude_deg=-10, moon_illumination=0, sun_altitude_deg=-40,
    )
    assert partial["degraded"] is True and partial["factors"]["seeing"] is None
    assert partial["score"] == 100 and partial["rating"] == "green"  # cloud is still observed
    blind = score_hour(sun_altitude_deg=-40, moon_altitude_deg=-10, moon_illumination=0)
    assert blind["degraded"] is True and blind["score"] == 69 and blind["rating"] == "yellow"


def test_full_and_new_moon_and_sun_against_a_low_precision_almanac():
    full = sun_moon_at(0, 0, datetime(2000, 1, 21, 4, 40, tzinfo=timezone.utc))
    assert full["moon_illumination"] > 0.98
    assert full["moon_phase_name"] == "full"
    assert 0.47 <= full["moon_phase"] <= 0.53
    new = sun_moon_at(0, 0, datetime(2000, 1, 6, 18, 14, tzinfo=timezone.utc))
    assert new["moon_illumination"] < 0.05
    assert new["moon_phase_name"] == "new"
    # Meeus low-precision sun, independent of astropy. Agree within a degree.
    for moment, lat, lon in (
        (datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc), 51.5, -0.1),
        (datetime(2026, 6, 21, 12, 0, tzinfo=timezone.utc), 40.0, -74.0),
        (datetime(2000, 1, 21, 4, 40, tzinfo=timezone.utc), 0.0, 0.0),
    ):
        got = sun_moon_at(lat, lon, moment)["sun_altitude_deg"]
        assert abs(got - _meeus_sun_alt(lat, lon, moment)) < 1.0


def test_full_moon_rises_near_sunset_and_winter_has_a_dark_window():
    # 15:00 local (20:00 UTC) on the 2000-01-21 full moon, 40°N 74°W. The moon
    # rises as the sun sets; the two crossings fall within 90 minutes.
    start = datetime(2000, 1, 21, 20, 0, tzinfo=timezone.utc)
    moments = [start + timedelta(minutes=10 * i) for i in range(18 * 6)]
    rows = hourly(40.0, -74.0, moments)
    sunset = _crossing(moments, [r["sun_altitude_deg"] for r in rows], downward=True)
    moonrise = _crossing(moments, [r["moon_altitude_deg"] for r in rows], downward=False)
    assert sunset is not None and moonrise is not None
    assert abs((sunset - moonrise).total_seconds()) < 90 * 60
    winter = darkness_and_moon(40.0, -74.0, datetime(2026, 12, 21, 16, 0, tzinfo=timezone.utc), 20)
    assert winter["windows"], winter
    span = _hours(winter["windows"][0])
    assert span > 8
    # Arctic midnight sun: no astronomical night.
    summer = darkness_and_moon(70.0, 0.0, datetime(2026, 6, 21, 0, 0, tzinfo=timezone.utc), 24)
    assert summer["windows"] == []


def test_recorded_fixtures_score_a_dark_hour_and_a_target_altitude(tmp_path):
    out = _forecast(tmp_path, ra=83.82, dec=-5.39)
    assert out["source_status"] == {"open_meteo": "ok", "7timer": "ok", "ephemeris": "ok"}
    assert out["cached"] is False and out["degraded"] is False
    assert "Open-Meteo.com" in out["attribution"][0]["text"]
    hour = out["hours"][0]
    assert hour["time"] == "2026-12-06T22:00:00Z"
    assert hour["cloud_cover"] == 10 and hour["seeing"] == 2 and hour["transparency"] == 2
    assert hour["visibility_m"] == 40000 and hour["dew_spread_c"] == 7
    assert hour["lifted_index"] == -1
    assert hour["sun_altitude_deg"] < -18
    assert hour["score"] >= 70 and hour["rating"] == "green"
    assert isinstance(hour["target_altitude_deg"], float)
    assert -90 <= hour["target_altitude_deg"] <= 90
    plain = _forecast(tmp_path / "b", clock=0.0)
    assert plain["hours"][0]["target_altitude_deg"] is None
    assert plain["target"] is None


def test_cache_hit_miss_and_expiry_use_the_rounded_cell(tmp_path):
    http = _http()
    first = build_forecast(51.51, -0.14, now=WHEN, nights=1, http_get=http, cache_dir=tmp_path, clock=1_000.0)
    assert first["cached"] is False and len(http.calls) == 2
    assert first["location"]["rounded_latitude"] == 51.5
    assert first["location"]["rounded_longitude"] == -0.1
    # Same 0.1° cell, including after the memory cache is dropped: the disk entry hits.
    sky_cache.clear_memory()
    second = build_forecast(51.46, -0.11, now=WHEN, nights=1, http_get=http, cache_dir=tmp_path, clock=1_100.0)
    assert second["cached"] is True and len(http.calls) == 2 and second["cache_age_s"] == pytest.approx(100, abs=0.1)
    # 51.55 rounds to 51.6, a different cell.
    third = build_forecast(51.55, -0.1, now=WHEN, nights=1, http_get=http, cache_dir=tmp_path, clock=1_100.0)
    assert third["cached"] is False and len(http.calls) == 4
    assert third["location"]["rounded_latitude"] == 51.6
    # An hour later the successful entry is stale.
    stale = build_forecast(51.5, -0.1, now=WHEN, nights=1, http_get=http, cache_dir=tmp_path, clock=1_000.0 + 3601)
    assert stale["cached"] is False and len(http.calls) == 6
    assert list(tmp_path.glob("*.json"))  # files live only under the cache dir this test owns
    for path in tmp_path.glob("*"):
        path.unlink()
    assert list(tmp_path.iterdir()) == []


def test_a_down_source_nulls_its_fields_and_the_other_still_scores(tmp_path):
    http = _http(fail={"7timer"})
    out = _forecast(tmp_path, http_get=http)
    assert out["source_status"]["7timer"] == "down" and out["source_error"]["7timer"] == "timeout"
    assert out["source_status"]["open_meteo"] == "ok" and out["degraded"] is True
    hour = out["hours"][0]
    assert hour["seeing"] is None and hour["transparency"] is None and hour["lifted_index"] is None
    assert hour["cloud_cover"] == 10 and hour["temperature_2m"] == 8
    assert hour["score"] is not None and hour["degraded"] is True
    assert http.calls.count(next(u for u in http.calls if "7timer" in u)) == 1

    both = _forecast(tmp_path / "down", http_get=_http(fail={"open-meteo", "7timer"}), clock=0.0)
    assert both["source_status"]["open_meteo"] == "down" and both["source_status"]["7timer"] == "down"
    assert both["source_status"]["ephemeris"] == "ok"
    dark = both["hours"][0]
    assert dark["cloud_cover"] is None and dark["seeing"] is None and dark["temperature_2m"] is None
    assert dark["visibility_m"] is None and dark["wind_gusts_ms"] is None
    assert dark["sun_altitude_deg"] is not None and dark["moon_illumination"] is not None
    assert dark["score"] is not None and dark["rating"] != "green"
    # A failed fetch is retried after 10 minutes, not held for the full hour.
    http2 = _http(fail={"7timer"})
    build_forecast(*SITE, now=WHEN, nights=1, http_get=http2, cache_dir=tmp_path / "short", clock=0.0)
    build_forecast(*SITE, now=WHEN, nights=1, http_get=http2, cache_dir=tmp_path / "short", clock=100.0)
    assert len(http2.calls) == 2
    build_forecast(*SITE, now=WHEN, nights=1, http_get=http2, cache_dir=tmp_path / "short", clock=601.0)
    assert len(http2.calls) == 4


def test_user_agent_timeout_and_a_single_attempt(monkeypatch):
    seen = {}

    class Resp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"hourly": {"time": []}}

    class Client:
        def __init__(self, timeout=None, headers=None, follow_redirects=None):
            seen["headers"] = headers
            seen["timeout"] = timeout

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, params=None):
            seen["url"] = url
            seen["params"] = params
            return Resp()

    monkeypatch.setattr("app.sky.sources.httpx.Client", Client)
    default_http_get("https://api.open-meteo.com/v1/forecast", {"latitude": 1})
    assert seen["headers"]["User-Agent"] == USER_AGENT
    assert seen["timeout"].connect == 5.0
    assert "StarParty" in USER_AGENT


def test_forecast_routes_use_the_party_location(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    from app.config import get_settings
    from app import sky_routes

    get_settings.cache_clear()
    http = _http()
    monkeypatch.setattr("app.sky.sources.default_http_get", http)
    engine = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    monkeypatch.setattr(sky_routes, "session", Session)
    db = Session()
    host = User(email="host@example.com", password_hash="x", display_name="Host", latitude=41.0, longitude=-70.0)
    guest = User(email="guest@example.com", password_hash="x", display_name="Guest")
    outsider = User(email="out@example.com", password_hash="x", display_name="Out")
    db.add_all([host, guest, outsider])
    db.commit()
    target = Target(name="M42", center_ra=83.82, center_dec=-5.39)
    db.add(target)
    db.commit()
    party = Party(host_user_id=host.id, status="live", night_label="Dec 6", vote_closes_at=utcnow(),
                  target_id=target.id, latitude=51.5, longitude=-0.1)
    bare = Party(host_user_id=host.id, status="live", night_label="no site", vote_closes_at=utcnow())
    db.add_all([party, bare])
    db.commit()
    db.add(PartyMember(party_id=party.id, user_id=host.id))
    db.add(PartyMember(party_id=party.id, user_id=guest.id))
    db.commit()
    app = FastAPI()
    app.include_router(sky_routes.router)
    client = TestClient(app)
    host_h = {"Authorization": f"Bearer {user_token(host.id)}"}
    guest_h = {"Authorization": f"Bearer {user_token(guest.id)}"}
    out_h = {"Authorization": f"Bearer {user_token(outsider.id)}"}

    assert client.get("/api/sky/forecast", params={"lat": 51.5, "lon": -0.1}).status_code == 401
    free = client.get("/api/sky/forecast", params={"lat": 51.5, "lon": -0.1, "nights": 1}, headers=host_h)
    assert free.status_code == 200, free.text
    assert free.json()["source_status"]["ephemeris"] == "ok"
    assert len(free.json()["hours"]) == 24
    assert "Open-Meteo.com" in free.json()["attribution"][0]["text"]
    assert client.get("/api/sky/forecast", params={"lat": 51.5, "lon": -0.1, "ra": 10}, headers=host_h).status_code == 422

    denied = client.get(f"/api/parties/{party.id}/sky/forecast", headers=out_h)
    assert denied.status_code == 403
    assert client.get("/api/parties/999/sky/forecast", headers=host_h).status_code == 404
    got = client.get(f"/api/parties/{party.id}/sky/forecast", params={"nights": 1}, headers=guest_h)
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["location"]["source"] == "party"
    assert body["location"]["latitude"] == 51.5 and body["location"]["longitude"] == -0.1
    assert body["target"]["ra"] == pytest.approx(83.82) and body["target"]["name"] == "M42"
    assert isinstance(body["hours"][0]["target_altitude_deg"], float)
    # No party site: the host's saved location is the fallback. This host's site is not the fixture cell,
    # so give the bare party the host coordinates the fixture was recorded for by clearing party coords
    # and pointing the host at the fixture site.
    host.latitude, host.longitude = 51.5, -0.1
    db.commit()
    fell = client.get(f"/api/parties/{bare.id}/sky/forecast", params={"nights": 1}, headers=host_h)
    assert fell.status_code == 200, fell.text
    assert fell.json()["location"]["source"] == "host"
    assert fell.json()["location"]["latitude"] is None and fell.json()["location"]["longitude"] is None
    assert fell.json()["site"]["latitude"] is None and fell.json()["site"]["longitude"] is None
    db.add(PartyMember(party_id=bare.id, user_id=guest.id))
    db.commit()
    guest_fell = client.get(f"/api/parties/{bare.id}/sky/forecast", params={"nights": 1}, headers=guest_h)
    assert guest_fell.status_code == 200, guest_fell.text
    guest_loc = guest_fell.json()["location"]
    guest_site = guest_fell.json()["site"]
    assert guest_loc["source"] == "host"
    assert guest_loc["latitude"] is None and guest_loc["longitude"] is None
    assert guest_loc.get("rounded_latitude") is None and guest_loc.get("rounded_longitude") is None
    assert guest_site["latitude"] is None and guest_site["longitude"] is None
    blob = guest_fell.text
    assert "51.5" not in blob and "-0.1" not in blob
    host.latitude = host.longitude = None
    bare.latitude = bare.longitude = None
    db.commit()
    missing = client.get(f"/api/parties/{bare.id}/sky/forecast", headers=host_h)
    assert missing.status_code == 422
    db.close()


def _crossing(moments, alts, downward: bool):
    for i in range(len(moments) - 1):
        a0, a1 = alts[i], alts[i + 1]
        if a0 == 0 or (a0 > 0) != (a1 > 0):
            going_down = a1 < a0
            if going_down == downward:
                frac = 0 if a1 == a0 else (0 - a0) / (a1 - a0)
                return moments[i] + (moments[i + 1] - moments[i]) * frac
    return None


def _hours(window: dict) -> float:
    start = datetime.fromisoformat(window["start"])
    end = datetime.fromisoformat(window["end"])
    return (end - start).total_seconds() / 3600


def _meeus_sun_alt(lat_deg: float, lon_deg: float, when: datetime) -> float:
    """Low-precision solar altitude (Meeus). The test oracle, not the implementation."""
    origin = datetime(2000, 1, 1, 12, tzinfo=timezone.utc)
    n = (when - origin).total_seconds() / 86400.0
    mean_lon = math.radians((280.460 + 0.9856474 * n) % 360.0)
    anomaly = math.radians((357.528 + 0.9856003 * n) % 360.0)
    ecl = mean_lon + math.radians(1.915 * math.sin(anomaly) + 0.020 * math.sin(2 * anomaly))
    eps = math.radians(23.439 - 0.0000004 * n)
    ra = math.atan2(math.cos(eps) * math.sin(ecl), math.cos(ecl))
    dec = math.asin(math.sin(eps) * math.sin(ecl))
    gmst = (18.697374558 + 24.06570982441908 * n) % 24.0
    lst = math.radians((gmst * 15.0 + lon_deg) % 360.0)
    ha = lst - ra
    lat = math.radians(lat_deg)
    alt = math.asin(math.sin(lat) * math.sin(dec) + math.cos(lat) * math.cos(dec) * math.cos(ha))
    return math.degrees(alt)
