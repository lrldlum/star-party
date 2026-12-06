"""Bortle on the profile: SQM table, manual override, and the profile / member / rig payloads."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import bortle, party_routes, profile_routes
from app.bortle import BortleError, apply_bortle_update, bortle_card, bortle_from_sqm, mcd_to_sqm, sqm_from_cities
from app.db import Base
from app.models import Party, PartyMember, User, utcnow
from app.party_logic import _party_members_basic, create_party
from app.security import user_token
from app.serialize import user_public

# (sqm, bortle) on each published edge, and just below it.
EDGES = [
    (22.00, 1), (21.99, 1), (21.98, 2),
    (21.89, 2), (21.88, 3),
    (21.69, 3), (21.68, 4),
    (21.25, 4), (21.24, 5),
    (20.49, 5), (20.48, 6),
    (19.50, 6), (19.49, 7),
    (18.94, 7), (18.93, 8),
    (18.38, 8), (18.37, 9),
    (16.00, 9),
]


@pytest.mark.parametrize("sqm,klass", EDGES)
def test_bortle_from_sqm_edges(sqm, klass):
    assert bortle_from_sqm(sqm) == klass


def test_zero_artificial_brightness_is_a_magnitude_22_sky():
    assert mcd_to_sqm(0) == pytest.approx(22.0, abs=0.01)
    # A bright sky (about 20 mcd/m² artificial) is far from pristine.
    assert mcd_to_sqm(20) < 19


def test_population_model_city_versus_empty_ocean():
    city = [(40.75, -73.98, 19_000_000)]
    assert sqm_from_cities(40.75, -73.98, []) == pytest.approx(22.0)
    assert bortle_from_sqm(sqm_from_cities(40.75, -73.98, city)) == 9
    # Far from that one city the glow is gone.
    assert sqm_from_cities(0, -150, city) > 21.5
    nyc, ocean = bortle.estimate(40.75, -73.98), bortle.estimate(0, -150)
    assert nyc[1] >= 8 and nyc[0] < 18
    assert ocean[1] <= 2 and ocean[0] >= 21.9
    assert bortle.estimate(51.51, -0.13)[1] >= 8
    # The model has no terrain: Mauna Kea is darker than Manhattan, not a class-1 claim.
    assert bortle.estimate(19.82, -155.47)[1] < nyc[1]


def test_sqm_beats_manual_and_manual_beats_the_estimate():
    user = User(email="a@example.com", password_hash="x", display_name="Ada", latitude=40.75, longitude=-73.98)
    apply_bortle_update(user, fields={"latitude", "longitude"}, latitude=40.75, longitude=-73.98)
    assert user.bortle_source == "estimated" and user.bortle >= 8
    estimate_class = user.bortle

    apply_bortle_update(user, fields={"bortle"}, bortle=3)
    assert user.bortle_source == "manual" and user.bortle == 3 and user.bortle_manual == 3

    # An SQM reading wins, and the manual pick is kept underneath it.
    apply_bortle_update(user, fields={"sqm"}, sqm=20.85)
    assert user.bortle_source == "sqm" and user.bortle == 5 and user.bortle_manual == 3
    card = bortle_card(user)
    assert card["source"] == "sqm" and "latitude" in card["location"]
    assert bortle_card(user, public=True) == {"bortle": 5, "source": "sqm"}

    # Clearing the reading falls back to the manual pick, not the estimate.
    apply_bortle_update(user, fields={"sqm"}, sqm=None)
    assert user.bortle_source == "manual" and user.bortle == 3 and user.sqm is None

    apply_bortle_update(user, fields={"bortle_source"}, bortle_source="estimated")
    assert user.bortle_source == "estimated" and user.bortle == estimate_class and user.bortle_manual is None

    with pytest.raises(BortleError):
        apply_bortle_update(user, fields={"bortle"}, bortle=0)
    with pytest.raises(BortleError):
        apply_bortle_update(user, fields={"sqm"}, sqm=15.9)


@pytest.fixture()
def api(monkeypatch):
    engine = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    monkeypatch.setattr(profile_routes, "session", Session)
    monkeypatch.setattr(party_routes, "session", Session)
    db = Session()
    host = User(email="host@example.com", password_hash="x", display_name="Host")
    guest = User(email="guest@example.com", password_hash="x", display_name="Guest")
    db.add_all([host, guest])
    db.commit()
    app = FastAPI()
    app.include_router(profile_routes.router)
    app.include_router(party_routes.router)
    client = TestClient(app)
    client.headers_for = {
        "host": {"Authorization": f"Bearer {user_token(host.id)}"},
        "guest": {"Authorization": f"Bearer {user_token(guest.id)}"},
    }
    client.Session = Session
    client.host_id = host.id
    client.guest_id = guest.id
    yield client
    db.close()


def test_profile_patch_and_get_shape(api):
    assert api.patch("/api/me", json={"sqm": 21.3}).status_code == 401
    bad = api.patch("/api/me", json={"bortle": 4.5}, headers=api.headers_for["host"])
    assert bad.status_code == 422
    saved = api.patch("/api/me", json={"sqm": 21.3, "latitude": 40.75, "longitude": -73.98},
                      headers=api.headers_for["host"])
    assert saved.status_code == 200, saved.text
    body = saved.json()["user"]
    # GET /api/me returns this same user object (user_public).
    with api.Session() as db:
        stored = user_public(db.get(User, api.host_id))
    assert body == stored
    assert body["bortle"] == 4 and body["bortle_source"] == "sqm" and body["sqm"] == 21.3
    assert body["bortle_location"]["latitude"] == pytest.approx(40.75)
    assert body["class_name"] == "Rural / suburban transition"
    manual = api.patch("/api/me", json={"bortle": 2}, headers=api.headers_for["host"])
    # The SQM reading still wins. The pick is stored for when the reading is cleared.
    assert manual.json()["user"]["bortle"] == 4 and manual.json()["user"]["bortle_source"] == "sqm"
    assert manual.json()["user"]["bortle_manual"] == 2
    cleared = api.patch("/api/me", json={"sqm": None}, headers=api.headers_for["host"])
    assert cleared.json()["user"]["bortle"] == 2 and cleared.json()["user"]["bortle_source"] == "manual"


def test_location_put_refreshes_auto_and_leaves_a_manual_class(api):
    headers = api.headers_for["guest"]
    api.patch("/api/me", json={"bortle": 3, "latitude": 0, "longitude": -150}, headers=headers)
    moved = api.put("/api/me/location", json={"latitude": 40.75, "longitude": -73.98}, headers=headers)
    assert moved.status_code == 200, moved.text
    assert moved.json()["bortle"]["bortle"] == 3 and moved.json()["bortle"]["source"] == "manual"
    assert moved.json()["bortle"]["location"]["latitude"] == pytest.approx(40.75)
    api.patch("/api/me", json={"bortle_source": "estimated"}, headers=headers)
    refreshed = api.put("/api/me/location", json={"latitude": 0, "longitude": -150}, headers=headers)
    assert refreshed.json()["bortle"]["source"] == "estimated"
    assert refreshed.json()["bortle"]["bortle"] <= 2


def test_member_and_rig_card_carry_bortle(api):
    headers = api.headers_for["host"]
    api.patch("/api/me", json={"bortle": 2, "latitude": 40.75, "longitude": -73.98}, headers=headers)
    with api.Session() as db:
        host = db.get(User, api.host_id)
        party = create_party(db, host, {"name": "M42", "ra": 83.82, "dec": -5.39})
        assert party.latitude == pytest.approx(40.75) and party.longitude == pytest.approx(-73.98)
        basic = _party_members_basic(db, party)
        assert basic[0]["bortle"] == {"bortle": 2, "source": "manual"}
        assert "location" not in basic[0]["bortle"] and "sqm" not in basic[0]["bortle"]
        party_id = party.id
    # The rig sheet is the member card plus this party's stats. Engine stacks are absent here;
    # activity lookup failing closed must still return the Bortle block.
    sheet = api.get(f"/api/parties/{party_id}/members/{api.host_id}/rig", headers=headers)
    assert sheet.status_code == 200, sheet.text
    body = sheet.json()
    assert body["bortle"] == {"bortle": 2, "source": "manual"}
    assert body["display_name"] == "Host" and body["is_you"] is True
    # A second member with only a site gets the automatic class on the same payload.
    api.patch("/api/me", json={"latitude": 0, "longitude": -150}, headers=api.headers_for["guest"])
    with api.Session() as db:
        party = db.get(Party, party_id)
        guest = db.scalar(select(User).where(User.id == api.guest_id))
        db.add(PartyMember(party_id=party.id, user_id=guest.id, joined_at=utcnow()))
        db.commit()
        rows = _party_members_basic(db, party)
    guest_row = next(row for row in rows if row["id"] == api.guest_id)
    assert guest_row["bortle"]["source"] == "estimated" and guest_row["bortle"]["bortle"] <= 2
    assert set(guest_row["bortle"]) == {"bortle", "source"}


def test_host_sets_the_party_site_and_a_session_class_stays_on_that_party(api):
    headers = api.headers_for["host"]
    with api.Session() as db:
        host = db.get(User, api.host_id)
        host.latitude, host.longitude = 40.75, -73.98
        from app.bortle import recompute
        recompute(host)
        party = create_party(db, host, {"name": "M42", "ra": 83.82, "dec": -5.39})
        party_id = party.id
    denied = api.patch(f"/api/parties/{party_id}/site",
                       json={"name": "Dark Site, ME", "latitude": 44.91, "longitude": -69.63, "elevation_m": 180},
                       headers=api.headers_for["guest"])
    assert denied.status_code == 403
    saved = api.patch(f"/api/parties/{party_id}/site",
                      json={"name": "Dark Site, ME", "latitude": 44.91, "longitude": -69.63, "elevation_m": 180},
                      headers=headers)
    assert saved.status_code == 200, saved.text
    site = saved.json()["site"]
    assert site["name"] == "Dark Site, ME" and site["latitude"] == pytest.approx(44.91)
    assert site["bortle"] is not None and "sqm" not in site
    api.patch("/api/me", json={"latitude": 40.75, "longitude": -73.98}, headers=api.headers_for["guest"])
    with api.Session() as db:
        from app.models import PartyMember
        db.add(PartyMember(party_id=party_id, user_id=api.guest_id))
        db.commit()
    sess = api.patch(f"/api/parties/{party_id}/me/bortle", json={"bortle": 2}, headers=api.headers_for["guest"])
    assert sess.status_code == 200 and sess.json()["bortle"] == {"bortle": 2, "source": "manual"}
    with api.Session() as db:
        guest = db.get(User, api.guest_id)
        assert guest.bortle_source == "estimated"
