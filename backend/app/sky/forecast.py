"""Assemble an hourly forecast: cached weather, local ephemeris, go/no-go score."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..config import get_settings
from . import cache as C
from . import ephemeris as E
from .civil_time import iana_timezone, offset_seconds
from .score import WEIGHTS, WEIGHT_NOTES, score_hour
from .sources import ATTRIBUTION, fetch_sources, nearest_step


def _aware(moment: datetime | None) -> datetime:
    moment = moment or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _check(lat: float, lon: float, nights: int, ra: float | None, dec: float | None) -> None:
    if lat is None or lon is None or not (-90.0 <= float(lat) <= 90.0 and -180.0 <= float(lon) <= 180.0):
        raise ValueError("Latitude must be −90 to 90 and longitude −180 to 180.")
    if not 1 <= int(nights) <= 4:
        raise ValueError("nights must be 1 to 4.")
    if (ra is None) != (dec is None):
        raise ValueError("Pass both ra and dec, in degrees, or neither.")
    if ra is not None and not (0.0 <= float(ra) < 360.0 and -90.0 <= float(dec) <= 90.0):
        raise ValueError("RA must be 0–360° and Dec −90–90°.")


def _num(value):
    if value is None:
        return None
    return round(float(value), 2)


def _merge_hour(moment: datetime, meteo_hours: dict, steps: list[dict]) -> dict:
    key = moment.strftime("%Y-%m-%dT%H:00:00Z")
    weather = dict(meteo_hours.get(key) or {})
    step = nearest_step(steps, moment)
    # Open-Meteo percents when we have them. 7Timer's index fills cloud, humidity
    # and wind only for the fields Open-Meteo missed.
    if weather.get("cloud_cover") is None and step and step.get("cloud_cover") is not None:
        weather["cloud_cover"] = step["cloud_cover"]
        weather["cloud_source"] = "7timer"
    if weather.get("relative_humidity_2m") is None and step and step.get("relative_humidity_2m") is not None:
        weather["relative_humidity_2m"] = step["relative_humidity_2m"]
    if weather.get("wind_speed_10m") is None and step and step.get("wind_speed_ms") is not None:
        weather["wind_speed_10m"] = step["wind_speed_ms"]
    seeing = step.get("seeing") if step else None
    transparency = step.get("transparency") if step else None
    lifted = step.get("lifted_index") if step else None
    return weather, seeing, transparency, lifted


def _cache_dir(explicit: Path | None) -> Path:
    if explicit is not None:
        return explicit
    return get_settings().cache_dir / "sky"


def build_forecast(
    lat: float,
    lon: float,
    *,
    ra: float | None = None,
    dec: float | None = None,
    nights: int = 3,
    now: datetime | None = None,
    http_get=None,
    cache_dir: Path | None = None,
    clock: float | None = None,
) -> dict:
    """Hourly forecast. ``clock`` is unix time for the cache (tests freeze it)."""
    _check(lat, lon, nights, ra, dec)
    nights = int(nights)
    moment = _aware(now).replace(minute=0, second=0, microsecond=0)
    directory = _cache_dir(cache_dir)
    key = C.cell_key(lat, lon, nights)
    cached = C.get_cached(directory, key, clock)
    from_cache = cached is not None
    if cached:
        sources, age = cached
    else:
        sources = fetch_sources(key[0], key[1], nights, http_get)
        C.put_cached(directory, key, sources, clock)
        age = 0.0
    meteo = sources.get("open_meteo") or {}
    timer = sources.get("7timer") or {}
    hours_weather = meteo.get("hours") or {}
    steps = timer.get("steps") or []
    stamps = [moment + timedelta(hours=i) for i in range(nights * 24)]
    ephemeris_status = "ok"
    ephemeris_error = None
    try:
        sky_rows = E.hourly(key[0], key[1], stamps, ra, dec)
        sky_span = E.darkness_and_moon(key[0], key[1], moment, nights * 24)
    except Exception:
        ephemeris_status = "down"
        ephemeris_error = "ephemeris_failed"
        sky_rows = [{} for _ in stamps]
        sky_span = {"windows": [], "moon_rise": None, "moon_set": None,
                    "sun_altitude_deg": None, "moon_altitude_deg": None,
                    "moon_illumination": None, "moon_phase": None, "moon_phase_name": None}
    zone_name = iana_timezone(float(lat), float(lon))
    hours = []
    for stamp, sky in zip(stamps, sky_rows):
        weather, seeing, transparency, lifted = _merge_hour(stamp, hours_weather, steps)
        temp = weather.get("temperature_2m")
        dew = weather.get("dew_point_2m")
        scored = score_hour(
            cloud_cover=weather.get("cloud_cover"),
            cloud_cover_low=weather.get("cloud_cover_low"),
            cloud_cover_mid=weather.get("cloud_cover_mid"),
            cloud_cover_high=weather.get("cloud_cover_high"),
            relative_humidity=weather.get("relative_humidity_2m"),
            dew_point_c=dew,
            temperature_c=temp,
            wind_speed_ms=weather.get("wind_speed_10m"),
            wind_gusts_ms=weather.get("wind_gusts_10m"),
            seeing=seeing,
            transparency=transparency,
            moon_altitude_deg=sky.get("moon_altitude_deg"),
            moon_illumination=sky.get("moon_illumination"),
            sun_altitude_deg=sky.get("sun_altitude_deg"),
        )
        spread = None if temp is None or dew is None else round(float(temp) - float(dew), 2)
        hours.append({
            "time": stamp.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "utc_offset_seconds": offset_seconds(zone_name, stamp),
            "cloud_cover": _num(weather.get("cloud_cover")),
            "cloud_cover_low": _num(weather.get("cloud_cover_low")),
            "cloud_cover_mid": _num(weather.get("cloud_cover_mid")),
            "cloud_cover_high": _num(weather.get("cloud_cover_high")),
            "relative_humidity_2m": _num(weather.get("relative_humidity_2m")),
            "dew_point_2m": _num(dew),
            "temperature_2m": _num(temp),
            "dew_spread_c": spread,
            "wind_speed_ms": _num(weather.get("wind_speed_10m")),
            "wind_gusts_ms": _num(weather.get("wind_gusts_10m")),
            "visibility_m": _num(weather.get("visibility")),
            "seeing": None if seeing is None else int(seeing),
            "transparency": None if transparency is None else int(transparency),
            "lifted_index": None if lifted is None else int(lifted),
            "sun_altitude_deg": sky.get("sun_altitude_deg"),
            "moon_altitude_deg": sky.get("moon_altitude_deg"),
            "moon_illumination": sky.get("moon_illumination"),
            "moon_phase": sky.get("moon_phase"),
            "target_altitude_deg": sky.get("target_altitude_deg"),
            "score": scored["score"],
            "rating": scored["rating"],
            "degraded": scored["degraded"] or meteo.get("status") != "ok" or timer.get("status") != "ok",
            "factors": scored["factors"],
        })
    by_night: dict[str, list] = {}
    for row, stamp in zip(hours, stamps):
        local = stamp.astimezone(timezone.utc) + timedelta(seconds=row["utc_offset_seconds"])
        by_night.setdefault(local.date().isoformat(), []).append(row)
    summary = []
    for date, rows in by_night.items():
        ranked = [r for r in rows if r["score"] is not None]
        best = max(ranked, key=lambda r: r["score"]) if ranked else None
        summary.append({
            "date": date,
            "best_time": best["time"] if best else None,
            "best_score": best["score"] if best else None,
            "best_rating": best["rating"] if best else None,
            "green_hours": sum(1 for r in rows if r["rating"] == "green"),
            "yellow_hours": sum(1 for r in rows if r["rating"] == "yellow"),
        })
    source_status = {
        "open_meteo": meteo.get("status") or "down",
        "7timer": timer.get("status") or "down",
        "ephemeris": ephemeris_status,
    }
    forecast_degraded = any(v != "ok" for v in source_status.values())
    if forecast_degraded:
        for row in summary:
            row["best_score"] = None
            row["best_rating"] = "\u2014"
            row["label"] = "\u2014"
    return {
        "location": {
            "latitude": round(float(lat), 4),
            "longitude": round(float(lon), 4),
            "rounded_latitude": key[0],
            "rounded_longitude": key[1],
            "timezone": zone_name,
            "utc_offset_seconds": offset_seconds(zone_name, moment),
        },
        "generated_at": _aware(now).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "nights": nights,
        "cached": from_cache,
        "cache_age_s": round(age, 1),
        "degraded": forecast_degraded,
        "source_status": source_status,
        "source_error": {
            "open_meteo": meteo.get("error"),
            "7timer": timer.get("error"),
            "ephemeris": ephemeris_error,
        },
        "attribution": ATTRIBUTION,
        "weights": dict(WEIGHTS),
        "weight_notes": dict(WEIGHT_NOTES),
        "target": None if ra is None else {"ra": float(ra), "dec": float(dec)},
        "moon": {
            "phase": sky_span.get("moon_phase"),
            "phase_name": sky_span.get("moon_phase_name"),
            "illumination": sky_span.get("moon_illumination"),
            "altitude_deg": sky_span.get("moon_altitude_deg"),
            "rise": sky_span.get("moon_rise"),
            "set": sky_span.get("moon_set"),
        },
        "darkness": {
            "sun_altitude_deg": sky_span.get("sun_altitude_deg"),
            "windows": sky_span.get("windows") or [],
        },
        "nights_summary": summary,
        "hours": hours,
    }
