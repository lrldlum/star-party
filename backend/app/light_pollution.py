"""Artificial sky brightness at a site from David Lorenz's World Atlas of the Artificial Night Sky Brightness
(2025 edition, VIIRS nighttime lights from the Earth Observation Group), read from its public map tiles.

No API key. The tile colour at the site is a Light Pollution Zone (0, 1a … 7b). Zone 4a starts at LPI 1 (artificial =
natural); each zone is x3 and each sub-zone x√3 (djlorenz.github.io/astronomy/lp/colors.html). LPI -> SQM with the
natural sky at 22.0 mag/arcsec², then the Bortle class from app.bortle. The atlas models zenith brightness; Bortle
is a whole-sky naked-eye scale, so the class is an estimate (the atlas author says so too).
Coordinates are never logged; only the tile id is cached on disk.
"""

from __future__ import annotations

import io
import json
import math
import time
from pathlib import Path

ATLAS_YEAR = 2025
TILE_URL = "https://djlorenz.github.io/astronomy/image_tiles/tiles{year}/tile_{z}_{x}_{y}.png"
TILE_Z = 6          # native zoom of the 1024 px tiles (Leaflet maxNativeZoom 8, zoomOffset -2)
TILE_SIZE = 1024
SOURCE = f"World Atlas of Artificial Night Sky Brightness {ATLAS_YEAR} (D. Lorenz, VIIRS)"
SOURCE_URL = "https://djlorenz.github.io/astronomy/lp/"
NATURAL_SQM = 22.0
TILE_TTL_S = 30 * 86400

# Zone colours from the atlas colour bar (colorbar.png), darkest first.
ZONES: list[tuple[str, tuple[int, int, int]]] = [
    ("0", (0, 0, 0)), ("1a", (34, 34, 34)), ("1b", (66, 66, 66)),
    ("2a", (20, 47, 114)), ("2b", (33, 84, 216)), ("3a", (15, 87, 20)), ("3b", (31, 161, 42)),
    ("4a", (110, 100, 30)), ("4b", (184, 166, 37)), ("5a", (191, 100, 30)), ("5b", (253, 150, 80)),
    ("6a", (251, 90, 73)), ("6b", (251, 153, 138)), ("7a", (160, 160, 160)), ("7b", (242, 242, 242)),
]


class LightPollutionError(RuntimeError):
    pass


def zone_lpi(zone: str) -> float:
    """Geometric middle of the zone's LPI range. Zone 0 is below LPI 0.037 (3^-3); 0.01 is used."""
    names = [name for name, _ in ZONES]
    k = names.index(zone)
    if k == 0:
        return 0.01
    return 3 ** ((k - 6.5) / 2)


def lpi_to_sqm(lpi: float) -> float:
    return NATURAL_SQM - 2.5 * math.log10(1.0 + max(0.0, lpi))


def tile_pixel(lat: float, lon: float, z: int = TILE_Z) -> tuple[int, int, int, int]:
    if not (-85.0 < lat < 85.0) or not (-180.0 <= lon <= 180.0):
        raise LightPollutionError("That location is outside the atlas.")
    n = 2 ** z
    xf = (lon + 180.0) / 360.0 * n
    lat_r = math.radians(lat)
    yf = (1.0 - math.log(math.tan(lat_r) + 1.0 / math.cos(lat_r)) / math.pi) / 2.0 * n
    x, y = int(xf), int(yf)
    return x, y, min(TILE_SIZE - 1, int((xf - x) * TILE_SIZE)), min(TILE_SIZE - 1, int((yf - y) * TILE_SIZE))


def nearest_zone(rgb: tuple[int, int, int]) -> str:
    return min(ZONES, key=lambda item: sum((a - b) ** 2 for a, b in zip(item[1], rgb)))[0]


def _default_get(url: str) -> bytes:
    import httpx

    with httpx.Client(timeout=httpx.Timeout(10.0, connect=5.0), headers={"User-Agent": "StarParty/1.0 (light-pollution)"},
                      follow_redirects=True) as client:
        response = client.get(url)
        response.raise_for_status()
        return response.content


def _cache_dir() -> Path:
    try:
        from .config import get_settings

        base = Path(get_settings().cache_dir)
    except Exception:
        base = Path("/tmp/stacktogether/cache")
    return base / "light_pollution"


def _tile(x: int, y: int, http_get, cache: Path | None, now: float) -> tuple[bytes, float]:
    url = TILE_URL.format(year=ATLAS_YEAR, z=TILE_Z, x=x, y=y)
    path = (cache / f"{ATLAS_YEAR}_{TILE_Z}_{x}_{y}.png") if cache else None
    if path is not None and path.is_file() and now - path.stat().st_mtime < TILE_TTL_S:
        return path.read_bytes(), path.stat().st_mtime
    try:
        data = (http_get or _default_get)(url)
    except Exception as exc:
        if path is not None and path.is_file():
            return path.read_bytes(), path.stat().st_mtime
        raise LightPollutionError("The light-pollution atlas could not be reached.") from exc
    if path is not None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(path)
        except OSError:
            pass
    return data, now


def lookup(lat: float, lon: float, *, http_get=None, cache_dir: Path | None = None, now: float | None = None) -> dict:
    """Zone, LPI, SQM and Bortle class at a site, with the source and when the atlas tile was fetched."""
    from PIL import Image

    from .bortle import bortle_from_sqm

    now = time.time() if now is None else now
    x, y, px, py = tile_pixel(float(lat), float(lon))
    data, fetched = _tile(x, y, http_get, cache_dir if cache_dir is not None else _cache_dir(), now)
    try:
        image = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception as exc:
        raise LightPollutionError("The atlas tile could not be read.") from exc
    # Majority zone in a 5x5 window (~1 km): one stray anti-aliased pixel does not move the class.
    votes: dict[str, int] = {}
    for dx in range(-2, 3):
        for dy in range(-2, 3):
            qx, qy = min(image.width - 1, max(0, px + dx)), min(image.height - 1, max(0, py + dy))
            zone = nearest_zone(image.getpixel((qx, qy)))
            votes[zone] = votes.get(zone, 0) + 1
    zone = max(votes.items(), key=lambda kv: (kv[1], -[n for n, _ in ZONES].index(kv[0])))[0]
    lpi = zone_lpi(zone)
    sqm = round(lpi_to_sqm(lpi), 2)
    return {
        "zone": zone,
        "lpi": round(lpi, 3),
        "sqm": sqm,
        "bortle": bortle_from_sqm(sqm),
        "source": SOURCE,
        "source_url": SOURCE_URL,
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(fetched)),
        "method": "Zone colour at the site -> LPI (zone middle) -> SQM (natural 22.0) -> Bortle",
        "note": "The atlas models brightness straight up; the Bortle class is an estimate from it.",
    }


def to_json(result: dict) -> str:
    return json.dumps(result, sort_keys=True)
