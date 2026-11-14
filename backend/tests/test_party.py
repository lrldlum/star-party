"""Star Party rules that do not need the database."""

from datetime import datetime, timezone

from app.party_logic import allow_chat
from app.pipeline.grouping import angular_separation_deg
from app.pipeline.visibility import visibility
from app.party_logic import MATCH_RADIUS_DEG


def test_one_observer_sees_a_high_circumpolar_target():
    sky = visibility(0.0, 80.0, 89.0, 0.0, when=datetime(2026, 11, 14, 6, 0, tzinfo=timezone.utc), hours=10)
    assert sky["altitude"] > 30
    assert sky["hours_above_30"] > 8
    assert sky["up"] is True


def test_altitude_stays_on_the_sky():
    sky = visibility(83.82, -5.39, 34.0, -118.2, when=datetime(2026, 11, 14, 6, 0, tzinfo=timezone.utc))
    assert -90 <= sky["altitude"] <= 90
    assert 0 <= sky["hours_above_30"] <= 14


def test_chat_rate_limit_is_five_in_twenty_seconds():
    store_user = 4242
    assert all(allow_chat(store_user, now=1_000 + i) for i in range(5))
    assert allow_chat(store_user, now=1_010) is False
    assert allow_chat(store_user, now=1_030) is True


def test_party_match_radius_catches_the_same_field():
    assert angular_separation_deg(83.82, -5.39, 83.90, -5.30) < MATCH_RADIUS_DEG
    assert angular_separation_deg(83.82, -5.39, 10.68, 41.27) > MATCH_RADIUS_DEG
