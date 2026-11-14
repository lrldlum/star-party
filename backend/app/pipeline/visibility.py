"""How high a target gets, for one observer, over the coming night."""

from __future__ import annotations

from datetime import datetime, timezone

import numpy as np
from astropy.coordinates import AltAz, EarthLocation, SkyCoord
from astropy.time import Time
import astropy.units as u


def visibility(
    ra: float,
    dec: float,
    latitude: float,
    longitude: float,
    *,
    when: datetime | None = None,
    hours: float = 14.0,
    floor_deg: float = 30.0,
) -> dict:
    """Current altitude and how many of the next `hours` sit above `floor_deg`."""
    moment = when or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    start = Time(moment)
    samples = 8 * int(hours) + 1
    times = start + np.linspace(0, hours, samples) * u.hour
    place = EarthLocation(lat=latitude * u.deg, lon=longitude * u.deg, height=200 * u.m)
    target = SkyCoord(ra=ra * u.deg, dec=dec * u.deg)
    altitudes = target.transform_to(AltAz(obstime=times, location=place)).alt.deg
    step = hours / max(samples - 1, 1)
    above = float(np.count_nonzero(altitudes >= floor_deg) * step)
    return {
        "altitude": round(float(altitudes[0]), 1),
        "hours_above_30": round(above, 1),
        "up": bool(altitudes[0] >= floor_deg),
    }
