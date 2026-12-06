"""Hourly go/no-go score for imaging.

Weights sum to 100. A missing factor (a source is down, or 7Timer has no step
near that hour) is left out and the remaining weights are renormalised; that
hour is marked degraded. Darkness and cloud also cap the score so a sunny
afternoon or an overcast night cannot come out green:

* sun above the horizon: score at most 10 (red)
* civil twilight (0° to −6°): at most 20 (red)
* nautical twilight (−6° to −12°): at most 39 (red)
* astronomical twilight (−12° to −18°): at most 69 (yellow at best)
* sun at or below −18°: no darkness cap
* effective cloud cover over 80% (quality < 0.20): at most 39 (red)
* effective cloud cover 55–80% (quality < 0.45): at most 69 (not green)
* no cloud observation at all: at most 69 (not green). A night with only the
  ephemeris is not reported as a clear sky.

Rating from the capped score: green ≥ 70, yellow ≥ 40, otherwise red.
"""

from __future__ import annotations

WEIGHTS = {
    "cloud": 34,
    "seeing": 14,
    "transparency": 14,
    "dew": 10,
    "wind": 10,
    "moon": 10,
    "darkness": 8,
}

WEIGHT_NOTES = {
    "cloud": "34. Open-Meteo total cloud, blended with low/mid/high (low counts more). "
             "Overcast caps the score at red; mostly cloudy caps it at yellow. "
             "With no cloud observation the hour cannot be green.",
    "seeing": "14. 7Timer ASTRO seeing index 1 (under 0.5\") best to 8 (over 2.5\") worst.",
    "transparency": "14. 7Timer ASTRO transparency index 1 (under 0.3 mag/airmass) best "
                    "to 8 (over 1 mag/airmass) worst.",
    "dew": "10. Temperature minus dew point (5 °C or more is dry) and relative humidity "
           "(about 60% is fine, 95% is wet).",
    "wind": "10. Sustained wind (5 m/s is fine, 14 m/s stops imaging) and gusts.",
    "moon": "10. Illumination times altitude while the moon is up. A full moon near the "
            "zenith zeros this factor; a moon below the horizon does not.",
    "darkness": "8. Sun altitude against twilight. Astronomical night is full marks. "
                "The caps above also stop a bright day scoring as a clear night.",
}


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if x < lo else hi if x > hi else x


def cloud_quality(total, low, mid, high) -> float | None:
    """1 is clear. Low cloud is weighted above mid and high when those layers exist."""
    if total is None and low is None and mid is None and high is None:
        return None
    if None not in (total, low, mid, high):
        layered = 0.50 * low + 0.30 * mid + 0.20 * high
        effective = 0.65 * total + 0.35 * layered
    else:
        effective = next(v for v in (total, low, mid, high) if v is not None)
    return _clamp(1.0 - float(effective) / 100.0)


def index_quality(value, worst: int = 8) -> float | None:
    """7Timer seeing and transparency: 1 is best, `worst` is worst."""
    if value is None:
        return None
    return _clamp(1.0 - (float(value) - 1.0) / (worst - 1.0))


def dew_quality(temperature_c, dew_point_c, relative_humidity) -> float | None:
    parts = []
    if temperature_c is not None and dew_point_c is not None:
        parts.append(_clamp((float(temperature_c) - float(dew_point_c)) / 5.0))
    if relative_humidity is not None:
        parts.append(_clamp((95.0 - float(relative_humidity)) / 35.0))
    if not parts:
        return None
    return sum(parts) / len(parts)


def wind_quality(speed_ms, gust_ms) -> float | None:
    parts = []
    if speed_ms is not None:
        parts.append((0.7, _clamp((14.0 - float(speed_ms)) / 9.0)))
    if gust_ms is not None:
        parts.append((0.3, _clamp((20.0 - float(gust_ms)) / 12.0)))
    if not parts:
        return None
    if len(parts) == 1:
        return parts[0][1]
    return sum(w * q for w, q in parts) / sum(w for w, _ in parts)


def moon_quality(altitude_deg, illumination) -> float | None:
    """Illumination is 0–1. Below the horizon the moon does not count against the hour."""
    if altitude_deg is None or illumination is None:
        return None
    if float(altitude_deg) <= 0.0:
        return 1.0
    penalty = _clamp(float(illumination), 0.0, 1.0) * min(float(altitude_deg), 60.0) / 60.0
    return _clamp(1.0 - penalty)


def darkness_quality(sun_altitude_deg) -> float | None:
    if sun_altitude_deg is None:
        return None
    alt = float(sun_altitude_deg)
    if alt <= -18.0:
        return 1.0
    if alt <= -12.0:
        return 0.45
    if alt <= -6.0:
        return 0.15
    return 0.0


def _cap(score: float, sun_altitude_deg, cloud_q: float | None) -> float:
    if sun_altitude_deg is not None:
        alt = float(sun_altitude_deg)
        if alt > 0.0:
            score = min(score, 10.0)
        elif alt > -6.0:
            score = min(score, 20.0)
        elif alt > -12.0:
            score = min(score, 39.0)
        elif alt > -18.0:
            score = min(score, 69.0)
    if cloud_q is not None:
        if cloud_q < 0.20:
            score = min(score, 39.0)
        elif cloud_q < 0.45:
            score = min(score, 69.0)
    else:
        # No cloud observation: do not call the hour green.
        score = min(score, 69.0)
    return score


def rating_for(score: int) -> str:
    if score >= 70:
        return "green"
    if score >= 40:
        return "yellow"
    return "red"


def score_hour(
    *,
    cloud_cover=None,
    cloud_cover_low=None,
    cloud_cover_mid=None,
    cloud_cover_high=None,
    relative_humidity=None,
    dew_point_c=None,
    temperature_c=None,
    wind_speed_ms=None,
    wind_gusts_ms=None,
    seeing=None,
    transparency=None,
    moon_altitude_deg=None,
    moon_illumination=None,
    sun_altitude_deg=None,
) -> dict:
    """Return score 0–100, rating, per-factor qualities, and whether any factor was missing."""
    factors = {
        "cloud": cloud_quality(cloud_cover, cloud_cover_low, cloud_cover_mid, cloud_cover_high),
        "seeing": index_quality(seeing),
        "transparency": index_quality(transparency),
        "dew": dew_quality(temperature_c, dew_point_c, relative_humidity),
        "wind": wind_quality(wind_speed_ms, wind_gusts_ms),
        "moon": moon_quality(moon_altitude_deg, moon_illumination),
        "darkness": darkness_quality(sun_altitude_deg),
    }
    present = {name: q for name, q in factors.items() if q is not None}
    degraded = len(present) < len(WEIGHTS)
    if not present:
        return {"score": None, "rating": "red", "factors": {k: None for k in WEIGHTS}, "degraded": True}
    weight = sum(WEIGHTS[name] for name in present)
    raw = 100.0 * sum(WEIGHTS[name] * present[name] for name in present) / weight
    capped = _cap(raw, sun_altitude_deg, factors["cloud"])
    score = int(round(capped))
    score = 0 if score < 0 else 100 if score > 100 else score
    rounded = {name: (None if q is None else round(q, 3)) for name, q in factors.items()}
    return {"score": score, "rating": rating_for(score), "factors": rounded, "degraded": degraded}
