"""Moon, sun and target altitude from astropy. No JPL kernel is downloaded.

``get_sun`` and ``get_body("moon")`` use ERFA, which ships with astropy. Illumination is
(1 − cos elongation) / 2. Phase runs 0 at new moon, 0.5 at full, from the
difference of geocentric ecliptic longitudes.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
from astropy.coordinates import AltAz, EarthLocation, GeocentricTrueEcliptic, SkyCoord, get_body, get_sun
from astropy.time import Time
import astropy.units as u


def _aware(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def phase_name(phase: float) -> str:
    """phase is 0 at new moon and 0.5 at full moon."""
    p = phase % 1.0
    if p < 0.03 or p >= 0.97:
        return "new"
    if p < 0.22:
        return "waxing crescent"
    if p < 0.28:
        return "first quarter"
    if p < 0.47:
        return "waxing gibbous"
    if p < 0.53:
        return "full"
    if p < 0.72:
        return "waning gibbous"
    if p < 0.78:
        return "last quarter"
    return "waning crescent"


def _sample(lat: float, lon: float, moments: list[datetime], ra: float | None, dec: float | None) -> dict:
    times = Time([_aware(m) for m in moments])
    place = EarthLocation(lat=lat * u.deg, lon=lon * u.deg, height=200 * u.m)
    frame = AltAz(obstime=times, location=place)
    sun = get_sun(times)
    moon = get_body("moon", times)
    sun_alt = np.asarray(sun.transform_to(frame).alt.deg, dtype=float)
    moon_alt = np.asarray(moon.transform_to(frame).alt.deg, dtype=float)
    elong = sun.separation(moon)
    illum = (1.0 - np.cos(elong.rad)) / 2.0
    ecl = GeocentricTrueEcliptic(equinox=times)
    sun_lon = np.asarray(sun.transform_to(ecl).lon.wrap_at(360 * u.deg).deg, dtype=float)
    moon_lon = np.asarray(moon.transform_to(ecl).lon.wrap_at(360 * u.deg).deg, dtype=float)
    phase = np.mod(moon_lon - sun_lon, 360.0) / 360.0
    target_alt = None
    if ra is not None and dec is not None:
        target = SkyCoord(ra=float(ra) * u.deg, dec=float(dec) * u.deg)
        target_alt = np.asarray(target.transform_to(frame).alt.deg, dtype=float)
    return {
        "sun_alt": sun_alt,
        "moon_alt": moon_alt,
        "illum": np.asarray(illum, dtype=float),
        "phase": phase,
        "target_alt": target_alt,
    }


def hourly(lat: float, lon: float, moments: list[datetime], ra: float | None = None, dec: float | None = None) -> list[dict]:
    if not moments:
        return []
    raw = _sample(lat, lon, moments, ra, dec)
    out = []
    for i, moment in enumerate(moments):
        row = {
            "sun_altitude_deg": round(float(raw["sun_alt"][i]), 2),
            "moon_altitude_deg": round(float(raw["moon_alt"][i]), 2),
            "moon_illumination": round(float(raw["illum"][i]), 4),
            "moon_phase": round(float(raw["phase"][i]), 4),
            "moon_phase_name": phase_name(float(raw["phase"][i])),
        }
        if raw["target_alt"] is not None:
            row["target_altitude_deg"] = round(float(raw["target_alt"][i]), 2)
        else:
            row["target_altitude_deg"] = None
        out.append(row)
    return out


def _crossings(moments: list[datetime], alts: np.ndarray, level: float) -> list[tuple[datetime, str]]:
    found = []
    for i in range(len(moments) - 1):
        a0 = float(alts[i]) - level
        a1 = float(alts[i + 1]) - level
        if a0 == 0.0 or a0 * a1 < 0.0:
            frac = 0.0 if a1 == a0 else (0.0 - a0) / (a1 - a0)
            frac = min(1.0, max(0.0, frac))
            delta = moments[i + 1] - moments[i]
            when = moments[i] + delta * frac
            kind = "rise" if a1 > a0 else "set"
            found.append((when, kind))
    return found


def _iso(moment: datetime) -> str:
    return _aware(moment).isoformat()


def darkness_and_moon(lat: float, lon: float, start: datetime, hours: float, step_min: int = 10) -> dict:
    """Astronomical-night windows (sun at or below −18°) and moon rise/set over the span."""
    start = _aware(start).replace(second=0, microsecond=0)
    n = int(hours * 60 / step_min) + 1
    moments = [start + timedelta(minutes=step_min * i) for i in range(n)]
    raw = _sample(lat, lon, moments, None, None)
    sun_x = _crossings(moments, raw["sun_alt"], -18.0)
    moon_x = _crossings(moments, raw["moon_alt"], 0.0)
    windows = []
    open_at = None
    # A window already open at the start of the span.
    if float(raw["sun_alt"][0]) <= -18.0:
        open_at = moments[0]
    for when, kind in sun_x:
        if kind == "set":  # sun going down through −18°: dusk, night starts
            open_at = when
        elif kind == "rise" and open_at is not None:
            windows.append({"start": _iso(open_at), "end": _iso(when), "kind": "astronomical_night"})
            open_at = None
    if open_at is not None:
        windows.append({"start": _iso(open_at), "end": _iso(moments[-1]), "kind": "astronomical_night"})
    rise = next((when for when, kind in moon_x if kind == "rise"), None)
    set_ = next((when for when, kind in moon_x if kind == "set"), None)
    return {
        "windows": windows,
        "moon_rise": _iso(rise) if rise else None,
        "moon_set": _iso(set_) if set_ else None,
        "sun_altitude_deg": round(float(raw["sun_alt"][0]), 2),
        "moon_altitude_deg": round(float(raw["moon_alt"][0]), 2),
        "moon_illumination": round(float(raw["illum"][0]), 4),
        "moon_phase": round(float(raw["phase"][0]), 4),
        "moon_phase_name": phase_name(float(raw["phase"][0])),
    }


def sun_moon_at(lat: float, lon: float, moment: datetime) -> dict:
    """One instant, for tests and the forecast header."""
    row = hourly(lat, lon, [_aware(moment)])[0]
    return row
