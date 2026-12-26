"""DSS / HiPS deep-sky cutouts for the live Sky view.

Fetches a TAN JPEG from CDS HiPS2FITS (DSS2 color). Failures return None so the
client can keep the dark starfield. Tests mock ``default_http_get`` or set
STARPARTY_SKY_SURVEY=0. No credentials are used.
"""

from __future__ import annotations

import os
import threading
import time
from collections import OrderedDict

import httpx

HIPS = "CDS/P/DSS2/color"
HIPS2FITS = "https://alasky.cds.unistra.fr/hips-image-services/hips2fits"
CREDIT = (
    "Deep-sky background: DSS2 color from CDS HiPS2FITS "
    "(https://alasky.cds.unistra.fr/hips-image-services/hips2fits). "
    "Digitized Sky Survey, STScI / DSS; HiPS served by CDS, Strasbourg."
)
USER_AGENT = "StarParty/1.0 (+https://app.polaroystarparty.com; sky-survey)"
TIMEOUT = httpx.Timeout(8.0, connect=5.0)
MAX_PIXELS = 1024
CACHE_MAX = 32
CACHE_TTL_S = 3600.0

_cache: OrderedDict[tuple, tuple[float, bytes]] = OrderedDict()
_lock = threading.Lock()


def survey_enabled() -> bool:
    return os.environ.get("STARPARTY_SKY_SURVEY", "1") != "0"


def clamp_cutout(ra: float, dec: float, fov: float, width: int, height: int) -> dict:
    if not (0.0 <= ra < 360.0 and -90.0 <= dec <= 90.0):
        raise ValueError("ra must be 0..360 and dec -90..90")
    if not (0.02 <= fov <= 20.0):
        raise ValueError("fov must be between 0.02 and 20 degrees")
    width = int(width)
    height = int(height)
    if width < 32 or height < 32 or width > MAX_PIXELS or height > MAX_PIXELS:
        raise ValueError(f"width and height must be 32..{MAX_PIXELS}")
    return {
        "ra": round(float(ra), 5),
        "dec": round(float(dec), 5),
        "fov": round(float(fov), 5),
        "width": width,
        "height": height,
    }


def hips2fits_params(cut: dict) -> dict:
    return {
        "hips": HIPS,
        "ra": cut["ra"],
        "dec": cut["dec"],
        "fov": cut["fov"],
        "width": cut["width"],
        "height": cut["height"],
        "projection": "TAN",
        "coordsys": "icrs",
        "format": "jpg",
        "stretch": "asinh",
    }


def default_http_get(url: str, params: dict) -> bytes:
    with httpx.Client(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
        response = client.get(url, params=params)
        response.raise_for_status()
        data = response.content
        if not data.startswith(b"\xff\xd8"):
            raise ValueError("survey service did not return a JPEG")
        return data


def _cache_key(cut: dict) -> tuple:
    return (cut["ra"], cut["dec"], cut["fov"], cut["width"], cut["height"])


def fetch_cutout(ra: float, dec: float, fov: float, width: int = 640, height: int = 480,
                 http_get=None) -> bytes | None:
    """JPEG bytes centered on (ra, dec), or None when the survey is off or unreachable."""
    if not survey_enabled():
        return None
    cut = clamp_cutout(ra, dec, fov, width, height)
    key = _cache_key(cut)
    now = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < CACHE_TTL_S:
            _cache.move_to_end(key)
            return hit[1]
    getter = http_get or default_http_get
    try:
        data = getter(HIPS2FITS, hips2fits_params(cut))
    except Exception:
        return None
    if not data:
        return None
    with _lock:
        _cache[key] = (now, data)
        _cache.move_to_end(key)
        while len(_cache) > CACHE_MAX:
            _cache.popitem(last=False)
    return data


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def survey_meta() -> dict:
    return {"hips": HIPS, "credit": CREDIT, "path": "/api/sky/survey", "projection": "TAN", "format": "jpg"}
