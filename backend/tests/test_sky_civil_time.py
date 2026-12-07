"""Civil offsets for the sky grid. Longitude/15 is an hour off at -79.9° and
during daylight saving in Maine.
"""

from datetime import datetime, timezone

from app.sky.civil_time import iana_timezone, offset_seconds
from app.sky.forecast import build_forecast


def test_western_pennsylvania_in_december_is_eastern_standard_time():
    assert iana_timezone(40.44, -79.9) == "America/New_York"
    moment = datetime(2026, 12, 15, 23, tzinfo=timezone.utc)
    assert offset_seconds("America/New_York", moment) == -18000


def test_maine_in_july_is_eastern_daylight_time():
    assert iana_timezone(45.0, -69.0) == "America/New_York"
    moment = datetime(2026, 7, 15, 22, tzinfo=timezone.utc)
    assert offset_seconds("America/New_York", moment) == -14400


def _down(*_args, **_kwargs):
    raise RuntimeError("weather down")


def test_forecast_hours_carry_the_december_and_july_offsets(tmp_path):
    winter = build_forecast(
        40.44, -79.9, now=datetime(2026, 12, 15, 23, tzinfo=timezone.utc),
        nights=1, http_get=_down, cache_dir=tmp_path / "winter", clock=1.0,
    )
    assert winter["location"]["timezone"] == "America/New_York"
    dec = next(row for row in winter["hours"] if row["time"] == "2026-12-15T23:00:00Z")
    assert dec["utc_offset_seconds"] == -18000
    summer = build_forecast(
        45.0, -69.0, now=datetime(2026, 7, 15, 22, tzinfo=timezone.utc),
        nights=1, http_get=_down, cache_dir=tmp_path / "summer", clock=1.0,
    )
    july = next(row for row in summer["hours"] if row["time"] == "2026-07-15T22:00:00Z")
    assert july["utc_offset_seconds"] == -14400
    assert summer["location"]["utc_offset_seconds"] == -14400
