"""Civil time for a site. Longitude/15 is solar time, which is off by up to an
hour and ignores daylight saving. The forecast stamps each hour with the UTC
offset of an IANA zone instead.
"""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def iana_timezone(lat: float, lon: float) -> str:
    """IANA zone for a site. North American bands follow the civil boundaries,
    not 15° solar slices. Everywhere else gets a fixed-offset zone.
    """
    lat = float(lat)
    lon = float(lon)
    if 24.0 <= lat <= 72.0 and -168.0 <= lon <= -50.0:
        if lat >= 51.0 and lon <= -130.0:
            return "America/Anchorage"
        if lon >= -84.5:
            return "America/New_York"
        if lon >= -101.0:
            return "America/Chicago"
        if 31.0 <= lat <= 37.0 and -115.0 <= lon <= -109.0:
            return "America/Phoenix"
        if lon >= -115.0:
            return "America/Denver"
        return "America/Los_Angeles"
    if 18.0 <= lat <= 23.0 and -161.0 <= lon <= -154.0:
        return "Pacific/Honolulu"
    if 49.0 <= lat <= 61.0 and -8.5 <= lon <= 1.8:
        return "Europe/London"
    hours = int(round(lon / 15.0))
    hours = max(-12, min(14, hours))
    if hours == 0:
        return "Etc/UTC"
    # Etc/GMT signs are inverted: Etc/GMT+5 is five hours behind UTC.
    sign = "+" if hours < 0 else "-"
    return f"Etc/GMT{sign}{abs(hours)}"


def offset_seconds(zone_name: str, moment: datetime) -> int:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    try:
        zone = ZoneInfo(zone_name)
    except ZoneInfoNotFoundError:
        # No tz database (Windows embeddable Python without tzdata): use this computer's own offset at that moment.
        local = moment.astimezone(timezone.utc).astimezone()
        return int(local.utcoffset().total_seconds())
    local = moment.astimezone(timezone.utc).astimezone(zone)
    return int(local.utcoffset().total_seconds())
