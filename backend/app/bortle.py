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

# Inclusive lower bounds. A boundary belongs to the darker class (21.69 is 3).
# SPEC sky_checker: 4 starts at 21.25, 9 is anything under 18.38.
SQM_BOUNDS = (
    (21.99, 1),
    (21.89, 2),
    (21.69, 3),
    (21.25, 4),
    (20.49, 5),
    (19.50, 6),
    (18.94, 7),
    (18.38, 8),
)
# name, naked-eye limiting magnitude, SQM label used on the profile card
BORTLE_CLASS = {
    1: ("Excellent dark site", "7.6–8.0", "≥ 21.99"),
    2: ("Typical dark site", "7.1–7.5", "21.89–21.99"),
    3: ("Rural sky", "6.6–7.0", "21.69–21.89"),
    4: ("Rural / suburban transition", "6.1–6.5", "21.25–21.69"),
    5: ("Suburban sky", "5.6–6.0", "20.49–21.25"),
    6: ("Bright suburban sky", "5.1–5.5", "19.50–20.49"),
    7: ("Suburban / urban transition", "4.6–5.0", "18.94–19.50"),
    8: ("City sky", "4.1–4.5", "18.38–18.94"),
    9: ("Inner-city sky", "≤ 4.0", "< 18.38"),
}
SQM_MIN = 16.0
SQM_MAX = 22.5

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


def _canon(source: str | None) -> str | None:
    return "estimated" if source == "auto" else source


def _manual_value(user) -> int | None:
    if getattr(user, "bortle_manual", None) is not None:
        return int(user.bortle_manual)
    if user.bortle_source == "manual" and user.bortle is not None:
        return int(user.bortle)
    return None


def recompute(user) -> None:
    """SQM reading, then a stored manual pick, then the location estimate."""
    found = estimate(user.latitude, user.longitude) if user.latitude is not None and user.longitude is not None else None
    manual = _manual_value(user)
    if user.sqm is not None:
        user.bortle = bortle_from_sqm(user.sqm)
        user.bortle_source = "sqm"
    elif manual is not None:
        user.bortle = manual
        user.bortle_source = "manual"
        user.bortle_manual = manual
    elif found is not None:
        user.bortle = found[1]
        user.bortle_source = "estimated"
    else:
        user.bortle = None
        user.bortle_source = None
    _stamp(user)


def apply_auto(user) -> None:
    """Reset to estimate: clear the manual pick. An SQM reading still wins."""
    user.bortle_manual = None
    if user.bortle_source == "manual":
        user.bortle = None
        user.bortle_source = None
    recompute(user)


def on_location_saved(user) -> None:
    """After PUT /api/me/location. SQM and a manual pick keep the class."""
    recompute(user)


def apply_bortle_update(user, *, fields: set[str], latitude=None, longitude=None,
                        bortle=None, bortle_source=None, sqm=None, sqm_device=None) -> None:
    """Profile PATCH. Precedence is SQM, then manual, then the estimate.

    Clearing the SQM falls back to the manual pick when one is stored.
    ``bortle_source: estimated`` (or the older ``auto``) clears the manual pick.
    """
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
    source = _canon(bortle_source) if "bortle_source" in fields else None
    if "bortle_source" in fields and source not in ("estimated", "manual", "sqm", None):
        raise BortleError("bortle_source must be estimated, manual or sqm.")
    if "sqm" in fields:
        if sqm is None:
            user.sqm = None
            user.sqm_measured_at = None
        else:
            if not SQM_MIN <= float(sqm) <= SQM_MAX:
                raise BortleError("Check the reading. SQM is between 16.00 and 22.50 mag/arcsec².")
            from .models import utcnow
            user.sqm = round(float(sqm), 2)
            user.sqm_measured_at = utcnow()
            if sqm_device:
                user.sqm_device = str(sqm_device)[:80]
    if source == "estimated":
        user.bortle_manual = None
        if user.bortle_source == "manual":
            user.bortle = None
            user.bortle_source = None
    elif source == "manual" or ("bortle" in fields and bortle is not None and source != "sqm"):
        if bortle is None or isinstance(bortle, bool) or int(bortle) != bortle or not 1 <= int(bortle) <= 9:
            raise BortleError("A manual Bortle is a whole number from 1 to 9.")
        user.bortle_manual = int(bortle)
    recompute(user)


def class_info(klass: int | None) -> dict:
    if klass is None or int(klass) not in BORTLE_CLASS:
        return {"class_name": None, "nelm": None, "sqm_range": None}
    name, nelm, sqm_range = BORTLE_CLASS[int(klass)]
    return {"class_name": name, "nelm": nelm, "sqm_range": sqm_range}


def bortle_card(user, *, public: bool = False, session_bortle: int | None = None) -> dict:
    """Owner profile, or the chip other party members see.

    The party sees the class and its source only. Home coordinates and the SQM
    reading stay on the member's own profile.
    """
    if session_bortle is not None:
        klass, source = int(session_bortle), "manual"
    else:
        source = _canon(user.bortle_source)
        klass = user.bortle
        if source in (None, "estimated") and klass is None and user.latitude is not None and user.longitude is not None:
            found = estimate(user.latitude, user.longitude)
            if found is not None:
                klass, source = found[1], "estimated"
    if public:
        return {"bortle": klass, "source": source}
    found = estimate(user.latitude, user.longitude) if user.latitude is not None and user.longitude is not None else None
    if user.bortle_latitude is not None and user.bortle_longitude is not None:
        location = {"latitude": round(float(user.bortle_latitude), 4), "longitude": round(float(user.bortle_longitude), 4)}
    elif user.latitude is not None and user.longitude is not None:
        location = {"latitude": round(float(user.latitude), 4), "longitude": round(float(user.longitude), 4)}
    else:
        location = None
    measured = getattr(user, "sqm_measured_at", None)
    return {
        "bortle": klass,
        "source": source,
        "sqm": None if user.sqm is None else round(float(user.sqm), 2),
        "bortle_manual": None if session_bortle is not None else _manual_value(user),
        "estimated_bortle": None if found is None else found[1],
        "estimated_sqm": None if found is None else found[0],
        "location": location,
        "sqm_measured_at": measured.isoformat() if measured else None,
        "sqm_device": getattr(user, "sqm_device", None),
        "method": {"estimated": "population_model", "sqm": "sqm_table", "manual": "manual"}.get(source or ""),
        **class_info(klass),
    }


def party_site_bortle(lat: float | None, lon: float | None) -> int | None:
    if lat is None or lon is None:
        return None
    found = estimate(lat, lon)
    return None if found is None else found[1]
