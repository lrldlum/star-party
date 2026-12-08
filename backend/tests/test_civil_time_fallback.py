from datetime import datetime, timezone

from app.sky import civil_time


def test_missing_tz_database_falls_back_to_the_computer_offset(monkeypatch):
    def boom(name):
        raise civil_time.ZoneInfoNotFoundError(name)

    monkeypatch.setattr(civil_time, "ZoneInfo", boom)
    moment = datetime(2026, 12, 8, 2, 0, tzinfo=timezone.utc)
    expected = int(moment.astimezone().utcoffset().total_seconds())
    assert civil_time.offset_seconds("America/New_York", moment) == expected
