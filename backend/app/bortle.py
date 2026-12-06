"""Bortle class on a member profile.

Precedence: a manual class wins. An SQM reading (mag/arcsec²) derives the class
unless manual is set. Otherwise the class is estimated from the member's site.

The estimate sums Natural Earth populated places (public domain) with a
Walker-style distance law evaluated at that lat/lon. It is not the Falchi et al.
World Atlas. See docs/sky_data_licenses.md.
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

# Natural zenith sky, moonless, in mag/arcsec². The formula below is
# natural minus 2.5 log10(1 + glow / B0), so zero glow is exactly this value.
NATURAL_SQM = 22.0
# Distance scale of a light dome, and the constant that sets the zero point.
# Tuned so a 19-million-person city is about Bortle 9 at 3 km, about Bortle 6
# at 30 km, and a dark ocean cell stays Bortle 1. See the license note.
SCALE_KM = 55.0
B0 = 50.0
R_MAX_KM = 400.0

# Inclusive lower bounds. Higher SQM is darker. Below 17.80 is class 9.
# These are the ranges used by light-pollution maps (Bortle's classes are
# descriptive; the SQM edges are the usual approximation, with 8 and 9 split).
SQM_BOUNDS = (
    (21.99, 1),
    (21.89, 2),
    (21.69, 3),
    (20.49, 4),
    (19.50, 5),
    (18.94, 6),
    (18.38, 7),
    (17.80, 8),
)

_PLACES = Path(__file__).resolve().parent / "bortle_places.json"


class BortleError(ValueError):
    pass


def bortle_from_sqm(sqm: float) -> int:
    # SQM is quoted to 0.01 mag; round first so 21.99 is class 1, not a float that falls short.
    value = round(float(sqm), 2)
    for lower, klass in SQM_BOUNDS:
        if value >= lower:
            return klass
    return 9


def mcd_to_sqm(artificial_mcd: float) -> float:
    """Artificial brightness in mcd/m² to mag/arcsec², natural sky 0.171 mcd/m² included.

    Same conversion lightpollutionmap.info documents for the World Atlas:
    log10((B + 0.171168465) / 108000000) / −0.4. The bundled estimate is already
    in mag/arcsec²; this is here so an atlas value in mcd/m² converts with the
    published constant.
    """
    total = float(artificial_mcd) + 0.171168465
    if total <= 0:
        return NATURAL_SQM
    return math.log10(total / 108_000_000.0) / -0.4


def sqm_from_cities(lat: float, lon: float, cities: list[tuple[float, float, float]]) -> float:
    """cities are (lat, lon, population). Public-domain population model, not a measurement."""
    glow = 0.0
    for clat, clon, pop in cities:
        if pop < 1000:
            continue
        # 400 km is about 3.6° of latitude, and more degrees of longitude.
        if abs(clat - lat) > 4.5:
            continue
        dlon = abs((clon - lon + 180.0) % 360.0 - 180.0)
        cos_lat = max(0.2, math.cos(math.radians(lat)))
        if dlon * cos_lat > 4.5:
            continue
        dist = _haversine_km(lat, lon, clat, clon)
        if dist > R_MAX_KM:
            continue
        glow += math.sqrt(pop) * math.exp(-dist / SCALE_KM) / (dist / 10.0 + 1.0)
    return NATURAL_SQM - 2.5 * math.log10(1.0 + glow / B0)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    # Shortest longitude difference, so a city at 179° still lights −179°.
    dlon = (lon2 - lon1 + 180.0) % 360.0 - 180.0
    dl = math.radians(dlon)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * radius * math.asin(min(1.0, math.sqrt(a)))


@lru_cache(maxsize=1)
def load_places() -> tuple[tuple[float, float, float], ...]:
    """(lat, lon, population) from the bundled Natural Earth extract. Empty if the file is missing."""
    if not _PLACES.exists():
        return ()
    raw = json.loads(_PLACES.read_text())
    return tuple((float(lat), float(lon), float(pop)) for lat, lon, pop in raw)


def estimate(lat: float, lon: float) -> tuple[float, int] | None:
    places = load_places()
    if not places:
        return None
    sqm = sqm_from_cities(float(lat), float(lon), places)
    return round(sqm, 2), bortle_from_sqm(sqm)


def _stamp(user) -> None:
    user.bortle_latitude = user.latitude
    user.bortle_longitude = user.longitude


def apply_auto(user) -> None:
    """Location estimate. Leaves a stored SQM reading in place; it does not drive the class."""
    if user.latitude is None or user.longitude is None:
        user.bortle = None
        user.bortle_source = None
        user.bortle_latitude = None
        user.bortle_longitude = None
        return
    found = estimate(user.latitude, user.longitude)
    if found is None:
        user.bortle = None
        user.bortle_source = None
    else:
        user.bortle = found[1]
        user.bortle_source = "auto"
    _stamp(user)


def on_location_saved(user) -> None:
    """After PUT /api/me/location. Manual and SQM keep their class; auto is recomputed."""
    if user.bortle_source == "manual":
        _stamp(user)
        return
    if user.bortle_source == "sqm" and user.sqm is not None:
        _stamp(user)
        return
    apply_auto(user)


def apply_bortle_update(user, *, fields: set[str], latitude=None, longitude=None,
                        bortle=None, bortle_source=None, sqm=None) -> None:
    """Apply a profile PATCH. ``fields`` is the set of keys the client sent."""
    if "latitude" in fields or "longitude" in fields:
        if "latitude" in fields:
            if latitude is None or not -90.0 <= float(latitude) <= 90.0:
                raise BortleError("Latitude must be between −90 and 90.")
            user.latitude = float(latitude)
        if "longitude" in fields:
            if longitude is None or not -180.0 <= float(longitude) <= 180.0:
                raise BortleError("Longitude must be between −180 and 180.")
            user.longitude = float(longitude)
        if (user.latitude is None) != (user.longitude is None):
            raise BortleError("Set latitude and longitude together.")
    if "sqm" in fields:
        if sqm is None:
            user.sqm = None
        else:
            if not 10.0 <= float(sqm) <= 25.0:
                raise BortleError("SQM must be between 10 and 25 mag/arcsec².")
            user.sqm = round(float(sqm), 2)
    if "bortle_source" in fields and bortle_source not in ("auto", "manual", "sqm", None):
        raise BortleError("bortle_source must be auto, manual or sqm.")

    source = bortle_source if "bortle_source" in fields else None
    # A class number is a manual override unless this request explicitly asks for auto or sqm.
    manual = source == "manual" or ("bortle" in fields and bortle is not None and source not in ("auto", "sqm"))
    if manual:
        if bortle is None or isinstance(bortle, bool) or int(bortle) != bortle or not 1 <= int(bortle) <= 9:
            raise BortleError("A manual Bortle is a whole number from 1 to 9.")
        user.bortle = int(bortle)
        user.bortle_source = "manual"
        _stamp(user)
        return

    # SQM derives the class unless a manual override is already in force and this
    # request did not switch the source to sqm.
    sqm_drives = source == "sqm" or ("sqm" in fields and user.sqm is not None and source != "auto")
    if sqm_drives and not (user.bortle_source == "manual" and source != "sqm"):
        if user.sqm is None:
            raise BortleError("Set an SQM reading (mag/arcsec²) to derive Bortle from it.")
        user.bortle = bortle_from_sqm(user.sqm)
        user.bortle_source = "sqm"
        _stamp(user)
        return

    if source == "auto" or user.bortle_source in (None, "auto"):
        apply_auto(user)
        return
    # Manual or SQM left as-is; a site change still records where it applies.
    if "latitude" in fields or "longitude" in fields:
        _stamp(user)


def bortle_card(user) -> dict:
    """What profile, member and rig-card payloads expose. Manual wins; else SQM; else the site estimate."""
    source = user.bortle_source
    klass = user.bortle
    estimated = None
    if source == "manual":
        pass
    elif source == "sqm" and user.sqm is not None and klass is not None:
        pass
    elif user.latitude is not None and user.longitude is not None:
        found = estimate(user.latitude, user.longitude)
        if found is not None:
            estimated = found[0]
            klass = found[1]
            source = "auto"
    if source == "auto" and estimated is None and user.latitude is not None:
        found = estimate(user.latitude, user.longitude)
        if found is not None:
            estimated = found[0]
    if user.bortle_latitude is not None and user.bortle_longitude is not None:
        location = {"latitude": round(float(user.bortle_latitude), 4), "longitude": round(float(user.bortle_longitude), 4)}
    elif user.latitude is not None and user.longitude is not None:
        location = {"latitude": round(float(user.latitude), 4), "longitude": round(float(user.longitude), 4)}
    else:
        location = None
    method = {"auto": "population_model", "sqm": "sqm_table", "manual": "manual"}.get(source)
    return {
        "bortle": klass,
        "source": source,
        "sqm": None if user.sqm is None else round(float(user.sqm), 2),
        "estimated_sqm": estimated,
        "location": location,
        "method": method,
    }
