"""SQLite stores UTC without a timezone. A naive value is UTC, not local time.

A naive ``.timestamp()`` reads the clock as local, so on a US Eastern machine
03:38Z becomes 08:38Z and the ASIAIR puller drops frames taken in between.
"""

from __future__ import annotations

from datetime import datetime, timezone


def as_utc(moment: datetime | None) -> datetime | None:
    """Attach UTC to a naive database datetime. Aware values are left alone."""
    if moment is None:
        return None
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment


def parse_utc(value) -> datetime | None:
    """Parse a database timestamp. Naive ISO strings and datetimes are UTC."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return as_utc(value)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return as_utc(parsed)


def epoch(value) -> float | None:
    """Unix seconds for a database time. Numbers pass through. Naive values are UTC."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    moment = parse_utc(value)
    if moment is None:
        return None
    try:
        return float(moment.timestamp())
    except (TypeError, ValueError, OSError):
        return None
