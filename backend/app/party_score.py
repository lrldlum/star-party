"""Array score for a target candidate, before anyone votes.

Uses altitude and hours above 30° where a location is shared (the party site, or members who
shared one). Adds the astronomical-twilight window, Moon separation and illumination, and how
much the members' fields of view overlap. Home coordinates are an input only. They are never
copied into the result.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone

# Each part is 25 points. The total is their sum, out of 100.
# alt: how high the target is, and how long it stays above 30°.
# moon: separation from the Moon, reduced when the Moon is bright.
# sky: share of that window that is astronomically dark (sun below −18°).
# filters: how much the members' fields of view overlap. One rig has nothing to clash with.
PART_MAX = 25.0


def fov_overlap(fovs: list[tuple[float, float]]) -> dict:
    """Concentric frames aimed at the same point. Overlap is the common rectangle over the largest one.

    One rig has nothing to overlap with, so overlap stays null.
    """
    clean = [(float(w), float(h)) for w, h in fovs if w and h and w > 0 and h > 0]
    if len(clean) < 2:
        return {"rigs": len(clean), "overlap": None, "common_deg": None}
    widths = [w for w, _h in clean]
    heights = [h for _w, h in clean]
    common_w, common_h = min(widths), min(heights)
    union_w, union_h = max(widths), max(heights)
    area = (common_w * common_h) / (union_w * union_h) if union_w and union_h else 0.0
    return {
        "rigs": len(clean),
        "overlap": round(max(0.0, min(1.0, area)), 3),
        "common_deg": [round(common_w, 3), round(common_h, 3)],
    }


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def _sky(ra: float, dec: float, sites: list[tuple[float, float]], when: datetime) -> dict | None:
    """Worst site in the array: the target has to clear 30° for everyone who shared a location."""
    try:
        import numpy as np
        from astropy.coordinates import AltAz, EarthLocation, SkyCoord, get_body, get_sun, solar_system_ephemeris
        from astropy.time import Time
        import astropy.units as u
    except Exception:
        return None
    try:
        start = Time(when)
        hours = 12.0
        samples = 25
        times = start + np.linspace(0, hours, samples) * u.hour
        step = hours / max(samples - 1, 1)
        target = SkyCoord(ra=ra * u.deg, dec=dec * u.deg)
        altitudes = []
        above = []
        dark = []
        with solar_system_ephemeris.set("builtin"):
            sun = get_sun(times)
            moon = get_body("moon", start)
            sun_now = get_sun(start)
        elongation = float(moon.separation(sun_now).deg)
        illumination = (1.0 - math.cos(math.radians(elongation))) / 2.0
        separation = float(target.separation(moon).deg)
        for lat, lon in sites:
            place = EarthLocation(lat=lat * u.deg, lon=lon * u.deg, height=200 * u.m)
            frame = AltAz(obstime=times, location=place)
            alt = target.transform_to(frame).alt.deg
            sun_alt = sun.transform_to(frame).alt.deg
            altitudes.append(float(alt[0]))
            up = alt >= 30.0
            above.append(float(np.count_nonzero(up) * step))
            dark.append(float(np.count_nonzero(up & (sun_alt < -18.0)) * step))
        per_site = []
        for alt0, hours_up, dark_hours in zip(altitudes, above, dark):
            fraction = (dark_hours / hours_up) if hours_up > 0 else 0.0
            per_site.append({
                "altitude": round(float(alt0), 1),
                "hours_above_30": round(float(hours_up), 1),
                "dark_fraction": round(_clamp01(fraction), 3),
            })
        worst = min(per_site, key=lambda row: (row["hours_above_30"], row["altitude"]))
        return {
            "altitude": worst["altitude"],
            "hours_above_30": worst["hours_above_30"],
            "twilight": {
                "dark_hours": round(min(dark), 1),
                "fraction": worst["dark_fraction"],
            },
            "moon": {"separation_deg": round(separation, 1), "illumination": round(_clamp01(illumination), 3)},
            "per_site": per_site,
        }
    except Exception:
        return None


def score_candidate(
    ra: float,
    dec: float,
    sites: list[tuple[float, float]] | None = None,
    fovs: list[tuple[float, float]] | None = None,
    when: datetime | None = None,
) -> dict:
    """0–100 for the whole array. Null sky fields mean nobody shared a location."""
    moment = when or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    places = [(float(lat), float(lon)) for lat, lon in (sites or []) if lat is not None and lon is not None]
    frames = fov_overlap(list(fovs or []))
    sky = _sky(float(ra), float(dec), places, moment) if places else None
    filter_points = _filter_points(frames)

    def _pack(site: dict | None) -> tuple[float, float, float, float]:
        if site is None or sky is None:
            return (0.0, 0.0, 0.0, filter_points)
        alt = PART_MAX * (0.5 * _clamp01(site["altitude"] / 60.0) + 0.5 * _clamp01(site["hours_above_30"] / 6.0))
        moon = sky["moon"]
        sep = _clamp01(moon["separation_deg"] / 45.0)
        moon_pts = PART_MAX * _clamp01(sep * (1.0 - 0.65 * moon["illumination"]))
        sky_pts = PART_MAX * _clamp01(site["dark_fraction"])
        return (alt, moon_pts, sky_pts, filter_points)

    if sky is None:
        scored = [(0.0, 0.0, 0.0, filter_points)]
        shown = scored[0]
    else:
        scored = [_pack(site) for site in sky["per_site"]]
        shown = min(scored, key=lambda row: sum(row))
    alt_p, moon_p, sky_p, filt_p = (round(n, 1) for n in shown)
    totals = [round(sum(row), 1) for row in scored]
    total = round(sum(shown), 1)
    average = round(sum(totals) / len(totals), 1) if totals else total
    return {
        "altitude": None if sky is None else sky["altitude"],
        "hours_above_30": None if sky is None else sky["hours_above_30"],
        "twilight": None if sky is None else sky["twilight"],
        "moon": None if sky is None else sky["moon"],
        "fov": frames,
        "score_alt": alt_p,
        "score_moon": moon_p,
        "score_sky": sky_p,
        "score_filters": filt_p,
        "total": total,
        "average": average,
        "location_shared": bool(places) and sky is not None,
        "parts": {"alt": alt_p, "moon": moon_p, "sky": sky_p, "filters": filt_p},
    }


def _filter_points(frames: dict) -> float:
    rigs = int(frames.get("rigs") or 0)
    if rigs <= 0:
        return 0.0
    if frames.get("overlap") is None:
        return PART_MAX
    return PART_MAX * _clamp01(float(frames["overlap"]))
