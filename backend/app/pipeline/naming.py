"""Name a solved field from the bundled catalog, then SIMBAD if it is reachable."""

from __future__ import annotations

import urllib.parse
import urllib.request

from .catalog import BRIGHT_OBJECTS
from .grouping import angular_separation_deg


def catalog_name(ra: float, dec: float, radius_deg: float = 0.45) -> tuple[str, str] | None:
    best = None
    best_distance = radius_deg
    for name, common, ora, odec in BRIGHT_OBJECTS:
        distance = angular_separation_deg(ra, dec, ora, odec)
        if distance < best_distance:
            best = (f"{name} · {common}", "bundled catalog", distance)
            best_distance = distance
    if best is not None:
        return best[0], best[1]
    # The bright list is the nearby famous names. Everything else comes from the full catalog.
    from . import targets

    card = targets.nearest(ra, dec, radius_deg)
    if card is None:
        return None
    return card["name"], "bundled catalog"


def simbad_name(ra: float, dec: float, timeout: float = 2.0) -> str | None:
    query = urllib.parse.urlencode(
        {
            "Coord": f"{ra} {dec}",
            "Radius": "2",
            "Radius.unit": "arcmin",
            "output.format": "ASCII",
            "output.max": "1",
            "obj.bibsel": "off",
        }
    )
    url = "https://simbad.cds.unistra.fr/simbad/sim-coo?" + query
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            text = response.read().decode("utf-8", errors="replace")
    except Exception:
        return None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("Object "):
            return stripped.split("Object ", 1)[1].strip() or None
        if "Identifier" in stripped and ":" in stripped:
            return stripped.split(":", 1)[1].strip() or None
    return None


def resolve_name(ra: float, dec: float, simbad: bool = False) -> tuple[str, str]:
    found = catalog_name(ra, dec)
    if found:
        return found
    if simbad:
        name = simbad_name(ra, dec)
        if name:
            return name, "SIMBAD"
    return f"Field {ra:.3f}{dec:+.3f}", "coordinates"
