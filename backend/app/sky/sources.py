"""Open-Meteo and 7Timer! clients.

One attempt each, 8 s read / 5 s connect, with a User-Agent. A failure is a
status, not an exception: the other source and the local ephemeris still return.
No retries, so a down host is not hammered. The disk cache (see cache.py) is
what keeps us inside Open-Meteo's free-tier rate limit.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx

USER_AGENT = "StarParty/1.0 (+https://app.polaroystarparty.com; sky-forecast)"
TIMEOUT = httpx.Timeout(8.0, connect=5.0)
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
SEVEN_TIMER_URL = "https://www.7timer.info/bin/api.pl"
HOURLY_VARS = (
    "cloud_cover,cloud_cover_low,cloud_cover_mid,cloud_cover_high,"
    "relative_humidity_2m,dew_point_2m,temperature_2m,"
    "wind_speed_10m,wind_gusts_10m,visibility"
)

# 7Timer cloud-cover index → midpoint percent (their published bins).
_CLOUD_MID = {1: 3, 2: 12, 3: 25, 4: 37, 5: 50, 6: 62, 7: 75, 8: 87, 9: 97}
# 7Timer 10 m wind-speed class → midpoint m/s.
_WIND_MID = {
    1: 0.2, 2: 1.9, 3: 5.7, 4: 9.4, 5: 14.0, 6: 20.8, 7: 28.5, 8: 34.6,
    9: 39.0, 10: 43.8, 11: 48.5, 12: 53.4, 13: 58.0,
}

ATTRIBUTION = [
    {
        "source": "Open-Meteo",
        "text": "Weather data by Open-Meteo.com",
        "url": "https://open-meteo.com/",
        "license": "CC BY 4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
    },
    {
        "source": "7Timer",
        "text": "Seeing and transparency by 7Timer! (Shanghai Astronomical Observatory), from NOAA GFS",
        "url": "https://7timer.info/",
        "license": "free for non-commercial use",
    },
]


def default_http_get(url: str, params: dict) -> dict:
    with httpx.Client(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
        response = client.get(url, params=params)
        response.raise_for_status()
        return response.json()


def _status_error(exc: Exception) -> str:
    if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        return "timeout"
    if isinstance(exc, httpx.HTTPStatusError):
        return f"http_{exc.response.status_code}"
    if isinstance(exc, (httpx.TransportError, httpx.HTTPError)):
        return "connection_error"
    return "bad_response"


def _parse_hour(text: str) -> datetime:
    text = text.replace("Z", "+00:00")
    if len(text) == 16:  # 2026-12-06T22:00
        text = text + ":00+00:00"
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)


def _hour_key(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0).strftime("%Y-%m-%dT%H:00:00Z")


def parse_open_meteo(payload: dict) -> dict[str, dict]:
    hourly = payload.get("hourly") or {}
    times = hourly.get("time") or []
    fields = (
        "cloud_cover", "cloud_cover_low", "cloud_cover_mid", "cloud_cover_high",
        "relative_humidity_2m", "dew_point_2m", "temperature_2m",
        "wind_speed_10m", "wind_gusts_10m", "visibility",
    )
    columns = {name: hourly.get(name) or [] for name in fields}
    out = {}
    for i, stamp in enumerate(times):
        row = {}
        for name in fields:
            values = columns[name]
            row[name] = values[i] if i < len(values) else None
        out[_hour_key(_parse_hour(stamp))] = row
    return out


def _rh_from_index(index) -> float | None:
    if index is None:
        return None
    if int(index) >= 16:
        return 100.0
    return max(0.0, min(100.0, (int(index) + 4) * 5 + 2.5))


def parse_seven_timer(payload: dict) -> list[dict]:
    init = str(payload.get("init") or "")
    if len(init) < 10:
        raise ValueError("7timer init missing")
    origin = datetime.strptime(init[:10], "%Y%m%d%H").replace(tzinfo=timezone.utc)
    rows = []
    for item in payload.get("dataseries") or []:
        when = origin + timedelta(hours=int(item.get("timepoint") or 0))
        wind = item.get("wind10m") or {}
        speed = wind.get("speed") if isinstance(wind, dict) else None
        rows.append({
            "time": when,
            "key": _hour_key(when),
            "seeing": item.get("seeing"),
            "transparency": item.get("transparency"),
            "lifted_index": item.get("lifted_index"),
            "cloud_cover": _CLOUD_MID.get(int(item["cloudcover"])) if item.get("cloudcover") is not None else None,
            "relative_humidity_2m": _rh_from_index(item.get("rh2m")),
            "wind_speed_ms": _WIND_MID.get(int(speed)) if speed is not None else None,
        })
    return rows


def _blank_meteo() -> dict:
    return {"status": "down", "error": None, "hours": {}}


def _blank_timer() -> dict:
    return {"status": "down", "error": None, "steps": []}


def fetch_sources(lat: float, lon: float, nights: int, http_get=None) -> dict:
    """Rounded coordinates are the caller's job. This fetches one cell."""
    http_get = http_get or default_http_get
    forecast_days = min(7, max(int(nights) + 1, 2))
    meteo = _blank_meteo()
    try:
        payload = http_get(OPEN_METEO_URL, {
            "latitude": lat,
            "longitude": lon,
            "hourly": HOURLY_VARS,
            "forecast_days": forecast_days,
            "timezone": "UTC",
            "wind_speed_unit": "ms",
            "timeformat": "iso8601",
        })
        meteo = {"status": "ok", "error": None, "hours": parse_open_meteo(payload)}
    except Exception as exc:
        meteo["error"] = _status_error(exc)
    timer = _blank_timer()
    try:
        payload = http_get(SEVEN_TIMER_URL, {
            "lon": lon,
            "lat": lat,
            "product": "astro",
            "output": "json",
            "unit": "metric",
        })
        steps = parse_seven_timer(payload)
        timer = {"status": "ok", "error": None, "steps": [
            {**step, "time": step["time"].strftime("%Y-%m-%dT%H:%M:%SZ")} for step in steps
        ]}
    except Exception as exc:
        timer["error"] = _status_error(exc)
    return {"open_meteo": meteo, "7timer": timer}


def nearest_step(steps: list[dict], moment: datetime, max_hours: float = 2.0) -> dict | None:
    if not steps:
        return None
    best = None
    best_dt = None
    for step in steps:
        when = step["time"]
        if isinstance(when, str):
            when = datetime.fromisoformat(when.replace("Z", "+00:00"))
        delta = abs((when - moment).total_seconds())
        if best_dt is None or delta < best_dt:
            best, best_dt = step, delta
    if best_dt is not None and best_dt <= max_hours * 3600:
        return best
    return None
